"""Leakage, service parity and recovery checks for the local operations workspace."""

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

import dashboard
import mlops as ops


class OperationsChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.service = ops.Operations(Path(folder.name))

    def test_serving_parity_every_snapshot(self):
        weeks, _ = dashboard.load_replay()
        dashboard.load_profiles(weeks)
        expected = ops.read_table(self.service.folder / "predictions.csv")
        lookup = {(r["day"], int(r["subscriber_id"])): float(r["score"]) for r in expected
                  if r["model"] == self.service.bundle["champion"]}
        for day, week in weeks.items():
            for row in week["rows"]:
                history = week["profiles"][row["id"]]["activity"]
                result = ops.score(self.service.bundle, dict(tenure_days=row["tenure"],
                                   workouts=[w["count"] for w in history]))
                self.assertAlmostEqual(result["risk_30d"], lookup.pop((day, row["id"])), places=12)
                self.assertEqual(result["features"]["activity_change_2w"], row["change"])
        self.assertEqual(lookup, {})

    def test_contract_excludes_labels_and_invalid_counts(self):
        valid = dict(tenure_days=27, workouts=[1, 2, 3, 4])
        for bad in (None, {}, dict(valid, label=1), dict(valid, subscriber_id=1),
                    dict(valid, tenure_days=26), dict(valid, tenure_days=76), dict(valid, tenure_days=27.0),
                    dict(valid, workouts=[1]*5), dict(valid, workouts=[True]*4),
                    dict(valid, workouts=[-1]*4), dict(valid, workouts=[6]*4)):
            with self.assertRaises(ops.InvalidInput):
                ops.score(self.service.bundle, bad)

    def test_reference_counts_thresholds_and_metrics(self):
        report = self.service.snapshot()
        self.assertEqual([w["metrics"]["hits"] for w in report["weeks"]], [7, 7, 8, 7])
        self.assertEqual([w["metrics"]["positives"] for w in report["weeks"]], [10, 10, 10, 9])
        self.assertAlmostEqual(report["baseline"]["recall"], 33/36)
        for week in report["weeks"]:
            for signal in week["signals"].values():
                a, b = np.array(signal["reference"]), np.array(signal["sample"])
                self.assertEqual(a.sum(), 430)
                self.assertEqual(b.sum(), week["metrics"]["rows"])
                x = (a+.5)/(a.sum()+.5*len(a))
                y = (b+.5)/(b.sum()+.5*len(b))
                self.assertAlmostEqual(signal["psi"], sum((x-y)*(np.log(x)-np.log(y))))
        self.assertEqual(ops.distribution([3]*20, [3]*20)["psi"], 0)
        self.assertGreater(ops.distribution([3]*20, [9]*20)["psi"], .25)
        self.assertGreater(ops.distribution([3]*20, [1]*20)["psi"], .25)
        fake = dict(signals={"risk": {"psi": .25}, "tenure_days": {"psi": .1}},
                    metrics={"brier": .20, "recall": .3})
        self.assertEqual({x["key"]: x["level"] for x in ops.alarms(fake, report["baseline"])},
                         {"risk": "High", "tenure_days": "Watch", "brier": "High", "recall": "High"})

    def test_request_drift_window_is_bounded_and_excludes_payloads(self):
        reference = self.service.report["weeks"][0]["signals"]
        monitor = ops.RequestMonitor(reference)
        first = dict(features={"tenure_days": 27}, risk_30d=.01)
        last = dict(features={"tenure_days": 75}, risk_30d=.94)
        for _ in range(29):
            self.assertFalse(monitor.record(first))
        self.assertEqual(monitor.summary()["psi"], {})
        self.assertTrue(monitor.record(first))
        self.assertEqual(monitor.summary()["level"], "High")
        for _ in range(100):
            monitor.record(last)
        self.assertEqual(len(monitor.window), 100)
        self.assertEqual(monitor.summary()["samples"], 100)
        self.assertTrue(all(row["risk"] == 4 for row in monitor.window))
        self.assertNotIn("risk_30d", json.dumps(monitor.summary()))

    def test_no_immature_outcomes_enter_shadow_models(self):
        s = self.service
        for day, fit in zip(ops.ml.TEST, s.snapshot()["fits"], strict=True):
            self.assertLess(fit["last"], str(day))
            future = [replace(r, label=1-r.label) if r.window_end >= day else r for r in s.rows]
            before, blob = ops.shadow(s.rows, s.spec, day, s.version)
            after, changed = ops.shadow(future, s.spec, day, s.version)
            self.assertEqual(before["version"], after["version"])
            self.assertEqual(fit, before)
            self.assertEqual(blob, changed)
            self.assertNotEqual(before["metrics"]["positives"], after["metrics"]["positives"])

    def test_idempotent_refits_repair_and_fallback(self):
        s = self.service
        before = s.snapshot()
        s.retrain()
        self.assertEqual(before["events"], s.snapshot()["events"])
        with closing(sqlite3.connect(s.db)) as db, db:
            db.execute("UPDATE fits SET artifact=? WHERE day=?", (b"broken", ops.DAYS[1]))
        self.assertFalse(s.snapshot(True)["ready"])
        s.retrain()
        self.assertTrue(s.snapshot(True)["ready"])
        with patch("mlops.shadow", side_effect=ValueError("fit failed")):
            with self.assertRaises(ValueError):
                s.retrain(ops.DAYS[0])
        after = s.snapshot()
        self.assertEqual(after["events"][0]["kind"], "Fit failed")
        self.assertEqual(before["fits"], after["fits"])
        self.assertEqual(before["release"], after["release"])

    def test_damaged_shadow_report_is_quarantined_and_rebuilt(self):
        s = self.service
        before = s.snapshot()
        for bad in ("{}", "malformed"):
            with closing(sqlite3.connect(s.db)) as db, db:
                db.execute("UPDATE fits SET summary=? WHERE day=?", (bad, ops.DAYS[0]))
            self.assertFalse(s.snapshot(True)["checks"]["Shadow versions"])
            self.assertEqual(s.snapshot()["fits"], before["fits"][1:])
            s.retrain()
            self.assertEqual(s.snapshot()["fits"], before["fits"])
            self.assertTrue(s.snapshot(True)["ready"])

    def test_concurrent_reviews_and_scores_are_recorded_once(self):
        s = self.service
        key = s.report["weeks"][0]["alerts"][0]["id"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(s.review, [key]*4))
            predictions = list(pool.map(s.predict, [dict(tenure_days=27, workouts=[1]*4)]*5))
        self.assertEqual(len({p["risk_30d"] for p in predictions}), 1)
        snapshot = s.snapshot()
        self.assertEqual(sum(e["kind"] == "Reviewed" for e in snapshot["events"]), 1)
        self.assertEqual(snapshot["health"]["requests"], 5)
        self.assertNotIn("workouts", json.dumps(snapshot["events"]))

    def test_fail_closed_when_release_changes(self):
        s = self.service
        with patch.object(s, "checks", return_value={"Serving bundle": False}):
            self.assertFalse(s.snapshot(True)["ready"])
            with self.assertRaises(RuntimeError):
                s.predict(dict(tenure_days=27, workouts=[1]*4))
            with self.assertRaises(RuntimeError):
                s.retrain(ops.DAYS[0])
        self.assertTrue(s.snapshot(True)["ready"])

    def test_ready_tracks_published_dashboards_without_mutating_release(self):
        original = ops.checksum
        for path in [ops.strategy.OUTPUT, ops.strategy.OUTPUT.with_suffix(".sha256"),
                     ops.ml.OUTPUT / "report.html", ops.experiment.OUTPUT / "experiment.json"]:
            with self.subTest(path=path), patch.object(
                ops, "checksum", side_effect=lambda p: "changed" if p == path else original(p)
            ):
                self.assertFalse(self.service.snapshot(True)["ready"])
        self.assertTrue(self.service.snapshot(True)["ready"])

    def test_policy_on_fresh_randomization(self):
        s = self.service
        ex = ops.experiment
        policy = s.report["policy"]
        self.assertNotIn(policy["seed"], [ex.TRAIN_SEED, ex.TEST_SEED])
        trial = ex.synthesize(6000, policy["seed"], "V", s.bundle)
        models = ops.joblib.load(ex.OUTPUT / "uplift.joblib")["models"]
        p = ex.predict(models, trial.x)
        plans = ops.decisions(trial.x, p)
        self.assertTrue(np.all(ops.decisions(trial.x, p, value=0)["Optimized"] == 0))
        self.assertTrue(np.all(ops.decisions(trial.x, p, cap=0)["Optimized"] == 0))
        self.assertEqual(np.count_nonzero(plans["Optimized"]), 1500)
        for item in policy["rows"]:
            gains = []
            actions = plans[item["name"]]
            for i, a in enumerate(actions):
                arm, outcome = trial.arm[i], trial.retained[i]
                gain = p[i, a] - p[i, 0]
                if arm == a:
                    gain += 3*(outcome-p[i, a])
                if arm == 0:
                    gain -= 3*(outcome-p[i, 0])
                gains.append(gain)
            self.assertAlmostEqual(sum(gains), item["saves"])
            self.assertAlmostEqual(item["net"], 120*sum(gains)-sum([0, 3, 1.5][a] for a in actions))
        for diff in policy["comparisons"]:
            self.assertLess(diff["low"], diff["net"])
            self.assertGreater(diff["high"], diff["net"])


    def test_invalid_inputs_release_and_failed_reload(self):
        week = dict(signals={}, metrics=dict(brier=None, recall=0.4))
        self.assertEqual(ops.alarms(week, dict(brier=0.1, recall=None)), [])
        service = self.service
        bundle = service.bundle
        rows = service.rows
        for sample in [[], [float("inf")]]:
            with self.assertRaisesRegex(ValueError, "distribution"):
                ops.distribution([0], sample)
        with self.assertRaisesRegex(ValueError, "Phase 13"):
            ops.validate_policy(dict(bundle, version="stale"))
        with patch.object(ops.joblib, "load", return_value={"metadata": {}}), self.assertRaisesRegex(ValueError, "metadata"):
            ops.validate_policy(bundle)
        with patch.object(ops, "checksum", side_effect=OSError):
            self.assertEqual(service.checks(), {"Release files accessible": False})
        with tempfile.TemporaryDirectory() as temp, patch.object(ops.Operations, "checks", return_value={"ready": False}):
            with self.assertRaisesRegex(ValueError, "Release check"):
                ops.Operations(Path(temp))
        model = bundle["models"][bundle["champion"]]
        with patch.object(model, "predict_proba", return_value=np.array([[0, np.nan]])), self.assertRaisesRegex(ValueError, "Nonfinite"):
            ops.score(bundle, dict(tenure_days=41, workouts=[1]*6))
        day = ops.ml.TEST[0]
        with self.assertRaisesRegex(ValueError, "training window"):
            ops.shadow(rows + rows, service.spec, day, service.version)
        with patch.object(ops.joblib, "load") as load, self.assertRaisesRegex(ValueError, "reload"):
            load.return_value.predict_proba.return_value = np.array([[1., 0.]])
            ops.shadow(rows, service.spec, day, service.version)

    def test_serving_mismatch_is_blocking(self):
        from collections import defaultdict
        service = self.service
        with self.assertRaisesRegex(ValueError, "Serving predictions"):
            ops.monitor(service.rows, ops.ml.training_rows(service.rows, ops.ml.FREEZE),
                        service.bundle, service.folder, defaultdict(lambda: -1))
