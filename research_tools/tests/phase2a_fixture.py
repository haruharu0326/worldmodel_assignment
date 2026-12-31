"""Only artificial data. All hardware, package and resource values here are fixtures."""
from pathlib import Path

from research_tools.harness import run_record as rr


def fixture(root):
    source = Path(root) / "source"
    source.mkdir()
    (source / "toy.py").write_text("def score(x): return x + 1\n", encoding="utf-8")
    (source / "check.py").write_text("def valid(x, y): return y - x == 1\n", encoding="utf-8")
    (source / "x.csv").write_text("state,x\n0,3\n1,5\n", encoding="utf-8")
    spec = dict(
        experiment_id="toy-00", purpose="試走", source_kind="人工データ", analysis="事前指定",
        plan_tag="v1.0.0", changes="規約の記録例のみ。全条件・環境・測定値は架空。",
        code={"version": "toy-1", "path": "toy.py"},
        checker={"version": "toy-check-1", "path": "check.py",
                 "dependencies": {"python": "3.12.16"}},
        seeds={"train": 10, "evaluation": 11, "candidates": 12},
        conditions=dict(train_sizes=[4], distribution="人工の固定表", states=2,
                        candidate_counts=[1, 2], order="先頭から", horizons=[1],
                        comparison="人工例 A/B", aggregation="状態平均",
                        tolerances={"score": {"atol": 0, "rtol": 0}}),
        inputs={"x.csv": {"count": 2, "keys": ["state"], "finite": ["x"]}},
        outputs={"scores.csv": {"count": 2, "keys": ["state"], "finite": ["score"]}},
        completion="指定2行が揃い、キー・有限性・保存検査が完了", attempt_limit=1)
    env = dict(profile="pr22-cpu", image="fixture-worker-v1", base_image=rr.BASE,
               python="3.12.16", system="Linux", libraries=rr.LOCK.copy(),
               cpu_model="simulated-CPU", architecture="x86_64", worker_count=2,
               cpu_max="200000 100000", memory_max="4294967296",
               thread_pools=[{"api": "openblas", "threads": 1, "version": "fixture"}], gpu=None)
    return source, spec, env
