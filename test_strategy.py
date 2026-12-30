"""Independent checks for Phase 12 model inputs, explanations and uncertainty."""

import csv
import json
import unittest
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta

import numpy as np

import build_strategy as st
import optimize_models as ml
from data_pipeline import RAW


class StrategyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = ml.prepare()
        cls.history = ml.training_rows(rows, ml.FREEZE)
        cls.test = [r for r in rows if r.day in ml.TEST]
        cls.run_id, cls.bundle, cls.saved = st.load_release(cls.history, cls.test)
        cls.data = json.loads(st.OUTPUT.read_text(encoding="utf8"))
        cls.entries = {(day, rec["id"]): rec for day, group in cls.data["weeks"].items() for rec in group}

    def test_as_of_scores_additivity_and_no_outcome_fields(self):
        self.assertEqual(self.data["run"], self.run_id)
        self.assertEqual(self.data["version"], self.bundle["version"])
        self.assertEqual(len(self.entries), 234)
        with (RAW / "workouts.csv").open(newline="", encoding="utf-8-sig") as stream:
            logs = {(int(r["subscriber_id"]),date.fromisoformat(r["week_start"])):int(r["workouts"])
                    for r in csv.DictReader(stream)}
        for m, model in self.bundle["models"].items():
            spec = ml.Candidate(**self.bundle["settings"][m])
            base = model.predict_proba(spec.inputs(self.history))[:,1].mean()
            self.assertAlmostEqual(self.data["methods"][m]["base"], base)
            for r in self.test:
                day = str(r.day)
                entry = self.entries[day,r.subscriber]
                self.assertEqual(set(entry), {"id","values","counts","scores"})
                self.assertEqual(tuple(entry["values"]), r.features)
                signup = r.day - timedelta(days=r.features[0])
                expected = [logs.get((r.subscriber, signup+timedelta(weeks=i)), 0)
                            for i in range(10) if signup+timedelta(days=7*i+6)<=r.day]
                self.assertEqual(entry["counts"], expected)
                record = entry["scores"][m]
                self.assertEqual(set(record), {"risk","shap","boot","grid"})
                self.assertAlmostEqual(record["risk"], self.saved[day,r.subscriber,m], places=12)
                self.assertAlmostEqual(record["risk"], base+sum(record["shap"]), places=10)
                self.assertEqual(len(record["shap"]), len(self.bundle["features"][m]))
                self.assertEqual(len(record["boot"]), st.REPLICATES)
                self.assertTrue(all(0<=p<=1 for p in record["boot"]+record["grid"]))

    def test_scenario_grid_against_independent_workout_math(self):
        inputs = []
        for r in self.test:
            entry = self.entries[str(r.day), r.subscriber]
            counts = entry["counts"]
            for earlier in range(6):
                for latest in range(6):
                    weeks = counts[:-2] + [earlier, latest]
                    previous, recent = sum(weeks[-4:-2]), earlier+latest
                    active = [i+1 for i,n in enumerate(weeks) if n]
                    idle = len(weeks)-max([0]+active)
                    center = (len(weeks)-1)/2
                    slope = sum((i-center)*v for i,v in enumerate(weeks))/sum(
                        (i-center)**2 for i in range(len(weeks)))
                    inputs.append([r.features[0], previous, recent, recent-previous, latest,
                                   latest-earlier, len(active)/len(weeks), idle, max(weeks),
                                   np.std(weeks), slope, recent/2-np.mean(weeks[:-2]), sum(weeks[-4:])])
            with self.assertRaises(ValueError):
                st.scenario(r, counts+[999], 0, 0)
            with self.assertRaises(ValueError):
                st.scenario(r, counts, -1, 2)
            self.assertIsNone(st.scenario(replace(r,label=1-r.label),counts,1,1).label)
        for name, model in self.bundle["models"].items():
            expected = model.predict_proba(np.asarray(inputs)[:,:model.n_features_in_])[:,1]
            published = np.concatenate([self.entries[str(r.day),r.subscriber]["scores"][name]["grid"]
                                        for r in self.test])
            np.testing.assert_allclose(published, expected, atol=1e-12, rtol=0)

    def test_shap_symmetry_dummy_and_reproducibility(self):
        class Interaction:
            def predict_proba(self, X):
                value = X[:,0]*X[:,1]
                return np.column_stack((1-value,value))
        reference = [[0,0,0],[0,0,1]]
        base, effects = st.paired_shap(Interaction(), reference, [[1,1,2]])
        self.assertEqual(base,0)
        np.testing.assert_allclose(effects, [[.5,.5,0]])
        for m, estimator in self.bundle["models"].items():
            spec = ml.Candidate(**self.bundle["settings"][m])
            _, impacts = st.paired_shap(estimator, spec.inputs(self.history), spec.inputs(self.test[:2]))
            for effect,r in zip(impacts,self.test):
                saved = self.entries[str(r.day),r.subscriber]["scores"][m]["shap"]
                np.testing.assert_allclose(effect, saved, atol=1e-12, rtol=0)

    def test_cluster_bootstrap_uses_only_mature_whole_subscribers(self):
        samples = list(st.bootstrap_indices(self.history))
        self.assertEqual(len(samples),80)
        self.assertEqual(samples, list(st.bootstrap_indices(self.history)))
        with self.assertRaises(ValueError):
            list(st.bootstrap_indices(self.history+[self.test[0]]))
        for indices in samples:
            times = Counter(indices)
            members = {}
            for i,r in enumerate(self.history):
                self.assertEqual(members.setdefault(r.subscriber,times[i]),times[i])
            self.assertEqual(sum(members.values()),len(members))
        for name in self.bundle["models"]:
            spec = ml.Candidate(**self.bundle["settings"][name])
            actual = st.bootstrap_scores(spec,self.history,self.test,samples[:2])
            stored = [self.entries[str(r.day),r.subscriber]["scores"][name]["boot"][:2] for r in self.test]
            np.testing.assert_allclose(actual, stored, atol=5.1e-9, rtol=0)
