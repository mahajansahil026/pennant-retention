import csv
import unittest
from dataclasses import replace
from datetime import date, timedelta

import joblib
import numpy as np

from dashboard import load_profiles, load_replay
from data_pipeline import RAW
from explanations import explain
from train_models import (
    FEATURES, FREEZE, OUTPUT, TEST, VALIDATION, fit_model, load_rows, replay, training_rows, tune,
)


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_rows()
        cls.history = training_rows(cls.rows, FREEZE)
        cls.bundle = joblib.load(OUTPUT / "models.joblib")

    def test_cutoffs_and_scaling(self):
        self.assertEqual(len(self.history), 430)
        self.assertEqual(max(r.window_end for r in self.history), date(2026, 8, 30))
        for cutoff in (*VALIDATION, FREEZE):
            train = training_rows(self.rows, cutoff)
            self.assertTrue(all((cutoff - r.day).days > 30 for r in train))
        self.assertEqual(self.bundle["features"], FEATURES)
        scaler = self.bundle["models"]["logistic"][0]
        for index, mean in enumerate(scaler.mean_):
            self.assertAlmostEqual(mean, sum(r.features[index] for r in self.history) / len(self.history))

    def test_all_explanations_reconstruct_frozen_predictions(self):
        weeks, _ = load_replay()
        load_profiles(weeks)
        samples = [r for r in self.rows if r.day in TEST]
        for name, estimator in self.bundle["models"].items():
            reference = estimator.predict_proba([r.features for r in self.history])[:, 1].mean()
            scores = estimator.predict_proba([r.features for r in samples])[:, 1]
            for row, score in zip(samples, scores):
                factor = weeks[str(row.day)]["profiles"][row.subscriber]["factors"][name]
                self.assertAlmostEqual(factor["reference"], reference, places=10)
                self.assertAlmostEqual(reference + sum(factor["impacts"]), score, places=10)

    def test_derived_change_is_attributed_to_its_workout_inputs(self):
        class ChangeModel:
            def predict_proba(self, features):
                risk = 0.5 + features[:, 3] / 10
                return np.column_stack((1 - risk, risk))

        reference, impacts = explain(ChangeModel(), np.array([[30, 2, 2, 0], [40, 4, 4, 0]]),
                                    np.array([[35, 4, 5, 1]]))
        self.assertAlmostEqual(reference, 0.5)
        np.testing.assert_allclose(impacts, [[0, -0.1, 0.2]], atol=1e-12)

    def test_future_labels_cannot_change_model_selection_or_scores(self):
        flipped = [replace(r, label=1 - r.label) if r.day >= date(2026, 8, 1) else r for r in self.rows]
        history = training_rows(flipped, FREEZE)
        self.assertEqual(history, self.history)
        chosen, audit = tune(history)
        self.assertEqual(chosen, self.bundle["settings"])
        self.assertTrue(all(r["last_training_outcome"] < r["validation_date"] for r in audit))
        retrained = {name: fit_model(name, setting, history) for name, setting in chosen.items()}
        original = replay(self.rows, self.bundle["models"])
        changed = replay(flipped, retrained)
        for first, second in zip(original, changed):
            self.assertNotEqual(first.pop("churn_next_30d"), second.pop("churn_next_30d"))
            self.assertEqual(first, second)

    def test_saved_scores_and_counts_against_cancellations(self):
        members = read_csv(RAW / "subscribers.csv")
        cancelled = {int(r["subscriber_id"]): r["cancelled_on"] for r in members}
        rankings = read_csv(OUTPUT / "rankings.csv")
        self.assertEqual(len(rankings), 234)
        for day in TEST:
            week = [r for r in rankings if r["snapshot_date"] == day.isoformat()]
            expected = {r.subscriber: r.features for r in self.rows if r.day == day}
            ids = [int(r["subscriber_id"]) for r in week]
            self.assertCountEqual(ids, list(expected))
            for name, model in self.bundle["models"].items():
                scores = model.predict_proba([expected[i] for i in ids])[:, 1]
                order = sorted(zip(scores, ids), key=lambda pair: (-pair[0], pair[1]))
                by_rank = sorted(week, key=lambda r: int(r[name + "_rank"]))
                self.assertEqual([(float(r[name + "_score"]), int(r["subscriber_id"])) for r in by_rank],
                                 order)
        report = read_csv(OUTPUT / "scorecard.csv")
        self.assertEqual(len(report), 45)
        for item in report:
            picked = [r for r in rankings if item["period"] in (r["snapshot_date"], "September")
                      and int(r[item["method"] + "_rank"]) <= int(item["budget"])]
            hits = []
            for r in picked:
                start = date.fromisoformat(r["snapshot_date"])
                end = start + timedelta(days=30)
                subscriber = int(r["subscriber_id"])
                if start.isoformat() < cancelled[subscriber] <= end.isoformat():
                    hits.append(subscriber)
            self.assertEqual(int(item["selected"]), len(picked))
            self.assertEqual(int(item["churners_found"]), len(hits))
            self.assertEqual(int(item["distinct_churners"]), len(set(hits)))
            self.assertAlmostEqual(float(item["precision"]), len(hits) / len(picked))
