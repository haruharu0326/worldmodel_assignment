"""Synthetic data only. Selection runs in an actual restricted Linux child."""
import csv
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from research_tools.harness import run_record as rr
from research_tools.harness.selection import pipeline as p, scoring, validation as v
from research_tools.tests.phase2a_fixture import fixture


def write(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


def read(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def make_job(directory):
    root, spec, env = fixture(directory)
    for name in ("inputs", "outputs", "code", "checker"):
        del spec[name]
    env["libraries"]["libseccomp"] = p.isolation.version()
    p.archive_code(root)
    starts = np.array([[0., 1.], [1., 2.]], dtype="<f8")
    actions = np.arange(12, dtype="<f8").reshape(2, 3, 2, 1)
    np.save(root/"actions.npy", actions)
    split_rows = [["split", "state", "source_id"]]
    for role, values in (("train", starts+10), ("valid", starts+20), ("eval", starts)):
        np.save(root/(role+".npy"), values)
        split_rows.extend([[role, i, f"{role}-{i}"] for i in range(2)])
    write(root/"splits.csv", split_rows)
    (root/"private").mkdir()
    header = ["state", "candidate", "start_sha256", "actions_sha256"]
    for role, values in (("old", [[3, 2, 2], [3, 1, 4]]),
                         ("new", [[1, 3, 4], [5, 1, 5]]),
                         ("truth", [[7, 4, 9], [10, 10, 2]])):
        if role == "truth":
            table = root/"private/truth.csv"
            rows, extra = [header + ["J"]], []
        else:
            table = root/(role+".csv")
            model = root/(role+".bin")
            model.write_bytes(("synthetic-" + role).encode())
            rows, extra = [header + ["model_sha256", "prediction"]], [rr.sha(model)]
        for s, row in enumerate(values):
            for j, value in enumerate(row):
                rows.append([s, j, v.array_hash(starts[s]), v.array_hash(actions[s, j]), *extra, value])
        if role == "new":
            rows[1:] = rows[:0:-1]
        write(table, rows)
    spec.update(task="synthetic-2", split="split-1", experiment_id="toy-select", analysis="探索的",
                completion="指定した全状態の選択または採点を照合して保存",
                input_sha256={name: rr.sha(root/name) for name in p.DATA})
    spec["conditions"].update(train_sizes=[2], valid_count=2, candidate_counts=[2, 3],
                              order=p.ORDER, horizons=[2], aggregation="state mean",
                              comparison="old shortlist vs full", tolerances=p.TOLERANCES)
    rr.publish(root/"job.json", spec)
    return root, env, rr.sha(root/"job.json"), rr.sha(root/"private/truth.csv")


def verify_example_states(rows):
    """Hand-computed from the two truth rows in make_job, independent of scoring.score."""
    expected = [
        dict(state=0, best=9.0, best_kept=7.0, J_short=4.0, J_full=9.0,
             C=2.0, D=3.0, L_short=5.0, L_full=0.0, retained=False),
        dict(state=1, best=10.0, best_kept=10.0, J_short=10.0, J_full=10.0,
             C=0.0, D=0.0, L_short=0.0, L_full=0.0, retained=True),
    ]
    rr.match(expected, rows, "states.json")


class Selection(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.env, self.plan, self.truth = make_job(Path(tmp.name))
        self.runs = self.root/"runs"
        self.private = self.root/"private/truth.csv"

    def select(self, **options):
        return p.execute(self.root, lambda: self.env, "select", "test", plan_sha=self.plan, **options)

    def evaluate(self, parent, **options):
        return p.execute(self.root, lambda: self.env, "evaluate", "test", plan_sha=self.plan,
                         parent=parent, truth_sha=self.truth, **options)

    def repin(self, change=None):
        # Model a newly approved, but semantically inconsistent, upstream manifest.
        path = self.root/"job.json"
        job = rr.read(path)
        if change:
            change(job)
        job["input_sha256"] = {name: rr.sha(self.root/name) for name in p.DATA}
        path.write_bytes(rr.canonical(job))
        self.plan = rr.sha(path)

    def test_no_truth_then_hand_computed_losses(self):
        raw = self.private.read_bytes()
        self.private.unlink()
        selected = self.select()
        folder = self.runs/selected[0]
        self.assertNotIn("private/truth.csv", rr.read(folder/"run.json")["contract"]["inputs"])
        self.assertEqual(rr.read(folder/"choices.json"),
                         [dict(keep=[0, 1], restricted=1, full=2),
                          dict(keep=[2, 0], restricted=0, full=0)])
        self.private.write_bytes(raw)
        uid, digest = self.evaluate(selected)
        self.assertNotEqual(uid, selected[0])
        result = self.runs/uid
        self.assertEqual(rr.sha(result/"run.json"), digest)
        self.assertEqual(rr.read(result/"run.json")["contract"]["upstream"],
                         {"run_id": selected[0], "sha256": selected[1]})
        self.assertEqual(rr.read(result/"summary.json"),
                         dict(C=1, D=1.5, L_short=2.5, L_full=0, retained=0.5))
        verify_example_states(rr.read(result/"states.json"))

    def test_swapped_state_values_keep_the_same_mean(self):
        uid, _ = self.evaluate(self.select())
        rows = rr.read(self.runs/uid/"states.json")
        for key in ("state", "D", "L_short", "J_full", "retained"):
            with self.subTest(key=key):
                swapped = [dict(row) for row in rows]
                swapped[0][key], swapped[1][key] = rows[1][key], rows[0][key]
                with self.assertRaisesRegex(rr.Hold, "states.json"):
                    verify_example_states(swapped)

    def test_changed_output_between_readback_and_finish(self):
        parent = self.select()
        for filename in ("choices.json", "states.json", "summary.json"):
            with self.subTest(filename=filename):
                uid = "changed-" + Path(filename).stem
                path = self.runs/uid/filename

                def observe():
                    # The final environment observation follows output validation.
                    if path.exists():
                        path.write_bytes(b"{}")
                    return self.env

                select = filename == "choices.json"
                options = {} if select else dict(parent=parent, truth_sha=self.truth)
                with self.assertRaisesRegex(rr.Hold, "verified outputs"):
                    p.execute(self.root, observe, "select" if select else "evaluate", "test",
                              plan_sha=self.plan, run_id=uid, **options)
                self.assertEqual(rr.read(path.parent/"run.json")["status"], "failed")

    def test_kernel_denies_readable_truth_after_lock(self):
        self.assertTrue(self.private.read_bytes())
        code = """
import sys, os, errno
sys.path.insert(0, sys.argv[1])
from isolation import restrict_files
restrict_files()
for opener in (lambda: open(sys.argv[2], 'rb'), lambda: os.open(sys.argv[2], os.O_RDONLY)):
    try:
        opener()
    except PermissionError as exc:
        if exc.errno != errno.EACCES:
            raise
    else:
        raise RuntimeError('truth readable')
print('denied')
"""
        result = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(p.HERE),
                                 str(self.private)], input=b"", capture_output=True, env={},
                                close_fds=True, timeout=10, check=True)
        self.assertEqual(result.stdout.strip(), b"denied")

    def test_child_input_has_only_predictions(self):
        with patch.object(subprocess, "run", wraps=subprocess.run) as run:
            self.select()
        args, kw = run.call_args
        self.assertEqual(set(json.loads(kw["input"])), {"old", "new", "k"})
        self.assertNotIn(str(self.root), str(args))
        self.assertTrue(kw["close_fds"])
        self.assertEqual(kw["env"], {})

    def test_no_fallback_after_child_failure(self):
        with patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "child")):
            with self.assertRaisesRegex(rr.Hold, "isolated"):
                self.select(run_id="fail")
        folder = self.runs/"fail"
        self.assertFalse((folder/"choices.json").exists())
        self.assertEqual(rr.read(folder/"run.json")["status"], "failed")

    def test_truth_column_in_prediction(self):
        path = self.root/"old.csv"
        data = read(path)
        for i, row in enumerate(data):
            row.append("J" if i == 0 else "0")
        write(path, data)
        self.repin()
        with self.assertRaisesRegex(rr.Hold, "header"):
            self.select(run_id="bad")
        self.assertEqual(rr.read(self.runs/"bad/run.json")["status"], "failed")

    def test_model_and_state_action_misalignment(self):
        path = self.root/"new.csv"
        data = read(path)
        for column in (2, 3, 4):
            with self.subTest(column=column):
                rows = [r[:] for r in data]
                rows[1][column] = "a"*64
                write(path, rows)
                self.repin()
                with self.assertRaisesRegex(rr.Hold, "state/action|model_sha256"):
                    self.select()

    def test_array_must_agree_with_action_digest(self):
        path = self.root/"actions.npy"
        np.save(path, np.load(path)[:, :, ::-1, :])
        self.repin()
        with self.assertRaisesRegex(rr.Hold, "state/action"):
            self.select()

    def test_same_source_across_splits(self):
        path = self.root/"splits.csv"
        data = read(path)
        data[3][-1] = data[1][-1]
        write(path, data)
        self.repin()
        with self.assertRaisesRegex(rr.Hold, "source_id"):
            self.select()

    def test_same_state_even_if_source_renamed(self):
        data = np.load(self.root/"train.npy")
        data[0] = [-0., 1.]
        np.save(self.root/"train.npy", data)
        self.repin()
        with self.assertRaisesRegex(rr.Hold, "state contents"):
            self.select()

    def test_bad_table_rows(self):
        path = self.root/"old.csv"
        data = read(path)
        for field, value in ((0, "01"), (1, "3"), (-1, "nan"), (-1, "inf")):
            with self.subTest(field=field, value=value):
                rows = [r[:] for r in data]
                rows[1][field] = value
                write(path, rows)
                self.repin()
                with self.assertRaises(rr.Hold):
                    self.select()
        for rows in (data[:-1], data[:-1]+[data[1]]):
            write(path, rows)
            self.repin()
            with self.assertRaises(rr.Hold):
                self.select()

    def test_bad_raw_arrays(self):
        path = self.root/"actions.npy"
        data = np.load(path)
        for array in (data.astype("f4"), data[..., 0], np.full_like(data, np.inf)):
            np.save(path, array)
            self.repin()
            with self.assertRaises(rr.Hold):
                self.select()

    def test_plan_pin_and_weight_pin(self):
        saved = self.plan
        self.repin(lambda j: j.update(split="changed"))
        self.plan = saved
        with self.assertRaisesRegex(rr.Hold, "job.json"):
            self.select()
        self.plan = rr.sha(self.root/"job.json")
        (self.root/"new.bin").write_bytes(b"unexpected")
        with self.assertRaisesRegex(rr.Hold, "new.bin"):
            self.select()

    def test_recheck_prevents_wrong_frozen_choice(self):
        bad = [dict(keep=[0, 1], restricted=0, full=2), dict(keep=[2, 0], restricted=0, full=0)]
        with patch.object(p, "_select", return_value=bad):
            with self.assertRaisesRegex(rr.Hold, "choices"):
                self.select(run_id="broken")
        self.assertFalse((self.runs/"broken/choices.json").exists())

    def test_receipt_required_and_tamper_stops_before_truth(self):
        parent = self.select()
        self.private.unlink()
        for receipt in (None, (parent[0], None), (parent[0], "0"*64)):
            with self.assertRaises(rr.Hold):
                self.evaluate(receipt)
        (self.runs/parent[0]/"choices.json").write_bytes(b"[]")
        with self.assertRaisesRegex(rr.Hold, "outputs"):
            self.evaluate(parent)
        self.assertEqual(len(list(self.runs.iterdir())), 1)

    def test_full_truth_grid_required(self):
        parent = self.select()
        data = read(self.private)
        write(self.private, data[:-1])
        self.truth = rr.sha(self.private)
        with self.assertRaisesRegex(rr.Hold, "count"):
            self.evaluate(parent)
        data[1][2] = "1"*64
        write(self.private, data)
        self.truth = rr.sha(self.private)
        with self.assertRaisesRegex(rr.Hold, "state/action"):
            self.evaluate(parent)

    def test_swapped_truth_pin_or_environment(self):
        parent = self.select()
        self.truth = "0"*64
        with self.assertRaisesRegex(rr.Hold, "truth.csv"):
            self.evaluate(parent)
        self.env["worker_count"] = 1
        with self.assertRaisesRegex(rr.Hold, "worker_count"):
            self.evaluate(parent)

    def test_all_kept_and_tied_maximum(self):
        self.repin(lambda j: j["conditions"].update(candidate_counts=[3, 3]))
        uid, _ = self.evaluate(self.select())
        rows = rr.read(self.runs/uid/"states.json")
        self.assertTrue(all(r["retained"] and r["C"] == 0 and r["L_short"] == r["L_full"]
                            for r in rows))
        # A tied optimum is retained even if the smallest optimal ID was excluded.
        rows, _ = scoring.score([dict(keep=[1], restricted=1, full=0)], [[9, 9]])
        self.assertTrue(rows[0]["retained"])

    def test_three_candidates_all_ties_and_positive_affine_invariance(self):
        from itertools import product

        scores = list(product((-1, 0, 1), repeat=3))
        old, new = zip(*product(scores, repeat=2))
        for k in (1, 2, 3):
            batch = dict(k=k, old=old, new=new)
            frozen = p._select(batch)
            scoring.verify(batch, frozen)
            scaled = [[4*x+9 for x in row] for row in new]
            self.assertEqual(p._select(dict(k=k, old=old, new=scaled)), frozen)

    def test_same_predictions_changed_truth(self):
        first = self.select()
        rows = read(self.private)
        rows[3][-1] = "-10"
        write(self.private, rows)
        self.truth = rr.sha(self.private)
        second = self.select(original_id=first[0], reason="人工入力の分離確認")
        self.assertEqual((self.runs/first[0]/"choices.json").read_bytes(),
                         (self.runs/second[0]/"choices.json").read_bytes())
        uid, _ = self.evaluate(second)
        summary = rr.read(self.runs/uid/"summary.json")
        self.assertLess(summary["L_short"], summary["L_full"])

    def test_nonfinite_loss_fails_without_partial_summary(self):
        parent = self.select()
        rows = read(self.private)
        rows[2][-1], rows[3][-1] = "-1e308", "1e308"
        write(self.private, rows)
        self.truth = rr.sha(self.private)
        with self.assertRaisesRegex(rr.Hold, "loss"):
            self.evaluate(parent, run_id="overflow")
        self.assertFalse((self.runs/"overflow/summary.json").exists())
        self.assertEqual(rr.read(self.runs/"overflow/run.json")["status"], "failed")

    def test_changed_saved_summary_fails_on_reuse(self):
        parent = self.select()
        uid, digest = self.evaluate(parent)
        folder = self.runs/uid

        def snapshot():
            return p.current(self.root, self.env, "evaluate", plan_sha=self.plan,
                             parent=parent, truth_sha=self.truth)

        rr.reuse(folder, snapshot, expected_id=uid, trusted_sha256=digest)
        (folder/"summary.json").write_bytes(b"{}")
        with self.assertRaisesRegex(rr.Hold, "outputs"):
            rr.reuse(folder, snapshot, expected_id=uid, trusted_sha256=digest)
