"""Phase 13: a synthetic randomized trial with an independent training cohort."""

import csv
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import build_strategy as strategy
import optimize_models as ml
from data_pipeline import ROOT
from train_models import Snapshot


OUTPUT = ROOT / "data/phase13"
ARMS = ("Control", "Guided restart", "Progress check-in")
FEATURES = ("risk", "tenure", "recent", "previous", "idle", "decline", "new_member")
TRAIN_N, TEST_N = 12000, 6000
TRAIN_SEED, TEST_SEED = 13071, 13072


@dataclass(frozen=True)
class Trial:
    ids: np.ndarray
    x: np.ndarray
    arm: np.ndarray
    cancelled_day: np.ndarray

    @property
    def retained(self):
        return (self.cancelled_day == 0).astype(int)


def synthesize(n, seed, prefix, bundle):
    """Draw new synthetic people. No Pennant subscriber or outcome is copied."""
    if n < 6 or n % 3:
        raise ValueError("Expected equally sized arms")
    streams = np.random.SeedSequence(seed).spawn(3)
    rng, assignment, events = map(np.random.default_rng, streams)
    day = date(2026, 9, 4)
    inputs = []
    for i in range(n):
        tenure = int(rng.integers(27, 76))
        count = (tenure + 1)//7
        habit = rng.uniform(.15, 2.8)
        workouts = rng.poisson(habit, count)
        workouts[-2:] = rng.poisson(habit * rng.choice([.25, 1., 1.6], p=[.3, .5, .2]), 2)
        weeks = np.minimum(workouts, 5).tolist()
        inputs.append(strategy.scenario(Snapshot(day, i, (tenure,), None), weeks, *weeks[-2:]))
    name = bundle["champion"]
    features = ml.Candidate(**bundle["settings"][name]).inputs(inputs)
    risk = bundle["models"][name].predict_proba(features)[:, 1]
    tenure, previous, recent, change = np.asarray(features)[:, :4].T
    idle, decline, new = recent == 0, change < 0, tenure < 49
    x = np.column_stack([risk, tenure, recent, previous, idle, decline, new])
    # Complete randomization with fixed arm sizes, independent of covariates and outcomes.
    arm = assignment.permutation(np.repeat(np.arange(3), n//3))
    # Explicit simulator assumptions. These response functions are never passed to the learner.
    baseline = .06 + .55*risk + .09*idle + .04*decline
    restart = -.008 + .112*idle + .05*decline
    checkin = .006 + .068*new - .038*idle
    churn = np.clip(baseline - np.select([arm == 1, arm == 2], [restart, checkin]), .01, .98)
    cancelled = np.where(events.random(n) < churn, events.integers(1, 31, n), 0)
    ids = np.array([f"{prefix}{i+1:05d}" for i in range(n)])
    return Trial(ids, x, arm, cancelled)


def validate(trial):
    n = len(trial.ids)
    if (len(set(trial.ids)) != n or trial.x.shape != (n,len(FEATURES)) or
            trial.arm.shape != (n,) or trial.cancelled_day.shape != (n,) or
            not np.isfinite(trial.x).all() or not np.isin(trial.cancelled_day, range(31)).all() or
            not np.isin(trial.arm, range(3)).all() or
            any(np.sum(trial.arm == a)*3 != n for a in range(3))):
        raise ValueError("Invalid trial records or allocation")


def fit_uplift(train):
    validate(train)
    models = []
    for arm in range(3):
        mask = train.arm == arm
        if len(np.unique(train.retained[mask])) < 2:
            raise ValueError("Each arm requires both outcomes")
        pipeline = make_pipeline(StandardScaler(), LogisticRegression(alpha=10, max_iter=1000))
        models.append(pipeline.fit(train.x[mask], train.retained[mask]))
    return models


def predict(models, x):
    return np.column_stack([model.predict_proba(x)[:, 1] for model in models])


def publish(output=OUTPUT):
    raw = ml.prepare()
    run_id, bundle, _ = strategy.load_release(ml.training_rows(raw, ml.FREEZE),
                                             [r for r in raw if r.day in ml.TEST])
    train = synthesize(TRAIN_N, TRAIN_SEED, "T", bundle)
    models = fit_uplift(train)
    test = synthesize(TEST_N, TEST_SEED, "E", bundle)
    validate(test)
    if set(train.ids) & set(test.ids):
        raise ValueError("Experiment cohorts overlap")
    probs = predict(models, test.x)
    metadata = dict(source="synthetic", run=run_id, version=bundle["version"],
                    train_n=TRAIN_N, test_n=TEST_N, train_seed=TRAIN_SEED, test_seed=TEST_SEED,
                    features=FEATURES, arms=ARMS, packages=ml.VERSIONS)
    # Keep full precision for targeting and tie breaks. Only the assigned outcome is observed.
    records = [dict(id=str(member), risk=float(x[0]), arm=int(a), day=int(d), p=p.tolist())
               for member,x,a,d,p in zip(test.ids,test.x,test.arm,test.cancelled_day,probs)]
    payload = dict(**metadata, rows=records)
    output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output) as folder:
        stage = Path(folder)
        with (stage / "trial.csv").open("w", newline="", encoding="utf8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["cohort","synthetic_id",*FEATURES,"assignment","cancelled_day","retained_30d"])
            for cohort, trial in [("train", train), ("evaluation", test)]:
                for member,x,a,d in zip(trial.ids, trial.x, trial.arm, trial.cancelled_day):
                    writer.writerow([cohort,member,*x,ARMS[a],d or "",int(d == 0)])
        joblib.dump(dict(models=models, metadata=metadata),stage/"uplift.joblib",compress=3)
        report = stage / "experiment.json"
        report.write_text(json.dumps(payload, allow_nan=False, separators=(",",":")), encoding="utf8")
        metadata["artifacts"] = {f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in stage.iterdir()}
        (stage/"manifest.json").write_text(json.dumps(metadata,indent=2),encoding="utf8")
        for filename in ["trial.csv","uplift.joblib","manifest.json","experiment.json"]:
            os.replace(stage/filename,output/filename)
    print(f"Synthetic experiment · {TRAIN_N} training · {TEST_N} evaluation")
    for a, name in enumerate(ARMS):
        mask = test.arm == a
        print(name, int(test.retained[mask].sum()), "/", int(mask.sum()))
    print(metadata["artifacts"]["experiment.json"])


if __name__ == "__main__":
    publish()
