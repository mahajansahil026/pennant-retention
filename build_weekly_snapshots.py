"""Build Friday end-of-day customer snapshots from the Phase 2 database."""

import csv
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from build_cohort import active_on, outcome_fields
from data_pipeline import COVERAGE_END, DATABASE, ROOT


FIRST_FRIDAY = date(2026, 4, 3)
WEEK = timedelta(days=7)
# This release only contains workout weeks 1 through 10 relative to signup.
WORKOUT_WEEKS = 10
OUTPUT = ROOT / "data" / "weekly_snapshots.csv"
FIELDS = (
    "snapshot_date", "subscriber_id", "tenure_days", "last_completed_week_end",
    "recent_2w_workouts", "previous_2w_workouts", "activity_change_2w",
    "activity_status", "window_end", "window_complete", "churn_next_30d", "outcome",
)


def two_week_total(weekly_counts, subscriber, signup, end_week):
    """Return logged workouts in two full membership weeks ending at week end_week (1-based)."""
    if not 2 <= end_week <= WORKOUT_WEEKS:
        return None
    starts = (signup + WEEK * (end_week - 2), signup + WEEK * (end_week - 1))
    return sum(weekly_counts.get((subscriber, start), 0) for start in starts)


def snapshot_rows(db):
    members = []
    for subscriber, signup, cancelled in db.execute(
        "SELECT subscriber_id, signup_date, cancelled_on FROM subscribers ORDER BY subscriber_id"
    ):
        members.append((subscriber, date.fromisoformat(signup),
                        date.fromisoformat(cancelled) if cancelled else None))

    weekly_counts = {}
    for subscriber, week_start, count, signup in db.execute("""
        SELECT w.subscriber_id, w.week_start, w.workouts, s.signup_date
        FROM workouts w JOIN subscribers s USING (subscriber_id)
    """):
        start = date.fromisoformat(week_start)
        offset = (start - date.fromisoformat(signup)).days
        if offset % 7 or not 0 <= offset < 7 * WORKOUT_WEEKS:
            raise ValueError(f"Review workout coverage for subscriber {subscriber}, week {start}")
        weekly_counts[subscriber, start] = count

    snapshot = FIRST_FRIDAY
    while snapshot <= COVERAGE_END:
        for subscriber, signup, cancelled in members:
            if not active_on(signup, cancelled, snapshot):
                continue
            tenure = (snapshot - signup).days
            completed = (tenure + 1) // 7
            recent = two_week_total(weekly_counts, subscriber, signup, completed)
            previous = two_week_total(weekly_counts, subscriber, signup, completed - 2)
            if completed < 4:
                status = "insufficient_history"
            elif completed > WORKOUT_WEEKS:
                status = "outside_workout_coverage"
            else:
                status = "comparable"
            target = outcome_fields(snapshot, cancelled)
            yield {
                "snapshot_date": snapshot, "subscriber_id": subscriber, "tenure_days": tenure,
                "last_completed_week_end": signup + WEEK * completed - timedelta(days=1) if completed else None,
                "recent_2w_workouts": recent, "previous_2w_workouts": previous,
                "activity_change_2w": recent - previous if status == "comparable" else None,
                "activity_status": status, "window_end": target["window_end"],
                "window_complete": int(target["window_end"] <= COVERAGE_END),
                "churn_next_30d": target["churn_next_30d"], "outcome": target["outcome"],
            }
        snapshot += WEEK


def build_weekly_snapshots(database=DATABASE, output=OUTPUT):
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        staged = Path(folder) / "snapshots.csv"
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            with staged.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(snapshot_rows(db))
        os.replace(staged, output)


if __name__ == "__main__":
    build_weekly_snapshots()
    print(f"Weekly customer snapshots saved to {OUTPUT}")
