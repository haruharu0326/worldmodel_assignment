"""Select, then evaluate in a separately identified run. No DB or simulator."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from research_tools.harness import run_record as rr
from . import isolation, scoring, validation

HERE = Path(__file__).resolve().parent
SOURCES = [Path(rr.__file__).resolve()] + [
    HERE / name for name in ("pipeline.py", "isolation.py", "selector.py", "validation.py", "scoring.py")]
DATA = {"splits.csv", "train.npy", "valid.npy", "eval.npy", "actions.npy",
        "old.bin", "new.bin", "old.csv", "new.csv"}
ORDER = "score desc, ID asc"
TOLERANCES = {"identity": {"atol": 1e-12, "rtol": 1e-12}}


def archive_code(root):
    """Run once per new job. These files are provenance, never an import path."""
    folder = Path(root) / "code"
    folder.mkdir()
    for path in SOURCES:
        shutil.copyfile(path, folder / path.name)


def _digest(value):
    rr.require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value),
               "expected external SHA-256")
    return value


def _job(root, plan_sha):
    raw = rr.file_at(root, "job.json").read_bytes()
    rr.require(sha256(raw).hexdigest() == _digest(plan_sha), "job.json changed")
    job = rr.parse(raw)
    rr.fields(job, "task split conditions input_sha256 seeds", "job")
    for field in ("task", "split"):
        rr.known(job[field], field)
    rr.require(not set(job).intersection({"stage", "upstream", "outputs", "inputs", "model_pair",
                                         "code", "checker", "peak_memory_scope"}), "reserved field")
    pins = job.pop("input_sha256")
    rr.require(isinstance(pins, dict) and set(pins) == DATA, "unexpected input files")
    c = job["conditions"]
    rr.fields(c, "states valid_count candidate_counts horizons train_sizes", "conditions")
    rr.fields(job["seeds"], "train evaluation candidates", "seeds")
    rr.positive(c["valid_count"], "valid_count")
    rr.require(len(c["candidate_counts"]) == 2 and len(c["horizons"]) == 1, "one k, n, horizon")
    k, n = c["candidate_counts"]
    rr.require(k <= n and c["order"] == ORDER and c["aggregation"] == "state mean",
               "selection or aggregation rule")
    rr.match(TOLERANCES, c["tolerances"], "tolerances")
    job["model_pair"] = {r: pins[r + ".bin"] for r in ("old", "new")}
    inputs = {name: dict(count=1, sha256=_digest(h)) for name, h in pins.items()}
    inputs["job.json"] = dict(count=1, sha256=plan_sha)
    for path in SOURCES:
        inputs["code/" + path.name] = dict(count=1, sha256=rr.sha(path))
    inputs["splits.csv"].update(keys=["split", "state"],
                                count=c["train_sizes"][-1] + c["valid_count"] + c["states"])
    for name in ("old.csv", "new.csv"):
        inputs[name].update(count=c["states"]*n, keys=["state", "candidate"], finite=["prediction"])
    job.update(inputs=inputs, peak_memory_scope="process",
               code=dict(version="selection-1", path="code/pipeline.py"))
    return job


def current(root, env, stage, *, plan_sha, parent=None, truth_sha=None):
    """Rebuild a contract, including the external receipt of any upstream run."""
    root = Path(root)
    job = _job(root, plan_sha)
    rr.known(env["libraries"].get("libseccomp"), "libseccomp")
    job["stage"] = stage
    job["checker"] = dict(version="scoring-1", path="code/scoring.py",
                          dependencies={"python": env["python"], "numpy": env["libraries"]["numpy"]})
    if stage == "select":
        rr.require(parent is None and truth_sha is None, "select takes no truth or parent")
        job["outputs"] = {"choices.json": {"count": 1}}
    else:
        rr.require(stage == "evaluate" and isinstance(parent, (list, tuple)) and len(parent) == 2,
                   "evaluation requires a selection receipt")
        uid, digest = parent
        rr.check_id(uid)
        prev = rr.reuse(root / "runs" / uid, lambda: current(root, env, "select", plan_sha=plan_sha),
                        expected_id=uid, trusted_sha256=_digest(digest))
        job["upstream"] = dict(run_id=uid, sha256=digest)
        inputs = job["inputs"]
        inputs[f"runs/{uid}/run.json"] = dict(count=1, sha256=digest)
        inputs[f"runs/{uid}/choices.json"] = dict(count=1, sha256=prev["outputs"]["choices.json"]["sha256"])
        inputs["private/truth.csv"] = dict(count=inputs["old.csv"]["count"], keys=["state", "candidate"],
                                           finite=["J"], sha256=_digest(truth_sha))
        job["outputs"] = {name: {"count": 1} for name in ("states.json", "summary.json")}
    return rr.snapshot(job, root, env)


def _select(payload):
    with TemporaryDirectory() as empty:
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(HERE / "selector.py")],
                cwd=empty, env={}, close_fds=True, capture_output=True, timeout=30,
                input=rr.canonical(payload), check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise rr.Hold("isolated selection failed, check Linux/libseccomp and timeout") from exc
    return rr.parse(result.stdout)


def execute(root, environment, stage, operator, *, plan_sha, parent=None, truth_sha=None,
            run_id=None, original_id=None, reason=None):
    """Return a receipt (run_id, SHA-256 of run.json). Keep it outside this job."""
    root = Path(root).resolve(strict=True)
    rr.require(sys.platform == "linux", "Linux required")
    rr.require(not (root / "runs").is_symlink(), "runs directory cannot be a link")
    import resource

    def snapshot():
        env = environment()
        rr.require(env["libraries"].get("libseccomp") == isolation.version(), "libseccomp version")
        return current(root, env, stage, plan_sha=plan_sha, parent=parent, truth_sha=truth_sha)

    folder = rr.start(root / "runs", snapshot, operator=operator, run_id=run_id, source_ref="../..",
                      original_id=original_id, reason=reason)
    start = time.monotonic()
    try:
        contract = rr.check_start(folder)["contract"]
        payload, identity = validation.prepare(root, contract)
        if stage == "select":
            choices = _select(payload)
            scoring.verify(payload, choices)
            outputs = {"choices.json": choices}
        else:
            name = f"runs/{parent[0]}/choices.json"
            choices = rr.parse(validation.verified_bytes(root, contract, name))
            scoring.verify(payload, choices)
            truth = validation.load_truth(root, contract, identity)
            rows, means = scoring.score(choices, truth)
            outputs = {"states.json": rows, "summary.json": means}
        verified = {}
        for name, obj in outputs.items():
            rr.publish(folder / name, obj)
            raw = rr.file_at(folder, name).read_bytes()
            rr.match(obj, rr.parse(raw), name)
            verified[name] = sha256(raw).hexdigest()
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    except (Exception, KeyboardInterrupt) as exc:
        rr.finish(folder, snapshot, elapsed_seconds=time.monotonic()-start, peak_memory_bytes=None,
                  failure=f"{type(exc).__name__} {str(exc)[:200]}", last_confirmed="started.json")
        raise
    saved = rr.finish(folder, snapshot, elapsed_seconds=time.monotonic()-start,
                      peak_memory_bytes=peak, verified_output_sha256=verified)
    raw = rr.file_at(folder, "run.json").read_bytes()
    rr.match(saved, rr.parse(raw), "run.json")
    return folder.name, sha256(raw).hexdigest()
