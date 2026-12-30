"""Phase 11. Fit challengers with mature labels and evaluate a frozen experiment."""

import csv
import hashlib
import json
import os
import platform
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import scipy
import sklearn
from scipy.optimize import minimize
from scipy.special import expit, logit
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.metrics import average_precision_score, roc_auc_score

from build_weekly_snapshots import snapshot_rows
from data_pipeline import DATABASE, ROOT
from train_models import (
    FEATURES, FREEZE, OUTPUT as PHASE5, TEST, VALIDATION, Snapshot, fit_model,
    load_rows, ranks, training_rows,
)

OUTPUT = ROOT / "data" / "phase11"
SEED = 42
EXTRA = (
    "last_week", "last_week_delta", "active_share", "idle_weeks", "peak",
    "weekly_std", "weekly_slope", "recent_vs_prior_mean", "four_week_total",
)
SCHEMAS = {"core": FEATURES, "extended": FEATURES + EXTRA}
GRID = {"logistic": (100, 10, 1), "boosted": (1, 2, 3),
        "forest": (12, 6, 3), "extra_trees": (12, 6, 3)}
PARAMS = {"logistic": "alpha", "boosted": "max_depth",
          "forest": "min_samples_leaf", "extra_trees": "min_samples_leaf"}
VERSIONS = dict(python=platform.python_version(), sklearn=sklearn.__version__,
                numpy=np.__version__, scipy=scipy.__version__, joblib=joblib.__version__)


def engineer(row, signup, workouts):
    """Only access complete membership weeks. Never look up a later log, even for normalization."""
    tenure, previous, recent, change = row.features
    completed = (tenure + 1) // 7
    if (row.day - signup).days != tenure or not 4 <= completed <= 10:
        raise ValueError("Invalid as-of workout coverage")
    counts = [workouts.get((row.subscriber, signup + timedelta(weeks=i)), 0)
              for i in range(completed)]
    if (previous != sum(counts[-4:-2]) or recent != sum(counts[-2:]) or
            recent - previous != change or min(counts) < 0):
        raise ValueError("Inconsistent workout history")
    idle = next((i for i, count in enumerate(reversed(counts)) if count), completed)
    t = np.arange(completed) - (completed - 1) / 2
    return Snapshot(row.day, row.subscriber, row.features + (
        counts[-1], counts[-1] - counts[-2], sum(c > 0 for c in counts) / completed,
        idle, max(counts), float(np.std(counts)), float((t @ counts) / (t @ t)),
        recent / 2 - sum(counts[:-2]) / (completed - 2), previous + recent,
    ), row.label)


def prepare(database=DATABASE):
    # Reconcile eligibility and labels separately from feature construction.
    original = load_rows()
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        signups = {i: date.fromisoformat(d) for i, d in db.execute(
            "SELECT subscriber_id, signup_date FROM subscribers")}
        workouts = {(i, date.fromisoformat(d)): n for i, d, n in db.execute(
            "SELECT subscriber_id, week_start, workouts FROM workouts")}
        expected = [Snapshot(r["snapshot_date"], r["subscriber_id"],
                             tuple(r[k] for k in FEATURES), int(r["churn_next_30d"]))
                    for r in snapshot_rows(db)
                    if r["activity_status"] == "comparable" and r["snapshot_date"] <= TEST[-1]]
    if original != expected:
        raise ValueError("Weekly snapshots differ from the clean database. Rebuild upstream phases.")
    return [engineer(r, signups[r.subscriber], workouts) for r in original]


@dataclass(frozen=True)
class Candidate:
    family: str
    schema: str
    value: int

    @property
    def name(self):
        return f"{self.family}-{self.schema}-{self.value}"

    def inputs(self, rows):
        return [r.features[:len(SCHEMAS[self.schema])] for r in rows]

    def fit(self, rows):
        if self.family in ("logistic", "boosted"):
            samples = [Snapshot(r.day, r.subscriber, x, r.label)
                       for r, x in zip(rows, self.inputs(rows))]
            return fit_model(self.family, self.value, samples)
        estimator = {"forest": RandomForestClassifier, "extra_trees": ExtraTreesClassifier}[self.family]
        return estimator(n_estimators=100, min_samples_leaf=self.value, max_features="sqrt",
                         random_state=SEED, n_jobs=1).fit(self.inputs(rows), [r.label for r in rows])


CANDIDATES = tuple(Candidate(f, s, v) for f, values in GRID.items()
                   for s in SCHEMAS for v in values)


