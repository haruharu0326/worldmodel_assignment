"""Select suites present in the reviewed revision and reject incomplete runs."""
import os
import subprocess
import sys
import unittest


def scope(paths):
    # Include the PR base as well. Removing an entire suite must not disable it.
    record = any(p == "research_tools/harness/run_record.py" or
                 p.startswith(("research_tools/tests/phase2a_", "research_tools/tests/test_phase2a"))
                 for p in paths)
    db = any(p == "compose.db.yaml" or
             p.startswith(("research_tools/database/", "research_tools/tests/test_phase2b"))
             for p in paths)
    selection = any(p.startswith(("research_tools/harness/selection/", "research_tools/tests/test_phase2c"))
                    for p in paths)
    return dict(record=record, db=db, selection=selection, e2e=record and db and selection)


def plan():
    refs = ["HEAD"]
    if os.environ["GITHUB_EVENT_NAME"] == "pull_request":
        refs.append("HEAD^1")
    paths = set()
    for ref in refs:
        paths.update(subprocess.check_output(
            ["git", "ls-tree", "-r", "--name-only", ref], text=True).splitlines())
    targets = scope(paths)
    with open(os.environ["GITHUB_OUTPUT"], "a") as outputs, \
            open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print("### 実験基盤の自己点検", os.environ["GITHUB_SHA"], file=summary)
        for name, enabled in targets.items():
            print(f"{name}={int(enabled)}", file=outputs)
            status = "実行対象" if enabled else "未導入の機能があるため未実施"
            print(f"- {name}　{status}", file=summary)
    if (targets["db"] or targets["selection"]) and not targets["record"]:
        raise SystemExit("UNVERIFIED: 台帳への登録や候補の選択を試験するには、実験記録の機能が必要です。")
    if os.environ.get("REQUIRE_E2E") == "1" and not targets["e2e"]:
        raise SystemExit("UNVERIFIED: 通し試験には実験記録、選択・採点、台帳の機能が必要です。")


def check(suite, expected):
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if (not result.wasSuccessful() or result.skipped or result.expectedFailures
            or result.testsRun != expected):
        raise SystemExit(f"UNVERIFIED: expected {expected} passing tests, no skips or expected failures")


def run(name):
    loader = unittest.defaultTestLoader
    if name == "gates":
        check(loader.loadTestsFromName("research_tools.tests.test_ci_phase2"), 4)
    elif name == "record":
        suite = loader.discover("research_tools/tests", pattern="test_phase2a*.py")
        check(suite, 39)
    elif name == "selection":
        check(loader.loadTestsFromName("research_tools.tests.test_phase2c"), 23)
    elif name in ("sqlite", "postgres"):
        # Run the four DB tests explicitly. No optional skips in either group.
        postgres = {
            "test_autocommit_rejected_before_sql", "test_postgresql_17",
            "test_public_registration_with_phase2a", "test_selection_receipt_with_phase2a",
        }
        if name == "postgres" and not os.environ.get("TEST_DATABASE_URL"):
            raise SystemExit("UNVERIFIED: TEST_DATABASE_URL is required")
        from research_tools.tests.test_phase2b import CatalogTests

        methods = set(loader.getTestCaseNames(CatalogTests))
        selected = postgres if name == "postgres" else methods - postgres
        suite = unittest.TestSuite(CatalogTests(method) for method in sorted(selected))
        check(suite, 4 if name == "postgres" else 8)
    else:
        raise SystemExit(f"Unknown suite: {name}")


if __name__ == "__main__":
    if sys.argv[1] == "plan":
        plan()
    else:
        run(sys.argv[1])
