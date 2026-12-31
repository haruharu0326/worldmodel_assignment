"""Check CI gates without Docker, project modules, credentials or a running DB."""
from contextlib import redirect_stderr
from io import StringIO
import unittest
from unittest.mock import patch

from research_tools.tests.ci_phase2 import check, run, scope


class GateTests(unittest.TestCase):
    def test_staged_rollout(self):
        files = {"research_tools/tests/ci_synthetic.py"}
        self.assertFalse(any(scope(files).values()))
        files.add("research_tools/harness/run_record.py")
        self.assertEqual(scope(files), dict(record=True, db=False, selection=False, e2e=False))
        db = {"research_tools/database/repository.py"}
        selection = {"research_tools/harness/selection/pipeline.py"}
        self.assertFalse(scope(files | db)["e2e"])
        self.assertFalse(scope(files | selection)["e2e"])
        self.assertTrue(scope(files | db | selection)["e2e"])

    def test_missing_implementation_does_not_hide_tests(self):
        files = {f"research_tools/tests/test_phase2{x}.py" for x in "abc"}
        self.assertTrue(all(scope(files).values()))

    def test_postgres_requires_test_url(self):
        with patch.dict("os.environ", TEST_DATABASE_URL=""):
            with self.assertRaisesRegex(SystemExit, "TEST_DATABASE_URL"):
                run("postgres")

    def test_skip_failure_and_wrong_counts_are_not_success(self):
        def ok():
            pass

        def skip():
            raise unittest.SkipTest("missing prerequisite")

        def failure():
            raise AssertionError("fixture")

        with redirect_stderr(StringIO()):
            check(unittest.FunctionTestCase(ok), 1)
            for suite, expected in [(unittest.TestSuite(), 1), (unittest.FunctionTestCase(ok), 2),
                                    (unittest.FunctionTestCase(skip), 1),
                                    (unittest.FunctionTestCase(failure), 1)]:
                with self.subTest(suite=suite), self.assertRaises(SystemExit):
                    check(suite, expected)
