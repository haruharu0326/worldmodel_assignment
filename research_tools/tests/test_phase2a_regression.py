"""Synthetic review cases, no model or environment startup."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research_tools.tests.phase2a_fixture import fixture
from research_tools.harness import run_record as rr


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source, self.spec, self.env = fixture(self.root)
        self.spec["outputs"] = {"result.json": {"count": 1}}

    def current(self):
        return rr.snapshot(self.spec, self.source, self.env)

    def begin(self, data=b'{"ok":true}'):
        self.folder = rr.start(self.root, self.current, operator="tester")
        (self.folder/"result.json").write_bytes(data)

    def finish(self, callback=None, **kw):
        return rr.finish(self.folder, callback or self.current, elapsed_seconds=0.1,
                         **({"peak_memory_bytes": 1024} | kw))

    def reuse(self, callback=None):
        return rr.reuse(self.folder, callback or self.current, expected_id=self.folder.name)

    def test_start_metadata_edit(self):
        self.begin()
        path = self.folder/"started.json"
        r = rr.read(path)
        r["operator"] = "other"
        path.write_text(json.dumps(r))
        with self.assertRaises(rr.Hold):
            self.finish()
        self.assertFalse((self.folder/"run.json").exists())

    def test_later_start_edit(self):
        self.begin()
        self.finish()
        (self.folder/"started.json").write_text("{}")
        with self.assertRaises(rr.Hold):
            self.reuse()

    def test_stale_snapshot(self):
        self.begin()
        self.finish()
        saved = self.current()
        (self.source/"x.csv").write_text("state,x\n0,3\n1,9\n")
        with self.assertRaises(rr.Hold):
            self.reuse(lambda: saved)

    def test_mutated_snapshot(self):
        def incomplete():
            c = self.current()
            del c["input_files"]
            del c["code"]["sha256"]
            return c
        with self.assertRaises(rr.Hold):
            rr.start(self.root, incomplete, operator="tester")

    def test_declared_code_digest(self):
        self.spec["code"]["sha256"] = "0"*64
        with self.assertRaises(rr.Hold):
            self.current()

    def test_contract_is_not_a_spec(self):
        with self.assertRaises(rr.Hold):
            rr.snapshot(self.current(), self.source, self.env)

    def test_reserved_path(self):
        for name in ("./started.json", "sub//x", "RUN.json", "a\\b"):
            self.spec["outputs"] = {name: {"count": 1}}
            with self.subTest(name=name), self.assertRaises(rr.Hold):
                self.current()

    def test_duplicate_alias(self):
        self.spec["outputs"]["alias.json"] = {"count": 1}
        self.begin()
        os.link(self.folder/"result.json", self.folder/"alias.json")
        with self.assertRaises(rr.Hold):
            self.finish()

    def test_symlink_as_output(self):
        self.spec["outputs"] = {"other.json": {"count": 1}}
        self.begin()
        try:
            (self.folder/"other.json").symlink_to("started.json")
        except (NotImplementedError, OSError):
            self.skipTest("symlinks not permitted")
        with self.assertRaises(rr.Hold):
            self.finish()

    def test_reject_unreadable_artifacts(self):
        for data in (b'', b'{"state":', b'{"x":1,"x":2}', b'{"x":NaN}', b'[1e999]'):
            with self.subTest(data=data):
                self.begin(data)
                with self.assertRaises(rr.Hold):
                    self.finish()
                self.assertEqual(rr.read(self.folder/"run.json")["status"], "failed")

    def test_incomplete_result_after_fsync_failure(self):
        self.begin()
        with patch.object(rr.os, "fsync", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                self.finish()
        with self.assertRaises(rr.Hold):
            self.reuse()

    def test_memory_above_limit(self):
        self.spec["peak_memory_scope"] = "cgroup"
        self.begin()
        with self.assertRaises(rr.Hold):
            self.finish(peak_memory_bytes=2**33)
        self.assertEqual(rr.read(self.folder/"run.json")["status"], "failed")

    def test_checker_is_not_bypassed(self):
        self.spec["checker"]["sha256"] = "f"*64
        with self.assertRaises(rr.Hold):
            self.current()

    def test_pinned_input(self):
        self.spec["inputs"]["x.csv"]["sha256"] = rr.sha(self.source/"x.csv")
        self.current()
        (self.source/"x.csv").write_text("state,x\n0,3\n1,8\n")
        with self.assertRaisesRegex(rr.Hold, "x.csv.sha256"):
            self.current()

    def test_clock_reversed(self):
        self.begin()
        with patch.object(rr, "now", return_value="1999-01-01T00:00:00+00:00"):
            with self.assertRaises(rr.Hold):
                self.finish()

    def test_csv_header(self):
        (self.source/"x.csv").write_text("state,x,\n0,3,4\n1,5,6\n")
        with self.assertRaises(rr.Hold):
            self.current()

    def test_json_uses_same_bytes_as_external_digest(self):
        self.begin()
        self.finish()
        path = self.folder/"run.json"
        original = path.read_bytes()
        digest = rr.sha(path)
        record = rr.read(path)
        record.pop("record_sha256")
        record["operator"] = "other"
        record["record_sha256"] = rr.seal(record)
        path.write_text(json.dumps(record))
        read = Path.read_bytes

        def swap(target):
            obj = read(target)
            if Path(target) == path:
                path.write_bytes(original)
            return obj

        with patch.object(Path, "read_bytes", new=swap):
            with self.assertRaisesRegex(rr.Hold, "external"):
                rr.reuse(self.folder, self.current, expected_id=self.folder.name,
                         trusted_sha256=digest)
