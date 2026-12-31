"""Single-use child. Only numeric prediction matrices and k arrive over stdin."""
import json
import os
import sys


def choose(old, new, k):
    ids = range(len(old))
    keep = sorted(ids, key=lambda i: (-old[i], i))[:k]

    def best(group):
        return min(group, key=lambda i: (-new[i], i))

    return dict(keep=keep, restricted=best(keep), full=best(ids))


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from isolation import restrict_files

    restrict_files()
    data = json.load(sys.stdin)
    if set(data) != {"k", "old", "new"}:
        raise ValueError("unexpected selector input")
    choices = [choose(a, b, data["k"]) for a, b in zip(data["old"], data["new"], strict=True)]
    json.dump(choices, sys.stdout, allow_nan=False)
