"""Build a dated customer cohort from the Pennant fitness-app sample."""

import argparse
import csv
import os
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from data_pipeline import COVERAGE_START, COVERAGE_END, DATABASE, ROOT, build_database

DEFAULT_SNAPSHOT = date(2026, 7, 31)
COLUMNS = [
    "subscriber_id", "snapshot_date", "signup_date", "tenure_days",
    "workouts_in_completed_weeks", "window_end", "cancelled_in_window_on",
    "churn_next_30d", "outcome",
]


def active_on(signup, cancelled, snapshot):
    return signup <= snapshot and (cancelled is None or cancelled > snapshot)


def outcome_fields(snapshot, cancelled):
    window_end = snapshot + timedelta(days=30)
    if cancelled and snapshot < cancelled <= window_end:
        label, outcome, evidence = 1, "churned", cancelled
    elif window_end <= COVERAGE_END:
        label, outcome, evidence = 0, "stayed_30d", None
    else:
        label, outcome, evidence = None, "pending", None
    return {"window_end": window_end, "cancelled_in_window_on": evidence,
            "churn_next_30d": label, "outcome": outcome}


def build_cohort(snapshot):
    if not COVERAGE_START <= snapshot <= COVERAGE_END:
        raise ValueError("Choose a snapshot during the April–October 2026 source coverage.")
    build_database()
    with closing(sqlite3.connect(DATABASE)) as db:
        workout_rows = db.execute("SELECT subscriber_id, week_start, workouts FROM workouts").fetchall()
        subscribers = db.execute("SELECT subscriber_id, signup_date, cancelled_on FROM subscribers").fetchall()
    workouts = Counter()
    for subscriber, week, count in workout_rows:
        week_end = date.fromisoformat(week) + timedelta(days=6)
        if week_end <= snapshot:
            workouts[subscriber] += count

    cohort = []
    for subscriber, signup_value, cancelled_value in subscribers:
        signup = date.fromisoformat(signup_value)
        cancelled = date.fromisoformat(cancelled_value) if cancelled_value else None
        if not active_on(signup, cancelled, snapshot):
            continue

        cohort.append({
            "subscriber_id": str(subscriber),
            "snapshot_date": snapshot,
            "signup_date": signup,
            "tenure_days": (snapshot - signup).days,
            "workouts_in_completed_weeks": workouts[subscriber],
            **outcome_fields(snapshot, cancelled),
        })
    return sorted(cohort, key=lambda row: int(row["subscriber_id"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=date.fromisoformat, default=DEFAULT_SNAPSHOT)
    args = parser.parse_args()
    rows = build_cohort(args.snapshot)
    path = ROOT / "data" / f"cohort_{args.snapshot}.csv"
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        staged = Path(folder) / path.name
        with staged.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(staged, path)
    print(f"{path.name} | {len(rows)} eligible | {dict(Counter(r['outcome'] for r in rows))}")


if __name__ == "__main__":
    main()
