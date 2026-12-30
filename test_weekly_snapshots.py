import csv
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

from build_weekly_snapshots import build_weekly_snapshots, snapshot_rows
from data_pipeline import DATABASE, ROOT


class WeeklySnapshotTests(unittest.TestCase):
    def test_exports_and_phase_one_reconciliation(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "snapshots.csv"
            build_weekly_snapshots(DATABASE, output)
            first = output.read_bytes()
            build_weekly_snapshots(DATABASE, output)
            self.assertEqual(first, output.read_bytes())
            with output.open(newline="") as stream:
                rows = list(csv.DictReader(stream))
        keys = [(r["snapshot_date"], int(r["subscriber_id"])) for r in rows]
        self.assertEqual(keys, sorted(set(keys)))

        with (ROOT / "data/cohort_2026-07-31.csv").open(newline="") as stream:
            original = list(csv.DictReader(stream))
        common = ("subscriber_id", "tenure_days", "window_end", "churn_next_30d", "outcome")
        july = [r for r in rows if r["snapshot_date"] == "2026-07-31"]
        self.assertEqual([tuple(r[k] for k in common) for r in july],
                         [tuple(r[k] for k in common) for r in original])

    def test_hand_calculation_and_future_data(self):
        # Work on a private copy so the actual clean tables cannot be modified.
        with closing(sqlite3.connect(":memory:")) as db:
            with closing(sqlite3.connect(DATABASE.resolve().as_uri() + "?mode=ro", uri=True)) as clean:
                clean.backup(db)
            cutoff = date(2026, 7, 31)
            def member_rows():
                return {r["snapshot_date"]: r for r in snapshot_rows(db) if r["subscriber_id"] == 10024}

            before = member_rows()
            july = before[cutoff]
            self.assertEqual((july["tenure_days"], july["last_completed_week_end"],
                              july["previous_2w_workouts"], july["recent_2w_workouts"],
                              july["activity_change_2w"]), (46, date(2026, 7, 26), 7, 5, -2))
            db.execute("UPDATE workouts SET workouts=101 WHERE subscriber_id=10024 AND week_start='2026-07-27'")
            db.execute("UPDATE subscribers SET cancelled_on='2026-08-30' WHERE subscriber_id=10024")
            after = member_rows()
            inputs = ("tenure_days", "last_completed_week_end", "previous_2w_workouts",
                      "recent_2w_workouts", "activity_change_2w", "activity_status")
            for day in before:
                if day <= cutoff:
                    self.assertEqual([before[day][k] for k in inputs], [after[day][k] for k in inputs])
            self.assertEqual(after[cutoff]["churn_next_30d"], 1)  # Cancellation exactly on day 30.
            self.assertEqual(after[date(2026, 8, 7)]["recent_2w_workouts"], 103)

    def test_date_and_coverage_boundaries(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                CREATE TABLE subscribers(subscriber_id, signup_date, cancelled_on);
                CREATE TABLE workouts(subscriber_id, week_start, workouts);
                INSERT INTO subscribers VALUES
                    (1, '2026-07-04', NULL), (2, '2026-07-31', '2026-08-07'),
                    (3, '2026-10-02', '2026-10-31');
                INSERT INTO workouts VALUES (1, '2026-07-04', 4), (1, '2026-07-25', 1);
            """)
            rows = {(r["subscriber_id"], str(r["snapshot_date"])): r for r in snapshot_rows(db)}
        row = rows[1, "2026-07-31"]  # Fourth week closes on this Friday.
        self.assertEqual((row["previous_2w_workouts"], row["recent_2w_workouts"], row["activity_change_2w"]),
                         (4, 1, -3))
        self.assertIsNone(rows[2, "2026-07-31"]["recent_2w_workouts"])
        self.assertNotIn((2, "2026-07-24"), rows)
        self.assertNotIn((2, "2026-08-07"), rows)
        self.assertEqual(rows[1, "2026-09-11"]["recent_2w_workouts"], 0)  # Exactly ten complete weeks.
        self.assertIsNone(rows[1, "2026-09-18"]["activity_change_2w"])
        self.assertEqual(rows[1, "2026-10-02"]["outcome"], "pending")
        self.assertEqual(rows[3, "2026-10-02"]["churn_next_30d"], 1)
        self.assertEqual(rows[3, "2026-10-02"]["window_complete"], 0)
