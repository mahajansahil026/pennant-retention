"""Publish as-of explanations and activity simulations for the Phase 11 challengers."""

import csv
import hashlib
import json
import os
import sqlite3
import tempfile
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import joblib
import numpy as np

import optimize_models as ml
from data_pipeline import DATABASE, ROOT
from train_models import FREEZE, TEST, Snapshot, training_rows


OUTPUT = ROOT / "data" / "phase12" / "strategy.json"
REPLICATES = 80
MAX_WORKOUTS = 5
SEED = 1207


def load_release(history, test):
    run_id = (ml.OUTPUT / "latest.txt").read_text().strip()
    if len(run_id) != 16 or any(c not in "0123456789abcdef" for c in run_id):
        raise ValueError("Invalid Phase 11 run ID")
    folder = ml.OUTPUT / run_id
    meta = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
    for name in ("models.joblib", "predictions.csv"):
        if hashlib.sha256((folder/name).read_bytes()).hexdigest() != meta["files"][name]:
            raise ValueError(f"Phase 11 file has changed: {name}")
    if (meta["run_id"] != run_id or meta["packages"] != ml.VERSIONS or
            meta["train_hash"] != ml.digest([vars(r) for r in history]) or
            meta["test_hash"] != ml.digest([vars(r) for r in test])):
        raise ValueError("Rebuild Phase 11 using the current environment and data")
    bundle = joblib.load(folder / "models.joblib")
    if bundle["freeze"] != str(FREEZE) or bundle["version"] != meta["version"]:
        raise ValueError("Wrong model release")
    with (folder / "predictions.csv").open(newline="", encoding="utf-8") as stream:
        saved = {(r["day"], int(r["subscriber_id"]), r["model"]): float(r["score"])
                 for r in csv.DictReader(stream)}
    return run_id, bundle, saved


def paired_shap(estimator, background, examples, seed=SEED):
    """Permutation SHAP on P(churn), one random order and its reverse per training row."""
    reference = np.asarray(background, dtype=float)
    X = np.asarray(examples, dtype=float)
    n, d = reference.shape
    rng = np.random.default_rng(seed)
    # A shared set of permutations reduces noise in comparisons across subscribers.
    order = np.array([rng.permutation(d) for _ in range(n)])
    order = np.concatenate((order, order[:, ::-1]))
    inverse = np.argsort(order, axis=1)
    mask = inverse[:, None, :] < np.arange(d+1)[None, :, None]
    base = float(estimator.predict_proba(reference)[:, 1].mean())
    repeated = np.tile(reference, (2, 1))
    impacts = []
    for start in range(0, len(X), 8):
        batch = X[start:start+8]
        hybrids = np.where(mask, batch[:, None, None, :], repeated[:, None, :])
        probs = estimator.predict_proba(hybrids.reshape(-1, d))[:, 1].reshape(len(batch), 2*n, d+1)
        increments = np.diff(probs, axis=2)
        per_feature = np.take_along_axis(increments, inverse[None, :, :], axis=2)
        impacts.extend(per_feature.mean(axis=1))
    impacts = np.asarray(impacts)
    if not np.allclose(base + impacts.sum(axis=1), estimator.predict_proba(X)[:, 1],
                       atol=1e-10, rtol=0):
        raise ValueError("SHAP contributions do not reconstruct model scores")
    return base, impacts


def bootstrap_indices(history, repeats=REPLICATES):
    """Resample people, retaining all of a person's snapshot rows as a single cluster."""
    if not history or any(r.window_end >= FREEZE for r in history):
        raise ValueError("Only mature pre-freeze labels can enter bootstrap refits")
    groups = defaultdict(list)
    for i, row in enumerate(history):
        groups[row.subscriber].append(i)
    keys = sorted(groups)
    rng = np.random.default_rng(SEED)
    for _ in range(repeats):
        ids = rng.choice(keys, size=len(keys), replace=True)
        indices = [i for member in ids for i in groups[member]]
        if len({history[i].label for i in indices}) != 2:
            raise ValueError("A bootstrap sample lacks a class")
        yield indices


def bootstrap_scores(candidate, history, examples, samples):
    X = candidate.inputs(examples)
    return np.asarray([candidate.fit([history[i] for i in indices]).predict_proba(X)[:, 1]
                       for indices in samples]).T


