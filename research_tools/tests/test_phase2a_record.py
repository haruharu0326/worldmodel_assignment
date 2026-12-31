import json
import tempfile
import unittest
from pathlib import Path

from research_tools.tests.phase2a_fixture import fixture
from research_tools.harness import run_record as rr


class TestRecord(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source, self.job, self.env = fixture(self.root)
        self.folder = rr.start(self.root, self.current, operator="test", run_id="first")
        self.out = self.folder / "scores.csv"
        self.out.write_text("state,score\n0,4\n1,6\n", encoding="utf-8")
        self.path = self.folder / "run.json"

    def current(self):
        return rr.snapshot(self.job, self.source, self.env)

    def finish(self, **kw):
        return rr.finish(self.folder, self.current, elapsed_seconds=.01, peak_memory_bytes=800, **kw)

    def reuse(self, **kw):
        return rr.reuse(self.folder, self.current, expected_id="first", **kw)

    def test_complete_and_order_independent(self):
        original = self.finish()
        self.job = dict(reversed(list(self.job.items())))
        self.assertEqual(original, self.reuse(trusted_sha256=rr.sha(self.path)))

    def test_external_digest(self):
        self.finish()
        with self.assertRaisesRegex(rr.Hold, "external"):
            self.reuse(trusted_sha256="a" * 64)

    def test_paths_and_mismatches(self):
        self.finish()
        for obj, key, value in [
            (self.job, "experiment_id", "other"), (self.job, "plan_tag", "v2"),
            (self.job["code"], "version", "2"), (self.job["checker"], "version", "2"),
            (self.job["checker"]["dependencies"], "python", "3.11"),
            (self.job["seeds"], "train", 12), (self.job["conditions"], "order", "reverse"),
            (self.job["conditions"], "candidate_counts", [2, 1]),
            (self.job["conditions"], "horizons", [3]),
            (self.job["conditions"]["tolerances"]["score"], "atol", 1e-7),
            (self.env, "cpu_max", "100000 100000"), (self.env, "worker_count", 1),
            (self.env, "memory_max", "1024"), (self.env, "image", "new"),
            (self.env["libraries"], "joblib", "1.0"), (self.env["thread_pools"][0], "threads", 2),
            (self.job["outputs"]["scores.csv"], "count", 5)]:
            with self.subTest(key=key):
                previous, obj[key] = obj[key], value
                with self.assertRaises(rr.Hold):
                    self.reuse()
                obj[key] = previous
        self.reuse()

    def test_changed_bytes_even_if_version_same(self):
        self.finish()
        for name in ["x.csv", "toy.py", "check.py"]:
            p = self.source / name
            old = p.read_bytes()
            p.write_bytes(old.replace(b"0,3", b"0,9") if name.endswith("csv") else old + b"#")
            with self.assertRaisesRegex(rr.Hold, "sha256"):
                self.reuse()
            p.write_bytes(old)

    def test_missing_input(self):
        self.finish()
        (self.source / "x.csv").unlink()
        with self.assertRaisesRegex(rr.Hold, "x.csv"):
            self.reuse()

    def test_output_edits(self):
        self.finish()
        for value, error in [("0,4\n1,9", "sha256"), ("0,4", "count"), ("0,4\n0,6", "duplicate"),
                             ("0,inf\n1,6", "nonfinite"), ("0,nan\n1,6", "nonfinite")]:
            self.out.write_text("state,score\n" + value + "\n", encoding="utf-8")
            with self.assertRaisesRegex(rr.Hold, error):
                self.reuse()
        self.out.unlink()
        with self.assertRaises(rr.Hold):
            self.reuse()

    def test_no_reuse_of_check_report(self):
        self.path.write_text('{"state":"ok","worker_count":2,"report_file":"check-01.json"}')
        with self.assertRaisesRegex(rr.Hold, "schema"):
            self.reuse()

    def test_link_is_provenance_only(self):
        path = self.root / "check-test.json"
        check = dict(state="ok", report_file=path.name, checked_at="2026-12-28T12:00:00Z",
                     worker_count=2, libraries=rr.LOCK, python="3.12.16", elapsed_seconds=99)
        rr.publish(path, check)
        ref = rr.check_link(path)
        self.assertEqual(ref, {"name": path.name, "sha256": rr.sha(path)})
        new = rr.start(self.root, self.current, operator="other", check_report=ref)
        (new / self.out.name).write_bytes(self.out.read_bytes())
        result = rr.finish(new, self.current, elapsed_seconds=1, peak_memory_bytes=256)
        self.assertEqual(result["elapsed_seconds"], 1)
        self.assertEqual(result["check_report"], ref)
        with self.assertRaises(rr.Hold):
            rr.check_link(new / "run.json")

    def test_incomplete_torn_duplicate_json(self):
        with self.assertRaises(rr.Hold):
            self.reuse()
        for text in ['{"x":1,"x":1}', '{"x":NaN}', '{"schema":', '[]']:
            self.path.write_text(text)
            with self.assertRaises(rr.Hold):
                self.reuse()

    def test_mutated_record(self):
        self.finish()
        obj = rr.read(self.path)
        obj["operator"] = "other"
        self.path.write_text(json.dumps(obj))
        with self.assertRaisesRegex(rr.Hold, "record_sha256"):
            self.reuse()

    def test_failed_run(self):
        self.finish(failure="interrupted", last_confirmed=2)
        self.assertEqual(rr.read(self.path)["last_confirmed"], 2)
        with self.assertRaisesRegex(rr.Hold, "not completed"):
            self.reuse()

    def test_changed_during_run(self):
        self.job["seeds"]["train"] += 1
        with self.assertRaisesRegex(rr.Hold, "seeds.train"):
            self.finish()
        self.assertEqual(rr.read(self.path)["status"], "failed")

    def test_missing_result_during_finish(self):
        self.out.unlink()
        with self.assertRaises(FileNotFoundError):
            self.finish()
        self.assertEqual(rr.read(self.path)["status"], "failed")
        with self.assertRaises(rr.Hold):
            self.reuse()

    def test_id_and_no_overwrite(self):
        self.finish()
        digest = rr.sha(self.path)
        with self.assertRaises(FileExistsError):
            rr.start(self.root, self.current, run_id="first", operator="b")
        with self.assertRaises(FileExistsError):
            self.finish()
        with self.assertRaisesRegex(rr.Hold, "run_id"):
            rr.reuse(self.folder, self.current, expected_id="other")
        self.assertEqual(digest, rr.sha(self.path))

    def test_rerun(self):
        self.finish()
        for uid, reason in [("first", "rerun"), ("second", None), ("../bad", "rerun")]:
            with self.assertRaises(rr.Hold):
                rr.start(self.root, self.current, operator="b", run_id=uid,
                         original_id="first", reason=reason)
        new = rr.start(self.root, self.current, operator="b", run_id="second",
                       original_id="first", reason="independent check")
        (new / self.out.name).write_bytes(self.out.read_bytes())
        rr.finish(new, self.current, elapsed_seconds=2, peak_memory_bytes=4096)
        rec = rr.reuse(new, self.current, expected_id="second")
        self.assertEqual(rec["original_run_id"], "first")
        self.assertEqual(rec["contract"], self.reuse()["contract"])

    def test_unknowns_and_bad_types(self):
        self.finish()
        for obj, k, v in [(self.env, "cpu_max", None), (self.env, "memory_max", "未確認"),
                          (self.job, "plan_tag", ""), (self.job["seeds"], "train", True),
                          (self.job["conditions"], "states", 0), (self.job, "attempt_limit", -1),
                          (self.job["code"], "path", "../toy.py")]:
            old, obj[k] = obj[k], v
            with self.assertRaises(rr.Hold):
                self.reuse()
            obj[k] = old

    def test_gpu_is_separate(self):
        self.finish()
        self.env.update(profile="cuda", base_image=None, image="fixture-gpu-v1",
                        gpu=dict(name="fixture", count=1, driver="x", cuda_runtime="y",
                                 precision="fp32", backend="mock", deterministic=False))
        self.env["libraries"]["mock"] = "1.0"
        with self.assertRaisesRegex(rr.Hold, "environment.profile"):
            self.reuse()
        f = rr.start(self.root, self.current, operator="b", run_id="gpu")
        (f / self.out.name).write_bytes(self.out.read_bytes())
        rr.finish(f, self.current, elapsed_seconds=.1, peak_memory_bytes=10)
        rr.reuse(f, self.current, expected_id="gpu")
        self.env["gpu"]["driver"] = "z"
        with self.assertRaisesRegex(rr.Hold, "gpu.driver"):
            rr.reuse(f, self.current, expected_id="gpu")
        del self.env["gpu"]["cuda_runtime"]
        with self.assertRaisesRegex(rr.Hold, "cuda_runtime"):
            rr.reuse(f, self.current, expected_id="gpu")


if __name__ == "__main__":
    unittest.main()
