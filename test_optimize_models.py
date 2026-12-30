import csv
import hashlib
import json
import unittest
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta

import joblib
import numpy as np
from sklearn.metrics import brier_score_loss

import optimize_models as ml
from data_pipeline import RAW
from model_report import drift_stats


def records(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


class OptimizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = ml.OUTPUT / (ml.OUTPUT / "latest.txt").read_text().strip()
        cls.meta = json.loads((cls.path / "manifest.json").read_text(encoding="utf8"))
        cls.bundle = joblib.load(cls.path / "models.joblib")
        cls.rows = ml.prepare()
        cls.h = ml.training_rows(cls.rows, ml.FREEZE)
        cls.test = [r for r in cls.rows if r.day in ml.TEST]
        cls.predictions = records(cls.path / "predictions.csv")

    def test_lookback_is_complete_and_never_reads_later_workouts(self):
        # Poison every incomplete/future log. Independently calculate the derived values.
        raw = records(RAW / "workouts.csv")
        logs = {(int(r["subscriber_id"]), date.fromisoformat(r["week_start"])): int(r["workouts"])
                for r in raw}
        for row in self.rows:
            signup = row.day - timedelta(days=row.features[0])
            counts, poisoned = [], {}
            for w in range(10):
                start = signup + timedelta(weeks=w)
                key = row.subscriber, start
                if start + timedelta(days=6) <= row.day:
                    counts.append(logs.get(key, 0))
                    poisoned[key] = counts[-1]
                else:
                    poisoned[key] = 9999
            base = replace(row, features=row.features[:4])
            self.assertEqual(ml.engineer(base, signup, poisoned), row)
            idle = 0
            for x in reversed(counts):
                if x:
                    break
                idle += 1
            expected = [counts[-1], counts[-1]-counts[-2], np.mean(np.array(counts)>0),
                        idle, max(counts), np.std(counts), np.polyfit(range(len(counts)), counts, 1)[0],
                        np.mean(counts[-2:])-np.mean(counts[:-2]), sum(counts[-4:])]
            np.testing.assert_allclose(row.features[4:], expected, atol=1e-12)

    def test_expanding_folds_scaling_and_calibration_cutoffs(self):
        folds = records(self.path / "folds.csv")
        self.assertEqual(len(folds), 120)
        for fold in folds:
            day = date.fromisoformat(fold["day"])
            self.assertIn(day, ml.VALIDATION)
            allowed = [r for r in self.rows if (day-r.day).days > 30]
            self.assertEqual(len(allowed), int(fold["training"]))
            self.assertEqual(max(r.window_end for r in allowed).isoformat(), fold["last_training_label"])
            self.assertLess(date.fromisoformat(fold["last_training_label"]), day)
            self.assertLess(day + timedelta(days=30), ml.FREEZE)
        oof = records(self.path / "out_of_time.csv")
        self.assertEqual(len(oof), 24*221)
        self.assertEqual({r["day"] for r in oof}, set(map(str, ml.VALIDATION)))
        self.assertEqual(len({(r["day"], r["subscriber_id"], r["candidate"]) for r in oof}), len(oof))
        with self.assertRaises(ValueError):
            ml.fit_calibration([dict(day="2026-08-02", label=0), dict(day="2026-07-31", label=1)])
        scaler = self.bundle["models"]["logistic"][0]
        x = [r.features[:scaler.n_features_in_] for r in self.h]
        np.testing.assert_allclose(scaler.mean_, np.mean(x, axis=0))
        self.assertEqual(self.bundle["last_outcome"], "2026-08-30")

    def test_future_label_and_feature_canaries(self):
        # Mutate all data beyond the freeze, including August's immature windows.
        changed = [replace(r, label=1-r.label, features=(12345,)*len(r.features))
                   if r.window_end >= ml.FREEZE else r for r in self.rows]
        history = ml.training_rows(changed, ml.FREEZE)
        self.assertEqual(history, self.h)
        with self.assertRaises(ValueError):
            ml.train(history+[self.test[0]])
        # Repeat the complete selection, calibration and refit, then score identical inputs.
        b, board, _, _ = ml.train(history)
        self.assertEqual(b["settings"], self.bundle["settings"])
        self.assertEqual(b["calibration"], self.bundle["calibration"])
        self.assertEqual(board[0]["candidate"], self.meta["chosen"])
        alternate = [replace(r, subscriber=100000+r.subscriber, label=1-r.label) for r in self.test]
        scores = ml.predict(b, alternate)
        for method, p in ml.predict(self.bundle, self.test).items():
            np.testing.assert_allclose(scores[method], p, rtol=0, atol=1e-12)
        # A July label can affect later selection, never its own forward prediction.
        flipped = [replace(r, label=1-r.label) if r.day in ml.VALIDATION else r for r in history]
        candidate = ml.Candidate(**b["settings"][b["champion"]])
        before = ml.walk_forward(history, candidate)[1]
        after = ml.walk_forward(flipped, candidate)[1]
        self.assertEqual([r["probability"] for r in before], [r["probability"] for r in after])

    def test_scores_ranks_and_held_out_truth(self):
        cancelled = {int(r["subscriber_id"]): r["cancelled_on"] for r in records(RAW / "subscribers.csv")}
        seen = {r.subscriber for r in self.h}
        self.assertEqual(len({r.subscriber for r in self.test} & seen), 12)
        scores = ml.predict(self.bundle, self.test)
        scores.update(ml.references(self.test))
        scores["workout_drop"] = [-r.features[3] for r in self.test]
        self.assertEqual(len(self.predictions), 234*len(scores))
        for m, p in scores.items():
            for day in ml.TEST:
                pairs = sorted([(s, r.subscriber) for s, r in zip(p, self.test) if r.day == day],
                               key=lambda x: (-x[0], x[1]))
                ranked = sorted((r for r in self.predictions if r["model"] == m and r["day"] == str(day)),
                                key=lambda r: int(r["rank"]))
                self.assertEqual(len(pairs), len(ranked))
                for rank, ((score, member), result) in enumerate(zip(pairs, ranked), 1):
                    self.assertEqual((member, rank), (int(result["subscriber_id"]), int(result["rank"])))
                    self.assertAlmostEqual(float(result["score"]), score)
                    self.assertEqual(int(result["seen"]), int(member in seen))
                    self.assertEqual(int(result["label"]),
                                     int(str(day)<cancelled[member]<=str(day+timedelta(days=30))))
        for r in records(self.path / "scorecard.csv"):
            group = [p for p in self.predictions if p["model"] == r["model"]
                     and r["period"] in ("September", p["day"])
                     and (r["segment"] == "all" or p["seen"] == "0")]
            picked = [p for p in group if int(p["rank"]) <= int(r["budget"])]
            hits = [p for p in picked if int(p["label"])]
            self.assertEqual((len(picked),len(hits),len({p["subscriber_id"] for p in hits})),
                             (int(r["selected"]),int(r["hits"]),int(r["unique_hits"])))
            if r["model"] != "workout_drop":
                self.assertAlmostEqual(float(r["brier"]), brier_score_loss(
                    [int(p["label"]) for p in group], [float(p["score"]) for p in group]))

    def test_all_scorecard_segments_against_direct_metric_calculations(self):
        # Include ties and unseen subscribers. Their original rank still determines selection.
        scores = records(self.path / "scorecard.csv")
        keys = {(r["period"], r["segment"], r["model"], r["budget"]) for r in scores}
        expected = {(day, group, method, k) for day in ["September", *map(str, ml.TEST)]
                    for group in ("all", "unseen") for method in {r["model"] for r in self.predictions}
                    for k in ("25", "50", "100")}
        self.assertEqual(len(scores), len(keys))
        self.assertEqual(keys, expected)
        for row in scores:
            sample = [p for p in self.predictions if p["model"] == row["model"]
                      and row["period"] in ("September", p["day"])
                      and (row["segment"] == "all" or p["seen"] == "0")]
            positive = [float(p["score"]) for p in sample if p["label"] == "1"]
            negative = [float(p["score"]) for p in sample if p["label"] == "0"]
            all_scores = positive + negative
            self.assertEqual(int(row["members"]), len({p["subscriber_id"] for p in sample}))
            self.assertEqual(int(row["rows"]), len(sample))
            self.assertEqual(int(row["positives"]), len(positive))
            self.assertAlmostEqual(float(row["recall"]), int(row["hits"]) / len(positive))
            self.assertAlmostEqual(float(row["precision"]), int(row["hits"]) / int(row["selected"]))
            wins = sum((a > b) + .5 * (a == b) for a in positive for b in negative)
            self.assertAlmostEqual(float(row["auc"]), wins / (len(positive) * len(negative)))
            ap = sum(sum(p >= x for p in positive) / sum(s >= x for s in all_scores) for x in positive)
            self.assertAlmostEqual(float(row["ap"]), ap / len(positive))
            if row["model"] == "workout_drop":
                self.assertTrue(all(row[key] == "" for key in ("mean_risk", "ece", "brier")))
                continue
            residuals = defaultdict(float)
            for p in sample:
                risk = float(p["score"])
                bucket = sum(risk >= threshold for threshold in (.10, .15, .20, .25))
                residuals[bucket] += risk - int(p["label"])
            self.assertAlmostEqual(float(row["ece"]), sum(map(abs, residuals.values())) / len(sample))
            self.assertAlmostEqual(float(row["mean_risk"]), sum(all_scores) / len(sample))

    def test_drift_and_version_integrity(self):
        self.assertEqual(drift_stats([1,2,2], [2,1,2])["ks"], 0)
        self.assertEqual(drift_stats([1,1], [2,2])["ks"], 1)
        with self.assertRaises(ValueError):
            drift_stats([0], [np.nan])
        signals = records(self.path / "drift.csv")
        self.assertEqual(len(signals), 4*14)
        self.assertEqual(self.meta["version"], self.bundle["version"])
        self.assertEqual(self.meta["run_id"], self.path.name)
        for name, checksum in self.meta["files"].items():
            self.assertEqual(hashlib.sha256((self.path/name).read_bytes()).hexdigest(), checksum)
        self.assertEqual((self.path/"report.html").read_bytes(), (ml.OUTPUT/"report.html").read_bytes())
