"""コンテナの実行環境とライブラリを検査し、確認結果を呼び出し元に返す。"""

from fractions import Fraction
import importlib
import os
from pathlib import Path
import platform
import re
import sys

APP = Path("/app")
LOCK = Path(__file__).with_name("requirements.lock")
DECIMAL = r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"


def check_thread_pools(pools):
    """親と各 Worker で、検出した全プールのスレッド数を検査する。"""
    if not isinstance(pools, list) or not pools:
        raise RuntimeError("No thread pools detected")
    for pool in pools:
        if (not isinstance(pool, dict) or not isinstance(pool.get("api"), str)
                or not pool["api"].strip() or type(pool.get("threads")) is not int
                or pool["threads"] != 1):
            raise RuntimeError(f"Expected one thread per pool, got {pool}")


def check_libraries():
    versions = {}
    for line in LOCK.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        name, required = line.split("==")
        module = importlib.import_module("sklearn" if name == "scikit-learn" else name)
        actual = module.__version__
        if actual != required:
            raise RuntimeError(f"{name}: expected {required}, got {actual}")
        versions[name] = actual

    from threadpoolctl import threadpool_info
    pools = [{"api": p["internal_api"], "threads": p["num_threads"]}
             for p in threadpool_info()]
    check_thread_pools(pools)
    return versions, pools


def cgroup_limit(name):
    """cgroup v2 の上限を読み取る。取得できない場合は照合時に失敗する。"""
    path = Path("/sys/fs/cgroup") / name
    return path.read_text(encoding="ascii").strip() if path.is_file() else None


def memory_bytes(value):
    """Compose のメモリ指定をバイト単位に換算する（例 4g、4096m）。"""
    match = re.fullmatch(rf"({DECIMAL})([kmgtp](?:i?b)?|b)?", value.lower())
    if not match:
        raise ValueError(f"Invalid WORKER_MEMORY: {value}")
    unit = (match[2] or "b")[0]
    size = Fraction(match[1]) * 1024 ** "bkmgtp".index(unit)
    if size <= 0 or size.denominator != 1:
        raise ValueError(f"Expected positive whole bytes for WORKER_MEMORY: {value}")
    return int(size)


def check_limits():
    """CPU は quota / period、メモリと PID は実測上限を設定値と照合する。"""
    cpus = os.getenv("WORKER_CPUS", "2.0")
    if not re.fullmatch(DECIMAL, cpus) or Fraction(cpus) <= 0:
        raise ValueError(f"Invalid WORKER_CPUS: {cpus}")
    memory = memory_bytes(os.getenv("WORKER_MEMORY", "4g"))

    cpu_max = cgroup_limit("cpu.max")
    match = re.fullmatch(r"([1-9][0-9]*) ([1-9][0-9]*)", cpu_max or "")
    if not match or Fraction(int(match[1]), int(match[2])) != Fraction(cpus):
        raise RuntimeError(f"cpu.max: expected {cpus} CPUs, got {cpu_max!r}")
    memory_max = cgroup_limit("memory.max")
    if memory_max != str(memory):
        raise RuntimeError(f"memory.max: expected {memory}, got {memory_max!r}")
    pids_max = cgroup_limit("pids.max")
    if pids_max != "64":
        raise RuntimeError(f"pids.max: expected 64, got {pids_max!r}")
    return {"cpu_max": cpu_max, "memory_max": memory_max, "pids_max": pids_max}


def inspect_environment(inputs, output):
    """実行に必要なファイルと、出力先のアクセス権を確認する。"""
    python = platform.python_version()
    if python != "3.12.16":
        raise RuntimeError(f"Expected Python 3.12.16, got {python}")
    if sys.platform != "linux":
        raise RuntimeError("Run inside the Linux container with Docker Compose")
    if os.geteuid() == 0:
        raise RuntimeError("Run as a non-root user")
    for source in (APP, Path(__file__), LOCK, *inputs):
        if not (os.statvfs(source).f_flag & os.ST_RDONLY):
            raise RuntimeError(f"Input must be read-only: {source}")
    if not output.is_dir() or not os.access(output, os.W_OK):
        raise PermissionError(f"Check ownership and write access to {output}")

    limits = check_limits()
    versions, pools = check_libraries()
    return {
        "python": python,
        "libraries": versions,
        "thread_pools": pools,
        "threads_per_worker": 1,
        "architecture": platform.machine(),
        **limits,
        "input_read_only": True,
    }
