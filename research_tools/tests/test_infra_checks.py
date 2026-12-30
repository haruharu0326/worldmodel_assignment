"""Docker を起動しない単体試験。cgroup と数値ライブラリの観測値を模擬する。"""

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from research_tools.infra import check_env
from research_tools.loops import run, worker


def missing_pools(number, scratch, ready):
    """他の項目が一致しても、実測値のない旧形式の記録は受理しない。"""
    work = scratch / f"worker-{number}"
    work.mkdir()
    record = dict(worker=number, pid=os.getpid(), parent_pid=os.getppid(), workspace=work.name)
    (work / "ready.json").write_text(json.dumps(record), encoding="utf-8")
    ready.wait()


class LimitTest(unittest.TestCase):
    def setUp(self):
        self.limits = {"cpu.max": "200000 100000", "memory.max": "4294967296", "pids.max": "64"}
        self.enterContext(patch.object(check_env, "cgroup_limit", side_effect=self.limits.get))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_default_limits(self):
        self.limits["cpu.max"] = "100000 50000"  # 同じ CPU 2 個分
        self.assertEqual(check_env.check_limits(), {
            "cpu_max": "100000 50000", "memory_max": "4294967296", "pids_max": "64"})

    def test_explicit_limits(self):
        os.environ.update(WORKER_CPUS="1.5", WORKER_MEMORY="512m")
        self.limits.update({"cpu.max": "150000 100000", "memory.max": "536870912"})
        self.assertEqual(check_env.check_limits()["memory_max"], "536870912")
        os.environ["WORKER_MEMORY"] = "536870912"
        self.assertEqual(check_env.check_limits()["cpu_max"], "150000 100000")

    def test_missing_unlimited_malformed_or_different(self):
        cases = {"cpu.max": ["max 100000", "0 0", "200000 0", "100000 100000"],
                 "memory.max": ["max", "2147483648"], "pids.max": ["max", "65"]}
        for name, cases_for_limit in cases.items():
            for value in [None, "", "invalid", *cases_for_limit]:
                with self.subTest(name=name, value=value), patch.dict(self.limits, {name: value}):
                    with self.assertRaisesRegex(RuntimeError, name):
                        check_env.check_limits()

    def test_invalid_settings(self):
        for key, value in [("WORKER_CPUS", "NaN"), ("WORKER_CPUS", "0"),
                           ("WORKER_MEMORY", "0"), ("WORKER_MEMORY", "invalid")]:
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                with self.assertRaisesRegex(ValueError, key):
                    check_env.check_limits()

    def test_exact_python_version(self):
        for version in ("3.12.15", "3.12.16rc1", "3.12.17", "3.13.0"):
            with self.subTest(version=version), patch("platform.python_version", return_value=version):
                with self.assertRaisesRegex(RuntimeError, "3.12.16"):
                    check_env.inspect_environment((), Path("."))


class ThreadTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        lock = self.root / "requirements.lock"
        lock.write_text("threadpoolctl==test\n", encoding="utf-8")
        self.enterContext(patch.object(check_env, "LOCK", lock))
        self.pools = [{"internal_api": "openblas", "num_threads": 1}]
        module = SimpleNamespace(__version__="test", threadpool_info=lambda: self.pools)
        self.enterContext(patch.dict(sys.modules, {"threadpoolctl": module}))

    def test_worker_saves_its_own_measurement(self):
        ready = Mock()
        worker.check_worker(1, self.root, ready)
        ready.wait.assert_called_once()
        record = json.loads((self.root / "worker-1/ready.json").read_text(encoding="utf-8"))
        self.assertEqual(record["thread_pools"], [{"api": "openblas", "threads": 1}])

    def test_parent_rejects_missing_measurement(self):
        with patch.object(worker, "check_worker", missing_pools):
            with self.assertRaisesRegex(RuntimeError, "thread pools"):
                run.check_workers(1, 10)

    def test_empty_parent_or_worker_pools(self):
        self.pools.clear()
        with self.assertRaises(RuntimeError):
            check_env.check_libraries()
        with self.assertRaises(RuntimeError):
            worker.check_worker(1, self.root, Mock())
        self.assertFalse((self.root / "worker-1/ready.json").exists())

    def test_second_pool_exceeds_limit(self):
        self.pools.append({"internal_api": "openmp", "num_threads": 2})
        with self.assertRaises(RuntimeError):
            check_env.check_libraries()
        with self.assertRaises(RuntimeError):
            worker.check_worker(1, self.root, Mock())
        self.assertFalse((self.root / "worker-1/ready.json").exists())
