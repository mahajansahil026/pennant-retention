"""Reconcile the Phase 13 artifacts against independent training and evaluation rows."""

import csv
import hashlib
import json
import unittest
from dataclasses import replace

import joblib
import numpy as np

import build_experiments as lab


class TrialChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((lab.OUTPUT / "experiment.json").read_text())
        cls.manifest = json.loads((lab.OUTPUT / "manifest.json").read_text())
        cls.trial = joblib.load(lab.OUTPUT / "uplift.joblib")
        with (lab.OUTPUT / "trial.csv").open(newline="") as file:
            records = list(csv.DictReader(file))

        def cohort(name):
            rows = [r for r in records if r["cohort"] == name]
            result = lab.Trial(
                np.array([r["synthetic_id"] for r in rows]),
                np.array([[float(r[f]) for f in lab.FEATURES] for r in rows]),
                np.array([lab.ARMS.index(r["assignment"]) for r in rows]),
                np.array([int(r["cancelled_day"] or 0) for r in rows]),
            )
            lab.validate(result)
            np.testing.assert_array_equal(result.retained, [int(r["retained_30d"]) for r in rows])
            return result

        cls.train = cohort("train")
        cls.test_data = cohort("evaluation")

    def test_release_and_checksums(self):
        self.assertEqual(self.report["source"], "synthetic")
        self.assertEqual(self.report["run"], (lab.ml.OUTPUT / "latest.txt").read_text().strip())
        for key, digest in self.manifest["artifacts"].items():
            self.assertEqual(hashlib.sha256((lab.OUTPUT / key).read_bytes()).hexdigest(), digest)
        self.assertEqual(self.trial["metadata"]["run"], self.report["run"])
        self.assertEqual(self.train.ids.size, 12000)
        self.assertEqual(self.test_data.ids.size, 6000)
        self.assertFalse(set(self.train.ids) & set(self.test_data.ids))

    def test_training_only_reproduces_predictions(self):
        train, data = self.train, self.test_data
        self.assertEqual(lab.FEATURES, ("risk", "tenure", "recent", "previous", "idle", "decline", "new_member"))
        for x in [train.x, data.x]:
            np.testing.assert_array_equal(x[:, 4], x[:, 2] == 0)
            np.testing.assert_array_equal(x[:, 5], x[:, 2] < x[:, 3])
            np.testing.assert_array_equal(x[:, 6], x[:, 1] < 49)
        models = lab.fit_uplift(train)
        for i, model in enumerate(models):
            np.testing.assert_allclose(model[0].mean_, train.x[train.arm == i].mean(axis=0))
        probabilities = lab.predict(models, data.x)
        rows = self.report["rows"]
        self.assertEqual([r["id"] for r in rows], data.ids.tolist())
        self.assertEqual([r["day"] for r in rows], data.cancelled_day.tolist())
        self.assertEqual([r["arm"] for r in rows], data.arm.tolist())
        np.testing.assert_array_equal([r["risk"] for r in rows], data.x[:, 0])
        np.testing.assert_allclose(probabilities, [r["p"] for r in rows], atol=1e-12, rtol=0)
        np.testing.assert_allclose(probabilities, lab.predict(self.trial["models"], data.x))
        self.assertTrue(np.all((probabilities >= 0) & (probabilities <= 1)))

    def test_independent_seeded_replay(self):
        raw = lab.ml.prepare()
        _, bundle, _ = lab.strategy.load_release(lab.ml.training_rows(raw, lab.ml.FREEZE),
                                                 [r for r in raw if r.day in lab.ml.TEST])
        rebuilt = lab.synthesize(6000, lab.TEST_SEED, "E", bundle)
        for key in ("x", "arm", "cancelled_day", "ids"):
            np.testing.assert_array_equal(getattr(rebuilt, key), getattr(self.test_data, key))
        self.assertEqual([int(rebuilt.retained[rebuilt.arm == i].sum()) for i in range(3)],
                         [1602, 1695, 1672])

    def test_invalid_trials(self):
        train = self.train
        for trial in (replace(train, ids=np.repeat("X", len(train.ids))),
                      replace(train, cancelled_day=train.cancelled_day + 31),
                      replace(train, arm=np.zeros_like(train.arm)),
                      replace(train, cancelled_day=np.zeros_like(train.arm)),
                      replace(train, x=np.full_like(train.x, np.nan))):
            with self.assertRaises(ValueError):
                lab.fit_uplift(trial)
