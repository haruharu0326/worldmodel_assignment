"""Standalone catalog tests. Only the optional PostgreSQL test connects to a server."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from research_tools.database import register, repository as db

ROOT = Path(db.__file__).resolve().parent
DIGEST = "a" * 64


def synthetic(uid="toy-1", stage="run"):
    file = dict(count=2, bytes=12, sha256="b" * 64)
    result = dict(
        run_id=uid, original_run_id=None, rerun_reason=None, status="completed",
        started_at="2026-12-30T00:00:00Z", ended_at="2026-12-30T00:00:01Z",
        elapsed_seconds=1, peak_memory_bytes=1024, outputs={"scores.csv": file},
        contract=dict(experiment_id="toy", purpose="試走", source_kind="人工データ",
                      analysis="事前指定", stage=stage, plan_tag="v1.0.0", seeds={"train": 10},
                      environment={"profile": "fixture"}, conditions={"states": 2},
                      code={"version": "toy-1"}, checker={"version": "toy-check"},
                      input_files={"x.csv": file}))
    if stage == "select":
        result["outputs"] = {"choices.json": dict(file, count=1)}
    return result


def evaluation(parent="parent", digest=DIGEST):
    record = synthetic("child", "evaluate")
    record["outputs"] = {"summary.json": dict(count=1, bytes=20, sha256="f"*64)}
    record["contract"]["upstream"] = dict(run_id=parent, sha256=digest)
    record["contract"]["input_files"].update({
        f"runs/{parent}/choices.json": dict(count=1, bytes=12, sha256="b"*64),
        f"runs/{parent}/run.json": dict(count=1, bytes=100, sha256=digest),
    })
    return record


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript((ROOT/"migrations/versions/0001_catalog.sql").read_text("utf-8"))

    def write(self, record, digest=DIGEST):
        with self.db:
            db._insert(self.db.execute, record, digest, {"mean_score": 5.0})

    def counts(self):
        return [self.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("experiments", "runs", "artifacts", "metrics")]

    def test_register_without_verifier_stops(self):
        with patch.dict(sys.modules, {"research_tools.harness": None}):
            with self.assertRaisesRegex(RuntimeError, "Phase 2A"):
                register(None, None, None, expected_id="toy-1", trusted_sha256=DIGEST)
        self.assertEqual(self.counts(), [0]*4)

    def test_duplicate_and_query(self):
        self.write(synthetic())
        with self.assertRaisesRegex(db._Conflict, "duplicate run_id"):
            self.write(synthetic())
        self.assertEqual(self.counts(), [1, 1, 2, 1])
        row = self.db.execute("""SELECT r.train_seed, m.value FROM runs r JOIN metrics m
                                 USING (run_id) WHERE m.name='mean_score'""").fetchone()
        self.assertEqual(row, ("10", 5.0))

    def test_rollback_on_final_insert(self):
        self.db.execute("""CREATE TRIGGER fail_metrics BEFORE INSERT ON metrics
                            BEGIN SELECT RAISE(ABORT,'fixture fault'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.write(synthetic())
        self.assertEqual(self.counts(), [0]*4)

    def test_experiment_conflict(self):
        self.write(synthetic())
        other = synthetic("toy-2")
        other["contract"]["purpose"] = "探索"
        with self.assertRaisesRegex(db._Conflict, "metadata conflict"):
            self.write(other)
        self.assertEqual(self.counts(), [1, 1, 2, 1])

    def test_failed_run(self):
        run = synthetic()
        run["status"] = "failed"
        with self.assertRaises(sqlite3.IntegrityError):
            self.write(run)
        self.assertEqual(self.counts(), [0]*4)

    def test_parent_identity(self):
        self.write(synthetic("parent", "select"))
        self.write(synthetic("other", "run"))
        for uid, exp, seed, digest in [
            ("unknown", "toy", 10, DIGEST), ("other", "toy", 10, DIGEST),
            ("parent", "different", 10, DIGEST), ("parent", "toy", 11, DIGEST),
            ("parent", "toy", 10, "c"*64)
        ]:
            r = evaluation(uid, digest)
            r["contract"].update(experiment_id=exp, seeds={"train": seed})
            with self.subTest(parent=uid, exp=exp, seed=seed, digest=digest):
                with self.assertRaisesRegex(db._Conflict, "upstream"):
                    self.write(r, "d"*64)
        self.assertEqual(self.counts(), [1, 2, 4, 2])
        self.write(evaluation(), "d"*64)
        self.assertEqual(self.counts(), [1, 3, 8, 3])

    def test_stage_and_artifacts_must_agree(self):
        for stage in ("evalute", "Evaluate", "", None, "select", "evaluate", "run"):
            with self.subTest(stage=stage):
                record = synthetic()
                record["contract"]["stage"] = stage
                record["outputs"] = {"summary.json": dict(count=1, bytes=1, sha256="c"*64)}
                with self.assertRaises(db._Conflict):
                    self.write(record)
        self.assertEqual(self.counts(), [0]*4)

    def test_missing_or_mismatched_parent_artifacts(self):
        self.write(synthetic("parent", "select"))
        for name in ("runs/parent/choices.json", "runs/parent/run.json"):
            for missing in (True, False):
                with self.subTest(path=name, missing=missing):
                    record = evaluation()
                    inputs = record["contract"]["input_files"]
                    if missing:
                        del inputs[name]
                    else:
                        inputs[name]["sha256"] = "c"*64
                    with self.assertRaisesRegex(db._Conflict, "upstream"):
                        self.write(record)
                    self.assertEqual(self.counts(), [1, 1, 2, 1])

    def local_url(self):
        import sqlalchemy as sa

        url = sa.engine.make_url(os.environ["TEST_DATABASE_URL"])
        host = url.query.get("host", url.host)
        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertFalse(set(url.query) - {"host", "port"})
        self.assertTrue(isinstance(host, str) and
                        (host in ("localhost", "127.0.0.1", "::1") or host.startswith("/")))
        return url

    @contextmanager
    def postgresql(self):
        import sqlalchemy as sa
        from alembic import command
        from alembic.config import Config

        engine = sa.create_engine(self.local_url(), hide_parameters=True, poolclass=sa.pool.NullPool)
        self.addCleanup(engine.dispose)
        schema = "test_wm_" + uuid4().hex
        with engine.connect() as conn:
            self.assertEqual(conn.dialect.server_version_info[0], 17)
            tx = conn.begin()
            try:
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
                conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
                self.assertEqual(conn.exec_driver_sql("SELECT current_schema()").scalar(), schema)
                cfg = Config(str(ROOT/"alembic.ini"))
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                yield conn
            finally:
                tx.rollback()
            self.assertIsNone(conn.scalar(sa.text("SELECT to_regnamespace(:s)"), {"s": schema}))

    @unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "optional PostgreSQL test")
    def test_autocommit_rejected_before_sql(self):
        import sqlalchemy as sa

        engine = sa.create_engine(self.local_url(), isolation_level="AUTOCOMMIT", hide_parameters=True)
        self.addCleanup(engine.dispose)

        @sa.event.listens_for(engine, "before_cursor_execute")
        def block_sql(*args):
            self.fail("no SQL may be issued in AUTOCOMMIT")

        with self.assertRaisesRegex(db._Conflict, "AUTOCOMMIT"):
            db._write(engine, synthetic(), DIGEST, {})
        with engine.begin() as conn:
            self.assertTrue(conn.in_transaction())
            with self.assertRaisesRegex(db._Conflict, "AUTOCOMMIT"):
                db._write(conn, synthetic(), DIGEST, {})

    @unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "optional PostgreSQL test")
    def test_postgresql_17(self):
        import sqlalchemy as sa

        with self.postgresql() as conn:
            conn.exec_driver_sql("ALTER TABLE metrics ADD CONSTRAINT fixture CHECK (value < 0)")
            with self.assertRaises(sa.exc.IntegrityError):
                db._write(conn, synthetic(), DIGEST, {"mean_score": 5.0})
            for name in ("experiments", "runs", "artifacts", "metrics"):
                self.assertEqual(conn.exec_driver_sql(f"SELECT count(*) FROM {name}").scalar(), 0)
            conn.exec_driver_sql("ALTER TABLE metrics DROP CONSTRAINT fixture")
            db._write(conn, synthetic(), DIGEST, {"mean_score": 5.0})
            with self.assertRaisesRegex(db._Conflict, "duplicate run_id"):
                db._write(conn, synthetic(), DIGEST, {"mean_score": 5.0})
            q = """SELECT r.train_seed, r.conditions->>'states', m.value
                   FROM runs r JOIN metrics m USING (run_id) WHERE m.name='mean_score'"""
            self.assertEqual(tuple(conn.exec_driver_sql(q).one()), ("10", "2", 5.0))
            with self.assertRaises(sa.exc.IntegrityError), conn.begin_nested():
                conn.exec_driver_sql("UPDATE runs SET stage='evalute'")
            with self.assertRaises(sa.exc.IntegrityError), conn.begin_nested():
                conn.exec_driver_sql("UPDATE runs SET stage='evaluate'")

    @unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "optional PostgreSQL test")
    def test_public_registration_with_phase2a(self):
        from importlib.util import find_spec
        from tempfile import TemporaryDirectory

        if find_spec("research_tools.harness") is None:
            self.skipTest("optional Phase 2A integration")
        from research_tools.harness import run_record as rr
        from research_tools.tests.phase2a_fixture import fixture

        with TemporaryDirectory() as tmp, self.postgresql() as conn:
            source, spec, env = fixture(Path(tmp))

            def current():
                return rr.snapshot(spec, source, env)

            folder = rr.start(tmp, current, operator="test")
            (folder / "scores.csv").write_text("state,score\n0,4\n1,6\n", encoding="utf-8")
            rr.finish(folder, current, elapsed_seconds=0.1, peak_memory_bytes=1024)
            digest = rr.sha(folder / "run.json")

            def save(receipt):
                return register(conn, folder, current, expected_id=folder.name,
                                trusted_sha256=receipt)

            with self.assertRaises(rr.Hold):
                save("0"*64)
            self.assertEqual(conn.exec_driver_sql("SELECT count(*) FROM runs").scalar(), 0)
            self.assertEqual(save(digest), folder.name)
            with self.assertRaisesRegex(rr.Hold, "duplicate run_id"):
                save(digest)
            (folder / "scores.csv").write_text("state,score\n0,4\n1,8\n", encoding="utf-8")
            with self.assertRaisesRegex(rr.Hold, "outputs"):
                save(digest)
            self.assertEqual(conn.exec_driver_sql("SELECT count(*) FROM runs").scalar(), 1)
            self.assertEqual(conn.exec_driver_sql("SELECT value FROM metrics").scalar(), 5.0)

    @unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "optional PostgreSQL test")
    def test_selection_receipt_with_phase2a(self):
        from importlib.util import find_spec
        from tempfile import TemporaryDirectory

        if find_spec("research_tools.harness") is None:
            self.skipTest("optional Phase 2A integration")
        from research_tools.harness import run_record as rr
        from research_tools.tests.phase2a_fixture import fixture

        with TemporaryDirectory() as tmp, self.postgresql() as conn:
            source, spec, env = fixture(Path(tmp))

            def save(uid, stage, name, value, **extra):
                job = dict(spec, stage=stage, outputs={name: {"count": 1}}, **extra)

                def current():
                    return rr.snapshot(job, source, env)

                folder = rr.start(source / "runs", current, operator="test", run_id=uid)
                rr.publish(folder / name, value)
                rr.finish(folder, current, elapsed_seconds=1, peak_memory_bytes=1024)
                digest = rr.sha(folder / "run.json")
                register(conn, folder, current, expected_id=uid, trusted_sha256=digest)
                return digest

            digest = save("parent", "select", "choices.json", [0, 1])
            parent = dict(run_id="parent", sha256=digest)
            inputs = {f"runs/parent/{name}": {"count": 1} for name in ("run.json", "choices.json")}
            summary = dict(C=1, D=2, L_short=3, L_full=1, retained=0.5)
            path = source / "runs/parent/choices.json"
            original = path.read_bytes()
            path.write_bytes(b"[1,0]")
            with self.assertRaisesRegex(rr.Hold, "upstream"):
                save("bad", "evaluate", "summary.json", summary, upstream=parent, inputs=inputs)
            self.assertEqual(conn.exec_driver_sql("SELECT count(*) FROM runs").scalar(), 1)
            self.assertEqual(conn.exec_driver_sql("SELECT count(*) FROM metrics").scalar(), 0)
            path.write_bytes(original)
            save("ok", "evaluate", "summary.json", summary, upstream=parent, inputs=inputs)
            self.assertEqual(conn.exec_driver_sql("SELECT count(*) FROM runs").scalar(), 2)
            self.assertEqual(dict(conn.exec_driver_sql("SELECT name, value FROM metrics").all()), summary)
