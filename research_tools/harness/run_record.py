"""One experiment group × one training seed. No training, Docker or Git calls."""
import csv
import hashlib
import json
import logging
import math
import os
import platform
import re
import sys
import tempfile
from contextvars import ContextVar
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path, PureWindowsPath
from uuid import uuid4

SCHEMA = "worldmodel.run/1"
BASE = "python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76"
LOCK = {"numpy": "2.3.5", "scipy": "1.17.0", "scikit-learn": "1.8.0",
        "joblib": "1.5.3", "threadpoolctl": "3.6.0"}
KINDS = {"試走", "予備実験", "本実験", "探索"}


class Hold(ValueError):
    """Stop here. Missing evidence never means permission to recompute."""


def require(ok, message):
    if not ok:
        raise Hold(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def parse(raw):
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    canonical(obj)  # rejects NaN, +/-Infinity and numbers overflowing float
    return obj


def read(path):
    return parse(Path(path).read_bytes())


def publish(path, obj):
    """Flush before publishing. A hard link creates the final name without replacing it."""
    path = Path(path)
    raw = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
    finally:
        # os.link is the publication point. Cleanup must not undo its outcome
        # or mask the original write/link exception.
        try:
            Path(tmp).unlink(missing_ok=True)
        except OSError as exc:
            logging.getLogger(__name__).warning("temporary file cleanup failed: %s (%s)", tmp, exc)


def fields(obj, keys, where):
    require(isinstance(obj, dict), where)
    for k in keys.split():
        require(k in obj and obj[k] not in (None, "", [], {}), f"{where}.{k}")


def known(x, key):
    require(isinstance(x, str) and x.strip() and x.strip().lower() not in
            {"?", "unknown", "未確認", "未定", "不明", "未実施", "tbd"}, key)


def positive(n, key):
    require(type(n) is int and n > 0, key)


def check_id(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value),
            "run_id")