def quality(y, p):
    y, p = np.asarray(y), np.asarray(p)
    if not (len(y) == len(p) and np.isfinite(p).all() and (p >= 0).all() and (p <= 1).all()):
        raise ValueError("Invalid probabilities")
    bins = np.searchsorted([.10, .15, .20, .25], p, side="right")
    ece = np.abs(np.bincount(bins, weights=p-y)).sum() / len(y)
    return dict(brier=float(np.mean((p-y)**2)), ece=float(ece),
                mean_risk=float(p.mean()),
                auc=float(roc_auc_score(y, p)) if len(set(y)) == 2 else None,
                ap=float(average_precision_score(y, p)) if y.sum() else None)


def walk_forward(history, candidate):
    folds, predictions = [], []
    for day in VALIDATION:
        train = training_rows(history, day)
        valid = [r for r in history if r.day == day]
        if not valid or {r.label for r in train} != {0, 1}:
            raise ValueError(f"Missing observations or only one training class for {day}")
        last = max(r.window_end for r in train)
        if last >= day or max(r.window_end for r in valid) >= FREEZE:
            raise ValueError("Outcome crosses a cutoff")
        estimator = candidate.fit(train)
        p = estimator.predict_proba(candidate.inputs(valid))[:, 1]
        order = ranks(valid, p)
        seen = {r.subscriber for r in train}
        hits = sum(r.label for r in valid if order[r.subscriber] <= 25)
        folds.append(dict(candidate=candidate.name, day=str(day), training=len(train),
                          last_training_label=str(last), validation=len(valid),
                          returning=sum(r.subscriber in seen for r in valid),
                          contacts=min(25, len(valid)), hits=hits,
                          positives=sum(r.label for r in valid),
                          **quality([r.label for r in valid], p)))
        predictions.extend(dict(candidate=candidate.name, day=str(day), subscriber_id=r.subscriber,
                                probability=float(score), label=r.label) for r, score in zip(valid, p))
    return folds, predictions


def fit_calibration(oof):
    """Regularized logistic recalibration on time-forward predictions only."""
    if {r["label"] for r in oof} != {0, 1}:
        raise ValueError("Calibration needs both outcome classes")
    if any(date.fromisoformat(r["day"]) + timedelta(days=30) >= FREEZE for r in oof):
        raise ValueError("Immature calibration labels")
    x = logit(np.clip([r["probability"] for r in oof], 1e-9, 1-1e-9))
    y = np.array([r["label"] for r in oof])
    # Anchor at the identity map because July is small. A positive slope preserves ordering.
    def objective(ab):
        z = ab[0] * x + ab[1]
        residual = expit(z) - y
        delta = ab - [1., 0.]
        loss = np.logaddexp(0, z).sum() - y @ z + 2 * (delta @ delta)
        return loss, np.array([residual @ x, residual.sum()]) + 4 * delta

    fit = minimize(objective, [1., 0.], method="L-BFGS-B", jac=True,
                   bounds=[(.05, 5.), (-5., 5.)])
    if not fit.success:
        raise ValueError(f"Calibration failed: {fit.message}")
    return dict(slope=float(fit.x[0]), intercept=float(fit.x[1]), rows=len(oof))


def calibrate(p, params):
    return expit(params["slope"] * logit(np.clip(p, 1e-9, 1-1e-9)) + params["intercept"])


def train(history, candidates=CANDIDATES):
    if not history or any(r.window_end >= FREEZE for r in history):
        raise ValueError("Training data must be fully observed before the freeze")
    if len({(r.day, r.subscriber) for r in history}) != len(history):
        raise ValueError("Duplicate snapshot")
    folds, board, predictions = [], [], {}
    for c in candidates:
        audit, oof = walk_forward(history, c)
        folds.extend(audit)
        predictions[c.name] = oof
        board.append(dict(candidate=c.name, family=c.family, features=c.schema,
                          parameter=PARAMS[c.family], value=c.value,
                          hits=sum(r["hits"] for r in audit), contacts=sum(r["contacts"] for r in audit),
                          brier=float(np.mean([(r["label"]-r["probability"])**2 for r in oof]))))
    # Stable grid order is the last tie-break. No September scores enter selection.
    board.sort(key=lambda r: (-r["hits"], r["brier"]))
    winners = {}
    for item in board:
        family = item["family"]
        item["winner"] = family not in winners
        if item["winner"]:
            winners[family] = Candidate(family, item["features"], item["value"])
    champion = board[0]["family"]
    calibration = fit_calibration(predictions[board[0]["candidate"]])
    bundle = dict(models={f: c.fit(history) for f, c in winners.items()},
                  settings={f: vars(c) for f, c in winners.items()},
                  features={f: SCHEMAS[c.schema] for f, c in winners.items()},
                  calibration=calibration, champion=champion, freeze=str(FREEZE),
                  training_rows=len(history), last_outcome=str(max(r.window_end for r in history)),
                  versions=VERSIONS)
    return bundle, board, folds, predictions


