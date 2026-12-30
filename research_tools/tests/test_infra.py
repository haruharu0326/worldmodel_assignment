"""ホスト上で明示的に実行する結合試験。事前に docker compose build worker を行う。"""

import json
import os
from pathlib import Path
import subprocess
import unittest
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "-f", "compose.yaml"]


@unittest.skipUnless(__name__ == "__main__", "Docker の起動は直接実行時だけ許可")
class EnvironmentTest(unittest.TestCase):
    def setUp(self):
        self.output = ROOT / ".local" / "phase1b" / f"test-{uuid4().hex}"
        self.output.mkdir(parents=True)
        self.env = dict(os.environ, WORKER_OUTPUT_DIR=str(self.output),
                        WORKER_COUNT="2", WORKER_CPUS="2.0", WORKER_MEMORY="4g",
                        COMPOSE_DISABLE_ENV_FILE="1")
        cfg = json.loads(subprocess.check_output(
            COMPOSE + ["config", "--format", "json"], cwd=ROOT, env=self.env, timeout=15,
        ))
        self.assertEqual(list(cfg["services"]), ["worker"])
        service = cfg["services"]["worker"]
        self.assertEqual(service["entrypoint"],
                         ["python", "-B", "-u", "-m", "research_tools.loops.run"])
        self.assertEqual(service["command"], ["check"])
        self.assertEqual(service["network_mode"], "none")
        self.assertTrue(service["read_only"])
        self.assertEqual(service["cpus"], 2)
        self.assertEqual(int(service["mem_limit"]), 4 * 1024**3)
        self.assertEqual(int(service["pids_limit"]), 64)
        self.assertEqual(service["environment"]["WORKER_CPUS"], "2.0")
        self.assertEqual(service["environment"]["WORKER_MEMORY"], "4g")
        self.assertEqual(service["environment"]["WORKER_COUNT"], "2")
        mounts = {v["target"]: v for v in service["volumes"]}
        scripts = ("research_tools/loops/run.py", "research_tools/loops/worker.py")
        self.assertEqual(set(mounts), {"/output"} | {f"/app/{s}" for s in scripts})
        for script in scripts:
            mount = mounts[f"/app/{script}"]
            self.assertEqual(Path(mount["source"]), ROOT / script)
            self.assertTrue((ROOT / script).is_file())
            self.assertTrue(mount["read_only"])
            self.assertFalse(mount.get("bind", {}).get("create_host_path", False))
        self.assertEqual(Path(mounts["/output"]["source"]), self.output)
        self.assertFalse(mounts["/output"].get("read_only", False))
        # 試験中に自動ビルドやイメージ取得を行わない。
        subprocess.run(["docker", "image", "inspect", f'{cfg["name"]}-worker'],
                       stdout=subprocess.DEVNULL, check=True, timeout=10)

    def run_worker(self, *args):
        name = f"cpu-check-{uuid4().hex}"
        cmd = COMPOSE + ["run", "--rm", "--no-deps", "--pull", "never",
                         "-T", "--name", name, "worker", *args]
        try:
            result = subprocess.run(cmd, cwd=ROOT, env=self.env, capture_output=True,
                                    text=True, encoding="utf-8", timeout=50)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "stop", "--time", "2", name], timeout=8)
            raise
        return result

    def test_worker_and_persistence(self):
        lock = ROOT / "research_tools" / "infra" / "requirements.lock"
        versions = dict(line.split("==") for line in lock.read_text(encoding="utf-8").splitlines()
                        if line and not line.startswith("#"))
        saved = {}
        for count, args in [(2, []), (1, ["check", "--workers", "1"])]:
            result = self.run_worker(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["state"], "ok")
            self.assertEqual(report["python"], "3.12.16")
            self.assertEqual(report["libraries"], versions)
            self.assertTrue(report["input_read_only"])
            quota, period = map(int, report["cpu_max"].split())
            self.assertGreater(period, 0)
            self.assertEqual(quota, 2 * period)
            self.assertEqual(report["memory_max"], str(4 * 1024**3))
            self.assertEqual(report["pids_max"], "64")
            self.assertEqual(report["threads_per_worker"], 1)
            self.assertEqual(report["worker_count"], count)
            workers = report["workers"]
            for process in [report, *workers]:
                pools = process["thread_pools"]
                self.assertTrue(pools, "数値ライブラリのスレッド数を未取得")
                self.assertTrue(all(p["threads"] == 1 for p in pools), pools)
            self.assertEqual([w["worker"] for w in workers], list(range(1, count + 1)))
            self.assertEqual(len({w["pid"] for w in workers}), count)
            self.assertEqual(len({w["parent_pid"] for w in workers}), 1)
            self.assertEqual(len({w["workspace"] for w in workers}), count)
            path = self.output / report["report_file"]
            self.assertEqual(path.parent, self.output)
            self.assertNotIn(path, saved)
            saved[path] = report
            print(f"{count} worker(s): {path.relative_to(ROOT)}", flush=True)

        invalid = self.run_worker("check", "--workers", "0")
        self.assertEqual(invalid.returncode, 2, invalid.stderr)
        self.assertIn("--workers", invalid.stderr)
        self.assertEqual(invalid.stdout.strip(), "")
        self.assertEqual(set(self.output.iterdir()), set(saved))
        for path, report in saved.items():
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
