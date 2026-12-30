"""Import on the host after verifying the original run. Never patch existing rows."""
import csv
from hashlib import sha256
from io import StringIO
import json
import math
from pathlib import Path
import re
from statistics import fmean


class _Conflict(ValueError):
    """A mismatch inside a transaction must roll back every table."""


def _extract_metrics(rr, folder, outputs):
    result = {}
    for name in ("summary.json", "scores.csv"):
        if name not in outputs:
            continue
        # Parse exactly the bytes whose hash was verified.
        raw = rr.file_at(folder, name).read_bytes()
        rr.require(sha256(raw).hexdigest() == outputs[name]["sha256"],
                   f"{name} changed after verification")
        if name == "scores.csv":
            rows = csv.DictReader(StringIO(raw.decode("utf-8-sig")), strict=True)
            rr.require(rows.fieldnames == ["state", "score"], "scores.csv columns")
            result["mean_score"] = fmean(float(r["score"]) for r in rows)
        else:
            obj = rr.parse(raw)
            rr.fields(obj, "C D L_short L_full retained", "summary.json")
            for key in ("C", "D", "L_short", "L_full", "retained"):
                value = obj[key]
                rr.require(type(value) in (int, float) and math.isfinite(value) and value >= 0, key)
                result[key] = value
            rr.require(result["retained"] <= 1 and
                       math.isclose(result["C"] + result["D"], result["L_short"],
                                    rel_tol=1e-12, abs_tol=1e-12), "inconsistent summary")
    rr.require(all(math.isfinite(v) for v in result.values()), "nonfinite metric")
    return result


def _insert(execute, run, digest, metrics):
    """Private projection into an existing transaction. The caller handles verification."""
    data = run["contract"]
    exp = {k: data[k] for k in ("experiment_id", "purpose", "source_kind", "analysis")}
    values = {k: run[k] for k in ("run_id", "original_run_id", "rerun_reason", "status",
                                  "started_at", "ended_at", "elapsed_seconds", "peak_memory_bytes")}
    provenance = {k: data[k] for k in ("code", "checker", "seeds", "environment",
                                      "model_pair", "task", "split", "upstream") if k in data}
    parent = data.get("upstream", {})
    if not isinstance(parent, dict):
        raise _Conflict("invalid upstream")
    values.update(experiment_id=exp["experiment_id"], stage=data.get("stage", "run"),
                  provenance=json.dumps(provenance, allow_nan=False),
                  upstream_run_id=parent.get("run_id"), plan_tag=data["plan_tag"],
                  code_version=data["code"]["version"], train_seed=str(data["seeds"]["train"]),
                  conditions=json.dumps(data["conditions"], allow_nan=False),
                  profile=data["environment"]["profile"], manifest_sha256=digest)
    execute("""INSERT INTO experiments (experiment_id, purpose, source_kind, analysis)
               VALUES (:experiment_id, :purpose, :source_kind, :analysis)
               ON CONFLICT (experiment_id) DO NOTHING""", exp)
    identity = execute("""SELECT 1 FROM experiments WHERE experiment_id=:experiment_id
                          AND purpose=:purpose AND source_kind=:source_kind
                          AND analysis=:analysis""", exp).fetchone()
    if not identity:
        raise _Conflict("experiment metadata conflict")
    if values["stage"] == "evaluate" or "upstream" in data:
        previous = execute("""SELECT stage FROM runs WHERE run_id=:uid
                              AND experiment_id=:experiment_id AND train_seed=:train_seed
                              AND manifest_sha256=:digest""",
                           dict(uid=parent.get("run_id"), digest=parent.get("sha256"),
                                experiment_id=exp["experiment_id"], train_seed=values["train_seed"])
                           ).fetchone()
        if not previous or (values["stage"] == "evaluate" and previous[0] != "select"):
            raise _Conflict("missing or inconsistent upstream")
    inserted = execute("""INSERT INTO runs
        (run_id, experiment_id, original_run_id, rerun_reason, upstream_run_id, stage, status,
         plan_tag, code_version, train_seed, conditions, provenance, profile, started_at, ended_at,
         elapsed_seconds, peak_memory_bytes, manifest_sha256)
        VALUES (:run_id, :experiment_id, :original_run_id, :rerun_reason, :upstream_run_id,
                :stage, :status, :plan_tag, :code_version, :train_seed, :conditions, :provenance,
                :profile, :started_at, :ended_at, :elapsed_seconds, :peak_memory_bytes,
                :manifest_sha256)
        ON CONFLICT (run_id) DO NOTHING RETURNING run_id""", values)
    if not inserted.fetchone():
        raise _Conflict("duplicate run_id")
    for role, files in (("input", data["input_files"]), ("output", run["outputs"])):
        for name, info in files.items():
            execute("""INSERT INTO artifacts (run_id, role, path, item_count, size_bytes, sha256)
                       VALUES (:run_id, :role, :path, :count, :bytes, :sha256)""",
                    dict(info, run_id=run["run_id"], role=role, path=name))
    for key, val in metrics.items():
        execute("INSERT INTO metrics (run_id, name, value) VALUES (:run_id, :name, :value)",
                dict(run_id=run["run_id"], name=key, value=val))


def _write(engine, run, digest, metrics):
    import sqlalchemy as sa

    if isinstance(engine, sa.engine.Connection):
        if not engine.in_transaction():
            raise _Conflict("external connection must own a transaction")
        with engine.begin_nested():
            _insert(lambda sql, args: engine.execute(sa.text(sql), args), run, digest, metrics)
    else:
        with engine.begin() as conn:
            _insert(lambda sql, args: conn.execute(sa.text(sql), args), run, digest, metrics)


def register(engine, folder, current, *, expected_id, trusted_sha256):
    """Verify with Phase 2A before opening a transaction. Never use a fallback verifier."""
    try:
        from research_tools.harness import run_record as rr
    except ImportError as exc:
        raise RuntimeError("Phase 2A run_record is required for registration") from exc
    rr.require(isinstance(trusted_sha256, str) and re.fullmatch("[0-9a-f]{64}", trusted_sha256),
               "external run.json SHA-256 required")
    folder = Path(folder)
    run = rr.reuse(folder, current, expected_id=expected_id, trusted_sha256=trusted_sha256)
    metrics = _extract_metrics(rr, folder, run["outputs"])
    try:
        _write(engine, run, trusted_sha256, metrics)
    except _Conflict as exc:
        raise rr.Hold(str(exc)) from exc
    return expected_id
