"""コンテナの実行環境とライブラリを検査し、確認結果を呼び出し元に返す。"""

import importlib
import os
from pathlib import Path
import platform
import sys

APP = Path("/app")


def check_libraries():
    versions = {}
    for line in (APP / "requirements.lock").read_text(encoding="utf-8").splitlines():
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
    if any(p["threads"] != 1 for p in pools):
        raise RuntimeError(f"Unexpected thread count: {pools}")
    return versions, pools


def cgroup_limit(name):
    """cgroup v2 が公開する上限を記録する。非対応の環境では未取得とする。"""
    path = Path("/sys/fs/cgroup") / name
    return path.read_text(encoding="ascii").strip() if path.is_file() else None


def inspect_environment(inputs, output):
    """実行に必要なファイルと、出力先のアクセス権を確認する。"""
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError(f"Expected Python 3.12, got {platform.python_version()}")
    if sys.platform != "linux":
        raise RuntimeError("Run inside the Linux container with Docker Compose")
    if os.geteuid() == 0:
        raise RuntimeError("Run as a non-root user")
    for source in (APP, Path(__file__), APP / "requirements.lock", *inputs):
        if not (os.statvfs(source).f_flag & os.ST_RDONLY):
            raise RuntimeError(f"Input must be read-only: {source}")
    if not output.is_dir() or not os.access(output, os.W_OK):
        raise PermissionError(f"Check ownership and write access to {output}")

    versions, pools = check_libraries()
    return {
        "python": platform.python_version(),
        "libraries": versions,
        "thread_pools": pools,
        "threads_per_worker": 1,
        "architecture": platform.machine(),
        "cpu_max": cgroup_limit("cpu.max"),
        "memory_max": cgroup_limit("memory.max"),
        "input_read_only": True,
    }
