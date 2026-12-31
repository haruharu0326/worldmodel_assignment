"""CI only. Two synthetic states, no simulator, training or production DB."""
import json
import os
from pathlib import Path
import subprocess
import sys

from research_tools.harness import run_record as rr
from research_tools.harness.selection import pipeline as p

MODULE = "research_tools.tests.ci_synthetic"
EXPECTED = dict(C=1, D=1.5, L_short=2.5, L_full=0, retained=0.5)


def inside(stage, image):
    """One isolated stage. Receive pins over stdin and return a receipt over stdout."""
    from research_tools.infra import check_env

    rr.require(not {"TEST_DATABASE_URL", "DATABASE_URL", "WM_DB_PASSWORD"} & os.environ.keys(),
               "DB settings in worker")
    root = Path("/case")
    args = json.load(sys.stdin)
    if stage == "select":
        rr.require(not (root / "private/truth.csv").exists(), "truth mounted during selection")
    checks = check_env.inspect_environment([root, Path(__file__), *p.SOURCES], root / "runs")
    model = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                 if line.startswith("model name"))

    def observe():
        env = rr.observe(profile="pr22-cpu", image=image, workers=1,
                         cpu_model=model, base_image=rr.BASE)
        env["libraries"]["libseccomp"] = p.isolation.version()
        return env

    env = observe()
    receipt = p.execute(root, observe, stage, "ci-synthetic", **args)
    rr.match(env, observe(), "environment")
    print(json.dumps(dict(receipt=receipt, environment=env, checks=checks)))


def compute(work):
    """Use the CI-only Worker image and mount the inputs read-only."""
    from research_tools.tests.test_phase2c import make_job

    dockerfile = Path("research_tools/infra/Dockerfile").read_text(encoding="utf-8")
    bases = [line.strip() for line in dockerfile.splitlines() if line.startswith("FROM ")]
    rr.require(bases == [f"FROM {rr.BASE}"], "Worker base image differs from run_record")
    work.mkdir()
    root, _, plan, truth = make_job(work)  # discard the fixture's simulated machine data
    runs = root / "runs"
    runs.mkdir()
    tag = os.environ["COMPOSE_PROJECT_NAME"] + "-synthetic"
    image = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", tag],
                                    text=True).strip()
    overlay = work / "worker.json"
    overlay.write_text(json.dumps({"services": {"worker": {"image": tag}}}), encoding="utf-8")
    tools = Path.cwd() / "research_tools"

    def run(stage, **kwargs):
        cmd = ["docker", "compose", "-f", "compose.yaml", "-f", str(overlay),
               "run", "--rm", "--no-deps", "--pull", "never", "-T", "--entrypoint", "python",
               "-v", f"{tools}/harness:/app/research_tools/harness:ro",
               "-v", f"{Path(__file__).resolve()}:/app/research_tools/tests/ci_synthetic.py:ro",
               "-v", f"{root}:/case:ro", "-v", f"{runs}:/case/runs:rw",
               "worker", "-B", "-m", MODULE, stage, image]
        raw = subprocess.check_output(cmd, input=rr.canonical(dict(plan_sha=plan, **kwargs)),
                                      env=dict(os.environ, WORKER_COUNT="1",
                                               WORKER_OUTPUT_DIR=str(runs)), timeout=120)
        result = rr.parse(raw)
        rr.publish(work / (stage + ".json"), result)
        print(stage, result)
        return result["receipt"]

    # Only a newly generated fixture is moved. Keep truth entirely outside the selection mount.
    private = root / "private/truth.csv"
    private.rename(work / "truth.csv")
    parent = run("select")
    (work / "truth.csv").rename(private)
    run("evaluate", parent=parent, truth_sha=truth)
    rr.publish(work / "pins.json", dict(plan=plan, truth=truth))


def verify(work):
    """Check the exact Docker outputs in a fresh PostgreSQL 17 schema; roll back on exit."""
    from research_tools.database import register
    from research_tools.tests.test_phase2b import CatalogTests
    from research_tools.tests.test_phase2c import verify_example_states

    root = work / "source"
    runs = root / "runs"
    pins = rr.read(work / "pins.json")
    sel, ev = (rr.read(work / (s + ".json")) for s in ("select", "evaluate"))
    parent, child = sel["receipt"], ev["receipt"]
    rr.match(sel["environment"], ev["environment"], "environment across stages")
    rr.require(parent[0] != child[0], "same id")
    for uid, digest in (parent, child):
        rr.check_id(uid)
        rr.require(rr.sha(runs / uid / "run.json") == digest, "changed receipt")
    choices = rr.read(runs / parent[0] / "choices.json")
    summary = rr.read(runs / child[0] / "summary.json")
    case = CatalogTests()
    case.assertEqual(choices, [dict(keep=[0, 1], restricted=1, full=2),
                               dict(keep=[2, 0], restricted=0, full=0)])
    case.assertEqual(summary, EXPECTED)
    verify_example_states(rr.read(runs / child[0] / "states.json"))
    try:
        with case.postgresql() as conn:
            for stage, (uid, digest), kwargs in [
                ("select", parent, {}),
                ("evaluate", child, dict(parent=parent, truth_sha=pins["truth"])),
            ]:
                def current(stage=stage, kwargs=kwargs):
                    return p.current(root, sel["environment"], stage, plan_sha=pins["plan"], **kwargs)
                case.assertEqual(register(conn, runs / uid, current, expected_id=uid,
                                          trusted_sha256=digest), uid)

            def rows(sql):
                return [tuple(row) for row in conn.exec_driver_sql(sql)]

            case.assertCountEqual(rows("SELECT run_id, stage, upstream_run_id, manifest_sha256 FROM runs"),
                                  [(parent[0], "select", None, parent[1]),
                                   (child[0], "evaluate", parent[0], child[1])])
            case.assertCountEqual(rows("SELECT run_id, name, value FROM metrics"),
                                  [(child[0], k, v) for k, v in summary.items()])
            outputs = [(parent[0], "choices.json"), (child[0], "summary.json"), (child[0], "states.json")]
            case.assertCountEqual(rows("SELECT run_id, path, sha256 FROM artifacts WHERE role='output'"),
                                  [(uid, path, rr.sha(runs / uid / path)) for uid, path in outputs])
    finally:
        case.doCleanups()
    print("Verified synthetic run pair, 2 complete state rows, 3 outputs, 5 metrics and rollback", parent, child, summary)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode in ("select", "evaluate"):
        inside(mode, sys.argv[2])
    else:
        {"compute": compute, "verify": verify}[mode](Path(os.environ["RUNNER_TEMP"]) / "wm-synthetic")
