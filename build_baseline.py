"""Build the weekly workout-decline benchmark and export rankings and scorecards."""

import csv
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from build_weekly_snapshots import FIRST_FRIDAY, WORKOUT_WEEKS, OUTPUT as SNAPSHOTS
from data_pipeline import COVERAGE_END


DATABASE = SNAPSHOTS.with_name("workout_baseline.sqlite")
SCORECARD = SNAPSHOTS.with_name("weekly_baseline_scorecard.csv")
RANKINGS = SNAPSHOTS.with_name("weekly_workout_rankings.csv")
INPUTS = ("snapshot_date", "subscriber_id", "activity_status", "previous_2w_workouts",
          "recent_2w_workouts", "activity_change_2w", "window_complete", "churn_next_30d")


def validate_window(row):
    day = date.fromisoformat(row["snapshot_date"])
    end = day + timedelta(days=30)
    complete = end <= COVERAGE_END
    allowed = ("0", "1") if complete else ("", "1")
    if (row["window_complete"] != str(int(complete)) or row["churn_next_30d"] not in allowed
            or row.get("window_end") != end.isoformat()):
        raise ValueError(f"Invalid outcome window for {row['subscriber_id']} on {day}")
    outcome = {"": "pending", "0": "stayed_30d", "1": "churned"}[row["churn_next_30d"]]
    if "outcome" in row and row["outcome"] != outcome:
        raise ValueError(f"Conflicting outcome for {row['subscriber_id']} on {day}")


def validate_snapshot(row):
    validate_window(row)
    day = date.fromisoformat(row["snapshot_date"])
    if "outcome" not in row:
        raise ValueError(f"Missing outcome for {row['subscriber_id']} on {day}")
    tenure = int(row["tenure_days"])
    completed = (tenure + 1) // 7
    status = ("insufficient_history" if completed < 4 else
              "outside_workout_coverage" if completed > WORKOUT_WEEKS else "comparable")
    if (day.weekday() != 4 or not FIRST_FRIDAY <= day <= COVERAGE_END or tenure < 0
            or row["activity_status"] != status):
        raise ValueError(f"Invalid snapshot or activity status for {row['subscriber_id']} on {day}")
    # Membership weeks close every seven days from signup, including the signup day.
    closed = str(day - timedelta(days=(tenure + 1) % 7)) if completed else ""
    if row.get("last_completed_week_end") != closed:
        raise ValueError(f"Invalid workout cutoff for {row['subscriber_id']} on {day}")
    for key, end in [("previous_2w_workouts", completed-2), ("recent_2w_workouts", completed)]:
        value = row[key]
        if 2 <= end <= WORKOUT_WEEKS:
            if not value or not value.isascii() or not value.isdecimal():
                raise ValueError(f"Invalid {key} for {row['subscriber_id']} on {day}")
        elif value != "":
            raise ValueError(f"Unexpected {key} outside workout coverage on {day}")
    delta = (str(int(row["recent_2w_workouts"]) - int(row["previous_2w_workouts"]))
             if status == "comparable" else "")
    if row.get("activity_change_2w") != delta:
        raise ValueError(f"Inconsistent activity change for {row['subscriber_id']} on {day}")


def build_baseline(source=SNAPSHOTS, destination=DATABASE):
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        staged = Path(folder) / "baseline.sqlite"
        with closing(sqlite3.connect(staged)) as db:
            db.execute("""
                CREATE TABLE snapshots (
                    snapshot_date TEXT NOT NULL, subscriber_id INTEGER NOT NULL,
                    activity_status TEXT NOT NULL, previous_2w_workouts INTEGER,
                    recent_2w_workouts INTEGER, activity_change_2w INTEGER,
                    window_complete INTEGER NOT NULL CHECK (window_complete IN (0, 1)),
                    churn_next_30d INTEGER CHECK (churn_next_30d IN (0, 1)),
                    PRIMARY KEY (snapshot_date, subscriber_id),
                    CHECK (window_complete = 0 OR churn_next_30d IS NOT NULL),
                    CHECK ((activity_status = 'comparable') = (activity_change_2w IS NOT NULL)),
                    CHECK (activity_change_2w IS NULL OR
                        (previous_2w_workouts IS NOT NULL AND recent_2w_workouts IS NOT NULL
                         AND activity_change_2w = recent_2w_workouts - previous_2w_workouts))
                )
            """)
            with source.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    validate_snapshot(row)
                    db.execute("INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               [row[key] or None for key in INPUTS])
            if not db.execute("SELECT 1 FROM snapshots LIMIT 1").fetchone():
                raise ValueError("No weekly snapshots to rank")
            db.executescript("""
                CREATE VIEW weekly_rankings AS
                SELECT snapshot_date, subscriber_id, previous_2w_workouts, recent_2w_workouts,
                       activity_change_2w,
                       row_number() OVER (PARTITION BY snapshot_date
                                          ORDER BY activity_change_2w, subscriber_id) AS rank
                FROM snapshots WHERE activity_status = 'comparable';

                CREATE VIEW weekly_scorecard AS
                WITH budgets(budget) AS (VALUES (25), (50), (100)),
                counts AS (
                    SELECT s.snapshot_date, s.window_complete, b.budget, count(*) AS eligible,
                           count(r.rank) AS rankable,
                           count(CASE WHEN r.activity_change_2w < 0 THEN 1 END) AS declined,
                           count(CASE WHEN r.rank <= b.budget THEN 1 END) AS selected,
                           CASE WHEN s.window_complete THEN sum(s.churn_next_30d) END AS eligible_churners,
                           CASE WHEN s.window_complete THEN
                               sum(CASE WHEN r.rank <= b.budget THEN s.churn_next_30d ELSE 0 END)
                           END AS churners_found
                    FROM snapshots s CROSS JOIN budgets b
                    LEFT JOIN weekly_rankings r USING (snapshot_date, subscriber_id)
                    GROUP BY s.snapshot_date, s.window_complete, b.budget
                )
                SELECT *, 1.0 * churners_found / nullif(selected, 0) AS precision
                FROM counts;
            """)
        os.replace(staged, destination)


def export_query(database, query, output):
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        staged = Path(folder) / output.name
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute(query)
            with staged.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow([col[0] for col in rows.description])
                writer.writerows(rows)
        os.replace(staged, output)


if __name__ == "__main__":
    build_baseline()
    export_query(DATABASE, "SELECT * FROM weekly_scorecard ORDER BY snapshot_date, budget", SCORECARD)
    export_query(DATABASE, "SELECT * FROM weekly_rankings ORDER BY snapshot_date, rank", RANKINGS)
    print(f"Saved {DATABASE.name}, {SCORECARD.name}, and {RANKINGS.name}")