def activities(rows, database=DATABASE):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        workouts = {(i, date.fromisoformat(start)): n for i, start, n in
                    db.execute("SELECT subscriber_id, week_start, workouts FROM workouts")}
    for row in rows:
        tenure = row.features[0]
        signup = row.day - timedelta(days=tenure)
        counts = [workouts.get((row.subscriber, signup + timedelta(weeks=i)), 0)
                  for i in range((tenure+1)//7)]
        if max(counts[-2:]) > MAX_WORKOUTS:
            raise ValueError("Review scenario limits for a new release")
        yield counts


def scenario(row, counts, earlier, latest):
    """Recompute every feature from an edited history; no outcome enters this calculation."""
    tenure = row.features[0]
    if not 4 <= len(counts) == (tenure+1)//7 <= 10:
        raise ValueError("Incomplete or future workout history")
    if any(type(x) is not int or not 0 <= x <= MAX_WORKOUTS for x in (earlier, latest)):
        raise ValueError("Workout edits must be whole counts within the scenario limits")
    signup = row.day - timedelta(days=tenure)
    weeks = [*counts[:-2], earlier, latest]
    recent, previous = sum(weeks[-2:]), sum(weeks[-4:-2])
    inputs = Snapshot(row.day, row.subscriber, (tenure, previous, recent, recent-previous), None)
    logs = {(row.subscriber, signup + timedelta(weeks=i)): x for i, x in enumerate(weeks)}
    return ml.engineer(inputs, signup, logs)


def generate():
    rows = ml.prepare()
    history, test = training_rows(rows, FREEZE), [r for r in rows if r.day in TEST]
    run_id, bundle, saved = load_release(history, test)
    live = [Snapshot(r.day, r.subscriber, r.features, None) for r in test]
    logs = list(activities(live))
    grid = range(MAX_WORKOUTS+1)
    simulations = [scenario(r, counts, a, b) for r, counts in zip(live, logs) for a in grid for b in grid]
    samples = list(bootstrap_indices(history))
    members = [dict(id=r.subscriber, counts=counts, values=r.features, scores={})
               for r, counts in zip(live, logs)]
    methods = {}
    for name, estimator in bundle["models"].items():
        print(f"Explaining {name} and refitting {REPLICATES} subscriber samples", flush=True)
        spec = ml.Candidate(**bundle["settings"][name])
        fields = bundle["features"][name]
        if fields != ml.SCHEMAS[spec.schema]:
            raise ValueError("Model input schema mismatch")
        X = spec.inputs(live)
        scores = estimator.predict_proba(X)[:, 1]
        base, shap = paired_shap(estimator, spec.inputs(history), X)
        adjusted = estimator.predict_proba(spec.inputs(simulations))[:, 1].reshape(len(test), -1)
        uncertainty = bootstrap_scores(spec, history, live, samples)
        methods[name] = dict(base=base, fields=fields)
        for i, (row, counts) in enumerate(zip(live, logs)):
            observed = counts[-2]*len(grid) + counts[-1]
            published = saved[str(row.day), row.subscriber, name]
            if (abs(published-scores[i]) > 1e-12 or
                    not np.allclose(simulations[i*len(grid)**2+observed].features, row.features) or
                    abs(scores[i]-adjusted[i, observed]) > 1e-12):
                raise ValueError("Historical score or scenario anchor differs from the original")
            members[i]["scores"][name] = dict(risk=float(scores[i]), shap=shap[i].tolist(),
                                              grid=adjusted[i].tolist(), boot=uncertainty[i].round(8).tolist())
    weeks = {str(day): [member for r, member in zip(live, members) if r.day == day] for day in TEST}
    return dict(run=run_id, version=bundle["version"], default=bundle["champion"],
                fields=ml.SCHEMAS["extended"], reference=len(history), replicates=REPLICATES,
                maximum=MAX_WORKOUTS, methods=methods, weeks=weeks)


def run(output=OUTPUT):
    payload = generate()
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        staging = Path(folder) / "strategy.json"
        staging.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False), encoding="utf8")
        digest = hashlib.sha256(staging.read_bytes()).hexdigest()
        # A reader between the two replacements rejects the mismatched pair.
        stamp = staging.with_suffix(".sha256")
        stamp.write_bytes((digest + "\n").encode("ascii"))
        os.replace(staging, output)
        os.replace(stamp, output.with_suffix(".sha256"))
        print("Strategy data", digest, flush=True)


if __name__ == "__main__":
    run()