def difference(a, b, key=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(a.keys() | b.keys()):
            child = f"{key}.{k}" if key else k
            if k not in a or k not in b:
                yield child + (" added" if k in b else " missing")
            else:
                yield from difference(a[k], b[k], child)
    elif canonical(a) != canonical(b):
        yield f"{key}: saved={str(a)[:100]} current={str(b)[:100]}"


def match(saved, current, key):
    errors = list(difference(saved, current, key))
    require(not errors, "\n".join(errors))


def check_link(path):
    """Reference only. A startup check cannot supply the experiment environment."""
    path = Path(path)
    raw = path.read_bytes()
    report = parse(raw)
    require(path.name.startswith("check-") and path.suffix == ".json" and
            report.get("report_file") == path.name and report.get("state") == "ok",
            "not a successful check report")
    fields(report, "checked_at worker_count libraries python", "check")
    return {"name": path.name, "sha256": hashlib.sha256(raw).hexdigest()}


def _versions(extras):
    """A long-lived kernel can still be using the old module after an upgrade."""
    libraries = {}
    for package in (*LOCK, *extras):
        installed = version(package)
        name = "sklearn" if package == "scikit-learn" else package.replace("-", "_")
        module = sys.modules.get(name)
        if module is not None:
            loaded = getattr(module, "__version__", None)
            if package in LOCK or loaded is not None:
                require(loaded == installed,
                        f"{package}: loaded={loaded} installed={installed}, restart the kernel")
        libraries[package] = installed
    return libraries


def observe(*, profile, image, workers, cpu_model, extras=(), gpu=None, base_image=None):
    """Call in the actual process, inside its thread limit, after numerical imports."""
    from threadpoolctl import threadpool_info

    def limit(name):
        path = Path("/sys/fs/cgroup") / name
        return path.read_text("ascii").strip() if path.is_file() else None

    pools = [{"api": p["internal_api"], "threads": p["num_threads"],
              "version": p.get("version")} for p in threadpool_info()]
    return dict(profile=profile, image=image, base_image=base_image,
                python=platform.python_version(), system=platform.system(),
                libraries=_versions(extras),
                architecture=platform.machine(), cpu_model=cpu_model, worker_count=workers,
                cpu_max=limit("cpu.max"), memory_max=limit("memory.max"),
                thread_pools=sorted(pools, key=canonical), gpu=gpu)


def validate_environment(e):
    fields(e, "profile image python system libraries architecture cpu_model worker_count "
           "cpu_max memory_max thread_pools", "environment")
    for key in ("image", "python", "system", "architecture", "cpu_model", "cpu_max", "memory_max"):
        known(e[key], "environment." + key)
    positive(e["worker_count"], "worker_count")
    require(re.fullmatch(r"(max|[1-9][0-9]*) [1-9][0-9]*", e["cpu_max"]), "cpu_max")
    require(re.fullmatch(r"max|[1-9][0-9]*", e["memory_max"]), "memory_max")
    require("gpu" in e and "base_image" in e, "environment.gpu/base_image")
    require(e["profile"] in ("pr22-cpu", "external-cpu", "cuda"), "environment.profile")
    fields(e["libraries"], " ".join(LOCK), "libraries")
    for k, value in e["libraries"].items():
        known(value, "libraries." + k)
    require(isinstance(e["thread_pools"], list), "thread_pools")
    for p in e["thread_pools"]:
        fields(p, "api threads", "thread_pools")
        known(p["api"], "thread_pools.api")
        positive(p["threads"], "thread_pools.threads")
    if e["profile"] == "pr22-cpu":
        match({"python": "3.12.16", "system": "Linux", "base_image": BASE, "gpu": None},
              {k: e[k] for k in ("python", "system", "base_image", "gpu")}, "pr22")
        match(LOCK, {k: e["libraries"][k] for k in LOCK}, "pr22.libraries")
        require(e["worker_count"] <= 32 and all(p["threads"] == 1 for p in e["thread_pools"]),
                "pr22.worker_count/thread_pools")
    if e["profile"] == "cuda":
        g = e["gpu"]
        fields(g, "name count driver cuda_runtime backend precision deterministic", "gpu")
        positive(g["count"], "gpu.count")
        require(type(g["deterministic"]) is bool, "gpu.deterministic")
        for k in ("name", "driver", "cuda_runtime", "backend", "precision"):
            known(g[k], "gpu." + k)
        require(g["backend"] in e["libraries"], "GPU backend version")
    else:
        require(e["gpu"] is None, "cpu profile with gpu")


def relative_name(name):
    """Portable, unambiguous paths relative to the job directory."""
    require(isinstance(name, str) and name and not PureWindowsPath(name).drive
            and "\\" not in name and ":" not in name
            and all(part and part not in (".", "..") and not part.endswith((".", " "))
                    for part in name.split("/")), f"invalid path {name!r}")


def validate(s):
    fields(s, "experiment_id purpose source_kind analysis plan_tag code checker seeds "
           "conditions inputs outputs completion attempt_limit", "spec")
    require(s["purpose"] in KINDS and s["source_kind"] in KINDS | {"人工データ", "該当なし"},
            "purpose/source_kind")
    require(s["analysis"] in ("事前指定", "探索的"), "analysis")
    for k in ("experiment_id", "plan_tag", "completion"):
        known(s[k], k)
    positive(s["attempt_limit"], "attempt_limit")
    fields(s["seeds"], "train", "seeds")
    for k, v in s["seeds"].items():
        require(type(v) is int and v >= 0, "seeds." + k)
    for role in ("code", "checker"):
        item = s[role]
        require(isinstance(item, dict), role)
        if role == "checker" and item.get("applicability") == "該当なし":
            require(set(item) == {"applicability", "reason"}, "checker")
            known(item.get("reason"), "checker.reason")
            continue
        fields(item, "version path", role)
        known(item["version"], role + ".version")
        relative_name(item["path"])
        if role == "checker":
            fields(item, "dependencies", role)
            require(isinstance(item["dependencies"], dict), "checker.dependencies")
            for k, v in item["dependencies"].items():
                known(v, "checker.dependencies." + k)
    require(s.get("peak_memory_scope", "unknown") in ("cgroup", "process", "unknown"),
            "peak_memory_scope")
    c = s["conditions"]
    fields(c, "train_sizes distribution states candidate_counts order horizons comparison "
           "aggregation tolerances", "conditions")
    positive(c["states"], "conditions.states")
    for k in ("distribution", "order", "comparison", "aggregation"):
        known(c[k], "conditions." + k)
    for k in ("train_sizes", "candidate_counts", "horizons"):
        require(isinstance(c[k], list), k)
        for n in c[k]:
            positive(n, k)
    require(isinstance(c["tolerances"], dict), "conditions.tolerances")
    for name, tol in c["tolerances"].items():
        require(isinstance(tol, dict), "tolerances." + name)
        for k in ("atol", "rtol"):
            t = tol.get(k)
            require(type(t) in (int, float) and math.isfinite(t) and t >= 0, name + "." + k)
    for group in ("inputs", "outputs"):
        require(isinstance(s[group], dict), group)
        names = set()
        for name, rule in s[group].items():
            relative_name(name)
            require(name.casefold() not in names, "path alias")
            names.add(name.casefold())
            require(group != "outputs" or name.casefold() not in ("run.json", "started.json"), name)
            fields(rule, "count", name)
            positive(rule["count"], name + ".count")
            if name.lower().endswith(".csv"):
                fields(rule, "keys", name)
                for k in ("keys", "finite"):
                    cols = rule.get(k, [])
                    require(isinstance(cols, list) and all(isinstance(v, str) and v.strip()
                            for v in cols) and len(cols) == len(set(cols)), name + "." + k)
            else:
                require(rule["count"] == 1, name + ": count files as 1")


def file_at(root, name):
    root = Path(root).resolve(strict=True)
    relative_name(name)
    p = (root / name).resolve(strict=True)
    require(p == root / name, name + ": path alias")
    require(p.is_relative_to(root) and p.is_file(), name)
    return p


def fingerprint(p):
    stat = p.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _recheck(watched):
    """Detect changes to earlier files while later artifacts were being read."""
    for path, before in watched:
        try:
            unchanged = path.resolve(strict=True) == path and fingerprint(path) == before
        except OSError as exc:
            raise Hold(f"{path.name}: unavailable during verification") from exc
        require(unchanged, f"{path.name}: changed during verification")


def inventory(root, rules, *, output=False, watched=None):
    items, files = {}, set()
    checked = []
    for name, rule in rules.items():
        p = file_at(root, name)
        before = fingerprint(p)
        require(before[2] > 0, name + ": empty")
        require(before[:2] not in files and (not output or p.stat().st_nlink == 1),
                name + ": aliased artifact")
        files.add(before[:2])
        n = 1
        if name.lower().endswith(".json"):
            try:
                read(p)
            except (ValueError, RecursionError) as exc:
                raise Hold(f"{name}: invalid JSON: {exc}") from exc
        if name.lower().endswith(".csv"):
            seen = set()
            with p.open(encoding="utf-8-sig", newline="") as f:
                rows = csv.DictReader(f, strict=True)
                cols = rows.fieldnames or []
                required = set(rule["keys"]) | set(rule.get("finite", []))
                require(all(c.strip() for c in cols), name + ": blank CSV header")
                require(len(set(cols)) == len(cols) and required <= set(cols), name + ": columns")
                for row in rows:
                    require(None not in row and None not in row.values(), name + ": row width")
                    key = tuple(row[k].strip() for k in rule["keys"])
                    require(all(key) and key not in seen, f"{name}: missing/duplicate {key}")
                    seen.add(key)
                    for col in rule.get("finite", []):
                        require(math.isfinite(float(row[col])), f"{name}: nonfinite {key} {col}")
            n = len(seen)
        require(n == rule["count"], f"{name}.count expected {rule['count']} got {n}")
        items[name] = {"count": n, "bytes": before[2], "sha256": sha(p)}
        require(fingerprint(p) == before, name + ": changed during verification")
        if "sha256" in rule:
            require(items[name]["sha256"] == rule["sha256"], name + ".sha256")
        checked.append((p, before))
    if watched is None:
        _recheck(checked)
    else:
        watched.extend(checked)
    return items


# Bind validation to this particular call, even when the caller accidentally
# returns a cached dict. This is a misuse guard, not authentication of the caller.
_capture = ContextVar("run_snapshot_receipt", default=None)


def fresh(current, *, watched=None):
    receipts = []
    token = _capture.set(receipts)
    try:
        value = current()
        require(receipts and seal(value) == receipts[-1][0], "current() must return a fresh snapshot")
        checked = receipts[-1][1]
        if watched is None:
            _recheck(checked)
        else:
            watched.extend(checked)
        return value
    finally:
        _capture.reset(token)


def snapshot(spec, source, environment):
    """Make a fresh snapshot of the requested job, never derive it from a previous run."""
    s = json.loads(canonical(spec))
    validate(s)
    require("input_files" not in s and "environment" not in s, "use original spec, not contract")
    validate_environment(environment)
    checked = []
    for role in ("code", "checker"):
        if "path" in s[role]:
            path = file_at(source, s[role]["path"])
            checked.append((path, fingerprint(path)))
            digest = sha(path)
            require(s[role].get("sha256", digest) == digest, role + ".sha256")
            s[role]["sha256"] = digest
    s["input_files"] = inventory(source, s["inputs"], watched=checked)
    s["environment"] = json.loads(canonical(environment))
    _recheck(checked)
    if (receipts := _capture.get()) is not None:
        receipts.append((seal(s), checked))
    return s


def seal(record):
    return hashlib.sha256(canonical(record)).hexdigest()


def start(base, current, *, operator, run_id=None, original_id=None, reason=None,
          check_report=None, record_ref=None, source_ref=None):
    """current() must take a fresh snapshot. Never start a job on reuse failure."""
    uid = uuid4().hex if run_id is None else run_id
    check_id(uid)
    known(operator, "operator")
    if original_id is not None:
        check_id(original_id)
        require(uid != original_id, "same original_id")
        known(reason, "rerun reason")
    else:
        require(reason is None, "reason without original_id")
    record = dict(schema=SCHEMA, run_id=uid, original_run_id=original_id, rerun_reason=reason,
                  operator=operator, started_at=now(), record_ref=record_ref,
                  check_report=check_report, source_ref=source_ref, contract=fresh(current))
    record["start_sha256"] = seal(record)
    folder = Path(base) / uid
    folder.mkdir(parents=True, exist_ok=False)
    publish(folder / "started.json", record)
    return folder


def check_start(folder, final=None):
    record = read(file_at(folder, "started.json"))
    require(isinstance(record, dict) and record.get("run_id") == folder.name and
            record.get("schema") == SCHEMA, "started.json")
    signature = record.pop("start_sha256", None)
    if signature is not None:
        require(signature == seal(record), "start_sha256")
        record["start_sha256"] = signature
    else:  # Earlier /1 records may be read only if the start record still matches.
        require(final is not None and "start_sha256" not in final, "missing start_sha256")
    required = {"schema", "run_id", "original_run_id", "rerun_reason", "operator",
                "started_at", "record_ref", "check_report", "source_ref", "contract"}
    require(set(record) - {"start_sha256"} == required, "started.json keys")
    if final is not None:
        match(record, {k: final[k] for k in record}, "started.json")
    return record


def check_bounds(r):
    begin, end = (datetime.fromisoformat(r[k]) for k in ("started_at", "ended_at"))
    require(begin.utcoffset() is not None and end.utcoffset() is not None and end >= begin,
            "timestamps out of order")
    peak = r["peak_memory_bytes"]
    positive(peak, "peak_memory_bytes")
    limit = r["contract"]["environment"]["memory_max"]
    if limit != "max" and peak > int(limit):
        scope = r["contract"].get("peak_memory_scope")
        raise Hold("memory_max exceeded" if scope == "cgroup" else
                   "peak above memory_max: verify measurement scope")


def finish(folder, current, *, elapsed_seconds, peak_memory_bytes, failure=None,
           last_confirmed=None, verified_output_sha256=None):
    """Publish once. Optionally require exact hashes of all previously verified outputs."""
    folder = Path(folder)
    record = check_start(folder)
    record.update(ended_at=now(), status="failed", outputs={}, last_confirmed=last_confirmed,
                  elapsed_seconds=elapsed_seconds, peak_memory_bytes=peak_memory_bytes,
                  review="未実施", independent_check="未実施", sharing="未承認")
    try:
        if failure is None:
            require(type(elapsed_seconds) in (int, float) and math.isfinite(elapsed_seconds)
                    and elapsed_seconds >= 0, "elapsed_seconds")
            check_bounds(record)
            watched = []
            match(record["contract"], fresh(current, watched=watched), "contract")
            record["outputs"] = inventory(folder, record["contract"]["outputs"],
                                          output=True, watched=watched)
            if verified_output_sha256 is not None:
                observed = {name: info["sha256"] for name, info in record["outputs"].items()}
                match(verified_output_sha256, observed, "verified outputs")
            check_start(folder, record)
            _recheck(watched)
            record["status"] = "completed"
        else:
            known(failure, "failure")
        record["failure"] = failure
    except (Exception, KeyboardInterrupt) as exc:
        record["failure"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        for k in ("elapsed_seconds", "peak_memory_bytes"):
            v = record[k]
            if type(v) not in (int, float) or not math.isfinite(v):
                record[k] = None
        record["record_sha256"] = seal(record)
        publish(folder / "run.json", record)
    return record


def reuse(folder, current, *, expected_id, trusted_sha256=None):
    """Read only. Returns verified metadata or raises Hold, never runs a fallback."""
    folder = Path(folder)
    try:
        check_id(expected_id)
        path = file_at(folder, "run.json")
        raw = path.read_bytes()
        r = parse(raw)
        require(isinstance(r, dict) and r.get("schema") == SCHEMA, "schema: expected worldmodel.run/1")
        require(r["run_id"] == folder.name == expected_id, "run_id")
        require(r["status"] == "completed" and r["failure"] is None, "not completed")
        saved = r.pop("record_sha256")
        require(saved == seal(r), "record_sha256")
        r["record_sha256"] = saved
        if trusted_sha256 is not None:
            require(hashlib.sha256(raw).hexdigest() == trusted_sha256, "external run.json SHA-256")
        check_start(folder, r)
        known(r["operator"], "operator")
        validate(r["contract"])
        validate_environment(r["contract"]["environment"])
        fields(r, "started_at ended_at operator outputs", "record")
        check_bounds(r)
        require(type(r["elapsed_seconds"]) in (int, float) and r["elapsed_seconds"] >= 0,
                "elapsed_seconds")
        if r["original_run_id"] is not None:
            check_id(r["original_run_id"])
            require(r["original_run_id"] != expected_id, "original_run_id")
            known(r["rerun_reason"], "rerun_reason")
        else:
            require(r["rerun_reason"] is None, "reason without original_id")
        watched = []
        match(r["contract"], fresh(current, watched=watched), "contract")
        match(r["outputs"], inventory(folder, r["contract"]["outputs"],
                                     output=True, watched=watched), "outputs")
        check_start(folder, r)
        require(path.read_bytes() == raw, "run.json changed during verification")
        _recheck(watched)
        return r
    except Hold:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error,
            ImportError, RuntimeError, OverflowError) as exc:
        raise Hold(f"{type(exc).__name__}: {exc}") from exc
