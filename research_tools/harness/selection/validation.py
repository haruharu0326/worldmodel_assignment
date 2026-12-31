"""Join predictions by raw initial state and action sequence, before opening J."""
import csv
import hashlib
import io
import math

import numpy as np

from research_tools.harness import run_record as rr


def array_hash(array):
    """SHA-256 of a canonical JSON header followed by C-order little-endian f64."""
    a = np.array(array, dtype="<f8", order="C", copy=True)
    rr.require(np.isfinite(a).all(), "nonfinite array")
    a[a == 0] = 0.0  # Treat +0 and -0 as the same state, without mutating input.
    digest = hashlib.sha256(rr.canonical({"dtype": "<f8", "shape": list(a.shape)}))
    digest.update(a.tobytes())
    return digest.hexdigest()


def verified_bytes(root, contract, name):
    # Hash the same bytes we parse, including for the deferred truth table.
    raw = rr.file_at(root, name).read_bytes()
    pinned = contract["input_files"].get(name, {}).get("sha256")
    rr.require(hashlib.sha256(raw).hexdigest() == pinned, name + ": sha256")
    return raw


def _array(root, contract, name, shape):
    stream = io.BytesIO(verified_bytes(root, contract, name))
    rr.require(stream.getvalue().startswith(b"\x93NUMPY"), name + ": expected .npy")
    try:
        a = np.load(stream, allow_pickle=False)
    except (ValueError, EOFError, OSError) as exc:
        raise rr.Hold(name + ": invalid .npy") from exc
    rr.require(not stream.read(1) and a.dtype.str == "<f8" and a.flags.c_contiguous,
               name + ": expected one C-order <f8 array")
    rr.require(a.shape[:-1] == shape and a.shape[-1] > 0, name + ": shape")
    rr.require(np.isfinite(a).all(), name + ": nonfinite")
    return a


def _rows(root, contract, name, header):
    data = verified_bytes(root, contract, name)
    try:
        rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        rr.require(next(rows, None) == header, name + ": header")
        for row in rows:
            rr.require(len(row) == len(header), name + ": width")
            yield row
    except (csv.Error, UnicodeError) as exc:
        raise rr.Hold(name + ": invalid CSV") from exc


def _splits(root, contract, counts):
    states, features = {}, None
    for split, count in counts.items():
        data = _array(root, contract, split + ".npy", (count,))
        if features is None:
            features = data.shape[1]
        rr.require(data.shape[1] == features, split + ": features")
        states[split] = [array_hash(row) for row in data]

    pending = {(split, str(i)): digest for split, hashes in states.items()
               for i, digest in enumerate(hashes)}
    owners = {}
    for split, state, source in _rows(root, contract, "splits.csv", ["split", "state", "source_id"]):
        digest = pending.pop((split, state), None)
        rr.require(digest is not None, "splits.csv: duplicate or invalid state")
        rr.require(source and source == source.strip(), "splits.csv: source_id")
        for kind, value in (("source_id", source), ("state contents", digest)):
            rr.require(owners.setdefault((kind, value), split) == split,
                       "cross-split overlap: " + kind)
    rr.require(not pending, "splits.csv: missing state")
    return states["eval"]


def _grid(root, contract, name, identity, model=None):
    starts, actions = identity
    header = ["state", "candidate", "start_sha256", "actions_sha256"]
    header += ["J"] if model is None else ["model_sha256", "prediction"]
    states = {str(i): i for i in range(len(starts))}
    candidates = {str(i): i for i in range(len(actions[0]))}
    values = [[None] * len(candidates) for _ in starts]
    for s, c, start, action, *tail in _rows(root, contract, name, header):
        rr.require(s in states and c in candidates, name + ": invalid state or candidate")
        i, j = states[s], candidates[c]
        rr.require(values[i][j] is None, name + ": duplicate key")
        rr.require(start == starts[i] and action == actions[i][j], name + ": state/action mismatch")
        rr.require(model is None or tail[0] == model, name + ": model_sha256")
        try:
            value = float(tail[-1])
        except ValueError as exc:
            raise rr.Hold(name + ": invalid score") from exc
        rr.require(math.isfinite(value), name + ": nonfinite score")
        values[i][j] = value
    rr.require(all(None not in row for row in values), name + ": incomplete grid")
    return values


def prepare(root, contract):
    """Only send k and the two ordered prediction matrices to the selector."""
    plan = contract["conditions"]
    rr.positive(plan.get("valid_count"), "valid_count")
    rr.require(len(plan["candidate_counts"]) == 2 and len(plan["horizons"]) == 1,
               "expected [k, n] and [horizon]")
    k, n = plan["candidate_counts"]
    rr.require(k <= n, "k exceeds n")
    count = plan["states"]
    starts = _splits(root, contract, {"train": plan["train_sizes"][-1],
                                    "valid": plan["valid_count"], "eval": count})
    actions = _array(root, contract, "actions.npy", (count, n, plan["horizons"][0]))
    identity = starts, [[array_hash(seq) for seq in row] for row in actions]
    payload = {"k": k}
    pair = contract.get("model_pair")
    rr.fields(pair, "old new", "model_pair")
    for role in ("old", "new"):
        name = role + ".bin"
        digest = contract["input_files"].get(name, {}).get("sha256")
        rr.require(pair[role] == digest == rr.sha(rr.file_at(root, name)), name + ": sha256")
        payload[role] = _grid(root, contract, role + ".csv", identity, digest)
    return payload, identity


def load_truth(root, contract, identity):
    """After selection, verify J for the entire grid, including excluded candidates."""
    return _grid(root, contract, "private/truth.csv", identity)
