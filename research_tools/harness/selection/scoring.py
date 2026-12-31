"""Check chosen IDs by a second ranking calculation. Score only frozen IDs."""
import math
from statistics import fmean

from research_tools.harness import run_record as rr


def verify(payload, choices):
    # Stable sorting puts the smaller ID first on a tie, even within the shortlist.
    expected = []
    for old, new in zip(payload["old"], payload["new"], strict=True):
        ids = range(len(old))
        keep = sorted(ids, key=old.__getitem__, reverse=True)[:payload["k"]]
        ranked = sorted(ids, key=new.__getitem__, reverse=True)
        first = next(i for i in ranked if i in keep)
        expected.append(dict(keep=keep, restricted=first, full=ranked[0]))
    rr.match(expected, choices, "choices")


def score(choices, truth):
    rows = []
    for s, (choice, rewards) in enumerate(zip(choices, truth, strict=True)):
        top = max(rewards)
        local = max(rewards[i] for i in choice["keep"])
        r, f = choice["restricted"], choice["full"]
        c, d = top - local, local - rewards[r]
        short, full = top - rewards[r], top - rewards[f]
        rr.require(all(math.isfinite(x) and x >= 0 for x in (c, d, short, full)), "loss")
        rr.require(math.isclose(c+d, short, abs_tol=1e-12, rel_tol=1e-12), "C + D")
        rows.append(dict(state=s, best=top, best_kept=local, J_short=rewards[r],
                         J_full=rewards[f], C=c, D=d, L_short=short, L_full=full,
                         retained=local == top))
    means = {k: fmean(row[k] for row in rows) for k in ("C", "D", "L_short", "L_full", "retained")}
    return rows, means
