"""単一コンテナ内で複数の CPU Worker が同時に起動できるか確認する。

    python worker.py check --workers 2

各子プロセスは専用の一時領域に起動情報を書き、全員がそろうまで待つ。
親プロセスは終了状態と記録を確認し、標準出力に JSON を返して終了する。
"""

import argparse
import json
import multiprocessing as mp
import os
import platform
import sys
import tempfile
import time
from multiprocessing.connection import wait
from pathlib import Path

THREAD_VARS = (
    "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS", "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
)


def check_worker(number, scratch, ready):
    """子プロセスごとの書き込み先と、同時に起動できることを確認する。"""
    work = scratch / f"worker-{number}"
    work.mkdir()
    info = {
        "worker": number,
        "pid": os.getpid(),
        "parent_pid": os.getppid(),
        "workspace": work.name,
    }
    (work / "ready.json").write_text(json.dumps(info), encoding="utf-8")
    ready.wait()


def wait_for_workers(processes, deadline):
    """全体で一つの期限を使い、異常終了した子を検出する。"""
    pending = {p.sentinel: p for p in processes}
    while pending:
        exited = wait(list(pending), timeout=max(0, deadline - time.monotonic()))
        if not exited:
            names = ", ".join(p.name for p in pending.values())
            raise TimeoutError(f"Workers did not finish: {names}")
        for handle in exited:
            process = pending.pop(handle)
            process.join()
            if process.exitcode != 0:
                raise RuntimeError(f"{process.name} exited with {process.exitcode}")


def check_environment(count, timeout):
    # 数値計算ライブラリの内部並列数は、子プロセスを起動する前に制限する。
    for name in THREAD_VARS:
        os.environ[name] = "1"

    ctx = mp.get_context("spawn")
    ready = ctx.Barrier(count, timeout=timeout)
    processes = []
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="cpu-worker-") as folder:
        scratch = Path(folder)
        try:
            for number in range(1, count + 1):
                child = ctx.Process(
                    name=f"worker-{number}", target=check_worker,
                    args=(number, scratch, ready),
                )
                child.start()
                processes.append(child)
            wait_for_workers(processes, started + timeout)
        finally:
            for child in processes:
                if child.is_alive():
                    child.terminate()
            for child in processes:
                child.join()

        workers = []
        for child in processes:
            path = scratch / child.name / "ready.json"
            info = json.loads(path.read_text(encoding="utf-8"))
            if (info["pid"] != child.pid or info["parent_pid"] != os.getpid()
                    or info["workspace"] != child.name):
                raise RuntimeError(f"Inconsistent startup record for {child.name}")
            workers.append(info)

    return {
        "state": "ok",
        "python": platform.python_version(),
        "worker_count": count,
        "threads_per_worker": 1,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "workers": workers,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("command", choices=["check"], help="CPU Worker の起動確認")
    parser.add_argument("--workers", type=int, default=os.getenv("WORKER_COUNT", "2"),
                        help="同時に起動する子プロセス数（既定 2）")
    parser.add_argument("--timeout", type=int, default=30,
                        help="全 Worker の起動確認の制限時間（秒）")
    args = parser.parse_args()
    if not 1 <= args.workers <= 32:
        parser.error("--workers must be between 1 and 32")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")

    try:
        result = check_environment(args.workers, args.timeout)
    except (OSError, RuntimeError, ValueError, KeyboardInterrupt) as exc:
        error = {"state": "failed", "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
