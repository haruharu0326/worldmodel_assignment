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
    return dict(
        run_id=uid, original_run_id=None, rerun_reason=None, status="completed",
        started_at="2026-12-30T00:00:00Z", ended_at="2026-12-30T00:00:01Z",
        elapsed_seconds=1, peak_memory_bytes=1024, outputs={"scores.csv": file},
        contract=dict(experiment_id="toy", purpose="試走", source_kind="人工データ",
                      analysis="事前指定", stage=stage, plan_tag="v1.0.0", seeds={"train": 10},
                      environment={"profile": "fixture"}, conditions={"states": 2},
                      code={"version": "toy-1"}, checker={"version": "toy-check"},
                      input_files={"x.csv": file}))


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
            r = synthetic("child", "evaluate")
            r["contract"].update(upstream=dict(run_id=uid, sha256=digest),
                                 experiment_id=exp, seeds={"train": seed})
            with self.subTest(parent=uid, exp=exp, seed=seed, digest=digest):
                with self.assertRaisesRegex(db._Conflict, "upstream"):
                    self.write(r, "d"*64)
        self.assertEqual(self.counts(), [1, 2, 4, 2])
        r["contract"]["upstream"]["sha256"] = DIGEST
        self.write(r, "d"*64)
        self.assertEqual(self.counts(), [1, 3, 6, 3])

    @contextmanager
    def postgresql(self):
        import sqlalchemy as sa
        from alembic import command
        from alembic.config import Config

        url = sa.engine.make_url(os.environ["TEST_DATABASE_URL"])
        host = url.query.get("host", url.host)
        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertFalse(set(url.query) - {"host", "port"})
        self.assertTrue(isinstance(host, str) and
                        (host in ("localhost", "127.0.0.1", "::1") or host.startswith("/")))
        engine = sa.create_engine(url, hide_parameters=True, poolclass=sa.pool.NullPool)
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
