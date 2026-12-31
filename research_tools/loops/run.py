"""CPU 実行環境と Worker の起動を確認し、結果を JSON で保存する。

    docker compose run --rm worker
    docker compose run --rm worker check --workers 1
"""

import argparse
from datetime import datetime, timezone
import json
import multiprocessing as mp
from multiprocessing.connection import wait
import os
from pathlib import Path
import sys
import tempfile
import time
from uuid import uuid4

from research_tools.infra.check_env import check_thread_pools, inspect_environment
from research_tools.loops import worker

OUTPUT = Path("/output")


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


def check_workers(count, timeout):
    """子プロセスをまとめて起動し、終了状態と起動記録を照合する。"""
    ctx = mp.get_context("spawn")
    ready = ctx.Barrier(count, timeout=timeout)
    processes = []
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="cpu-worker-") as folder:
        scratch = Path(folder)
        try:
            for number in range(1, count + 1):
                child = ctx.Process(
                    name=f"worker-{number}", target=worker.check_worker,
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
        for number, child in enumerate(processes, start=1):
            path = scratch / child.name / "ready.json"
            info = json.loads(path.read_text(encoding="utf-8"))
            if (info["worker"] != number or info["pid"] != child.pid
                    or info["parent_pid"] != os.getpid()
                    or info["workspace"] != child.name):
                raise RuntimeError(f"Inconsistent startup record for {child.name}")
            check_thread_pools(info.get("thread_pools"))
            workers.append(info)

    return {
        "worker_count": count,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "workers": workers,
    }


def run_check(count, timeout):
    inputs = (Path(__file__), Path(worker.__file__))
    environment = inspect_environment(inputs, OUTPUT)
    startup = check_workers(count, timeout)

    now = datetime.now(timezone.utc)
    filename = f"check-{now:%Y%m%dT%H%M%SZ}-{uuid4().hex}.json"
    report = {
        "state": "ok",
        **environment,
        **startup,
        "checked_at": now.isoformat(),
        "report_file": filename,
    }
    # 既存ファイルは上書きしない。書き込みが完了した結果だけを .json で公開する。
    destination = OUTPUT / filename
    partial = destination.with_suffix(".tmp")
    with partial.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    partial.rename(destination)
    return report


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
        result = run_check(args.workers, args.timeout)
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, KeyboardInterrupt) as exc:
        error = {"state": "failed", "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
