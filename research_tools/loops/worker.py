"""CPU Worker の子プロセス1つ分の起動確認。"""

import json
import os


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