def predict(bundle, rows):
    """Apply frozen models. Labels, dates and subscriber IDs are excluded from estimator inputs."""
    scores = {}
    for method, estimator in bundle["models"].items():
        c = Candidate(**bundle["settings"][method])
        scores[method] = estimator.predict_proba(c.inputs(rows))[:, 1]
    scores["calibrated"] = calibrate(scores[bundle["champion"]], bundle["calibration"])
    return scores


def references(test, path=PHASE5 / "rankings.csv"):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        raw = list(csv.DictReader(stream))
    lookup = {(date.fromisoformat(r["snapshot_date"]), int(r["subscriber_id"])): r for r in raw}
    if len(raw) != len(lookup) or set(lookup) != {(r.day, r.subscriber) for r in test}:
        raise ValueError("Phase 5 population differs")
    if any(int(lookup[r.day, r.subscriber]["churn_next_30d"]) != r.label for r in test):
        raise ValueError("Phase 5 labels differ")
    return {"phase5_"+m: np.array([float(lookup[r.day, r.subscriber][m+"_score"]) for r in test])
            for m in ("logistic", "boosted")}


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str, allow_nan=False).encode()).hexdigest()


def export_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run(output=OUTPUT):
    from model_report import evaluate, render_report

    rows = prepare()
    history = training_rows(rows, FREEZE)
    bundle, board, folds, oof = train(history)
    source = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
              for name in ("optimize_models.py", "train_models.py", "build_weekly_snapshots.py")}
    version = digest([source, VERSIONS, [vars(r) for r in history], board, bundle["calibration"]])[:16]
    bundle["version"] = version
    test = [r for r in rows if r.day in TEST]
    scores = predict(bundle, test)
    scores.update(references(test))
    validation = oof[board[0]["candidate"]]
    tables = evaluate(history, test, scores, bundle["champion"], validation)
    tables.update(search=board, folds=folds, out_of_time=[p for group in oof.values() for p in group])
    test_hash = digest([vars(r) for r in test])
    run_id = digest([version, test_hash, tables, (ROOT / "model_report.py").read_text(encoding="utf8"),
                     (ROOT / "dashboard/lab.html").read_text(encoding="utf8")])[:16]
    manifest = dict(run_id=run_id, version=version, source=source, packages=VERSIONS,
                    created=datetime.now(timezone.utc).isoformat(), seed=SEED, freeze=str(FREEZE),
                    champion=bundle["champion"], chosen=board[0]["candidate"],
                    settings=bundle["settings"], features=bundle["features"], calibration=bundle["calibration"],
                    train_rows=len(history), train_members=len({r.subscriber for r in history}),
                    last_label=bundle["last_outcome"], test_rows=len(test),
                    test_members=len({r.subscriber for r in test}), validation_rows=len(validation),
                    test_hash=test_hash, train_hash=digest([vars(r) for r in history]))
    output.mkdir(exist_ok=True, parents=True)
    target = output / run_id
    with tempfile.TemporaryDirectory(dir=output) as folder:
        stage = Path(folder) / "run"
        stage.mkdir()
        for name, table in tables.items():
            export_csv(stage / (name + ".csv"), table)
        joblib.dump(bundle, stage / "models.joblib", compress=3)
        render_report(stage, manifest, tables)
        manifest["files"] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in stage.iterdir()}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding="utf8")
        if target.exists():
            saved = json.loads((target / "manifest.json").read_text(encoding="utf8"))
            if saved["run_id"] != run_id or saved["version"] != version or sorted(
                    saved["files"]) != sorted(manifest["files"]):
                raise ValueError("Stored run manifest is inconsistent")
            for filename, checksum in saved["files"].items():
                if hashlib.sha256((target / filename).read_bytes()).hexdigest() != checksum:
                    raise ValueError(f"Modified run artifact: {filename}")
                if filename.endswith(".csv") and checksum != manifest["files"][filename]:
                    raise ValueError(f"Non-reproducible results: {filename}")
        else:
            stage.rename(target)
        for name, content in [("report.html", (target / "report.html").read_bytes()),
                              ("latest.txt", (run_id+"\n").encode())]:
            temp = Path(folder) / name
            temp.write_bytes(content)
            os.replace(temp, output / name)
    print(f"Experiment {run_id} | model {version} | July choice {board[0]['candidate']}")
    print(target / "report.html")
    return target


if __name__ == "__main__":
    run()
