"""Select on July Fridays, freeze before September, then replay the four held-out Fridays."""

import csv
import os
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import joblib
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from build_baseline import RANKINGS, SNAPSHOTS, validate_window
from data_pipeline import ROOT
from explanations import save_explanations


FREEZE = date(2026, 9, 1)
VALIDATION = tuple(date(2026, 7, day) for day in (3, 10, 17, 24, 31))
TEST = tuple(date(2026, 9, day) for day in (4, 11, 18, 25))
BUDGETS = (25, 50, 100)
FEATURES = ("tenure_days", "previous_2w_workouts", "recent_2w_workouts", "activity_change_2w")
OUTPUT = ROOT / "data" / "phase5"


@dataclass(frozen=True)
class Snapshot:
    day: date
    subscriber: int
    features: tuple
    label: int

    @property
    def window_end(self):
        return self.day + timedelta(days=30)


def load_rows(path=SNAPSHOTS):
    rows = []
    seen = set()
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for raw in csv.DictReader(stream):
            day = date.fromisoformat(raw["snapshot_date"])
            if raw["activity_status"] != "comparable" or day > TEST[-1]:
                continue
            subscriber = int(raw["subscriber_id"])
            key = day, subscriber
            if key in seen:
                raise ValueError(f"Duplicate subscriber snapshot {key}")
            seen.add(key)
            values = tuple(int(raw[name]) for name in FEATURES)
            tenure, previous, recent, change = values
            week_end = day - timedelta(days=(tenure + 1) % 7)
            if (not 27 <= tenure < 76 or min(previous, recent) < 0 or change != recent - previous
                    or raw["last_completed_week_end"] != week_end.isoformat()):
                raise ValueError(f"Invalid workout history for {key}")
            validate_window(raw)
            rows.append(Snapshot(day, subscriber, values, int(raw["churn_next_30d"])))
    return sorted(rows, key=lambda r: (r.day, r.subscriber))


def training_rows(rows, cutoff):
    return [row for row in rows if row.window_end < cutoff]


def fit_model(family, setting, train):
    if family == "logistic":
        model = make_pipeline(StandardScaler(), LogisticRegression(alpha=setting, max_iter=1000))
    elif family == "boosted":
        model = GradientBoostingClassifier(
            max_depth=setting, n_estimators=60, learning_rate=0.05, min_samples_leaf=10, random_state=42
        )
    else:
        raise ValueError(f"Unknown model {family}")
    return model.fit([r.features for r in train], [r.label for r in train])


def ranks(rows, scores):
    order = sorted(range(len(rows)), key=lambda i: (-scores[i], rows[i].subscriber))
    return {rows[index].subscriber: rank for rank, index in enumerate(order, 1)}


def tune(history):
    # Prefer stronger regularization or shallower trees if the top-25 counts tie.
    chosen, audit = {}, []
    for family, settings in (("logistic", (100, 10, 1)), ("boosted", (1, 2, 3))):
        totals = {}
        for setting in settings:
            total = 0
            for day in VALIDATION:
                train = training_rows(history, day)
                valid = [r for r in history if r.day == day]
                model = fit_model(family, setting, train)
                scores = model.predict_proba([r.features for r in valid])[:, 1]
                order = ranks(valid, scores)
                hits = sum(r.label for r in valid if order[r.subscriber] <= 25)
                total += hits
                audit.append(dict(model=family, setting=setting, validation_date=day,
                                  train_rows=len(train), last_training_outcome=max(r.window_end for r in train),
                                  selected=min(25, len(valid)), churners_found=hits))
            totals[setting] = total
        chosen[family] = max(totals, key=totals.get)
    for entry in audit:
        entry["chosen"] = int(entry["setting"] == chosen[entry["model"]])
    return chosen, audit


def replay(rows, models, rankings=RANKINGS):
    with rankings.open(newline="", encoding="utf-8-sig") as stream:
        baseline = {(date.fromisoformat(r["snapshot_date"]), int(r["subscriber_id"])): int(r["rank"])
                    for r in csv.DictReader(stream)}
    predictions = []
    for day in TEST:
        week = [r for r in rows if r.day == day]
        order = ranks(week, [-r.features[3] for r in week])
        expected = {subscriber: rank for (d, subscriber), rank in baseline.items() if d == day}
        if not week or order != expected:
            raise ValueError(f"Subscribers or ranks differ from the Phase 4 baseline on {day}")
        results = [dict(snapshot_date=day, subscriber_id=r.subscriber, baseline_rank=order[r.subscriber])
                   for r in week]
        for family, model in models.items():
            scores = model.predict_proba([r.features for r in week])[:, 1]
            order = ranks(week, scores)
            for result, score in zip(results, scores):
                result[family + "_score"] = float(score)
                result[family + "_rank"] = order[result["subscriber_id"]]
        for result, row in zip(results, week):
            result["churn_next_30d"] = row.label
        predictions.extend(results)
    return predictions


def scorecard(predictions):
    report = []
    for period in (*TEST, "September"):
        rows = [r for r in predictions if period == "September" or r["snapshot_date"] == period]
        for budget in BUDGETS:
            for method in ("baseline", "logistic", "boosted"):
                selected = [r for r in rows if r[method + "_rank"] <= budget]
                hits = [r for r in selected if r["churn_next_30d"]]
                report.append(dict(period=period, budget=budget, method=method, rankable=len(rows),
                                   selected=len(selected), churners_found=len(hits),
                                   distinct_churners=len({r["subscriber_id"] for r in hits}),
                                   precision=len(hits) / len(selected)))
    return report


def run():
    rows = load_rows()
    history = training_rows(rows, FREEZE)
    settings, audit = tune(history)
    models = {name: fit_model(name, setting, history) for name, setting in settings.items()}
    predictions = replay(rows, models)
    report = scorecard(predictions)
    OUTPUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as folder:
        stage = Path(folder)
        save_explanations(stage / "explanations.json", models, history,
                          [row for row in rows if row.day in TEST])
        for name, table in [("validation", audit), ("rankings", predictions), ("scorecard", report)]:
            with (stage / f"{name}.csv").open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(table[0]))
                writer.writeheader()
                writer.writerows(table)
        joblib.dump(dict(models=models, settings=settings, features=FEATURES, freeze=FREEZE,
                         training_rows=len(history), last_outcome=max(r.window_end for r in history)),
                    stage / "models.joblib")
        for file in stage.iterdir():
            os.replace(file, OUTPUT / file.name)
    print(f"{len(history)} training rows, chosen settings {settings}")
    for row in report:
        if row["period"] == "September":
            print(row["budget"], row["method"], row["churners_found"], "/", row["selected"])


if __name__ == "__main__":
    run()
