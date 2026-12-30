import csv
import sqlite3
import tempfile
import unittest
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from build_baseline import SNAPSHOTS, build_baseline, validate_window
from data_pipeline import RAW


class BaselineTests(unittest.TestCase):
    def test_reject_false_completion_and_premature_negative(self):
        row = dict(subscriber_id="1", snapshot_date="2026-10-30", window_end="2026-11-29",
                   window_complete="1", churn_next_30d="0")
        with self.assertRaisesRegex(ValueError, "Invalid outcome window"):
            validate_window(row)
        row["window_complete"] = "0"
        with self.assertRaisesRegex(ValueError, "Invalid outcome window"):
            validate_window(row)
        row["churn_next_30d"] = "1"
        validate_window(row)

    def test_every_rank_and_budget_against_raw_records(self):
        with (RAW / "subscribers.csv").open(newline="") as stream:
            members = [(int(r["subscriber_id"]), date.fromisoformat(r["signup_date"]),
                        date.fromisoformat(r["cancelled_on"]) if r["cancelled_on"] else None)
                       for r in csv.DictReader(stream)]
        workouts = defaultdict(list)
        with (RAW / "workouts.csv").open(newline="") as stream:
            for row in csv.DictReader(stream):
                week_end = date.fromisoformat(row["week_start"]) + timedelta(days=6)
                workouts[int(row["subscriber_id"])].append((week_end, int(row["workouts"])))

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "baseline.sqlite"
            build_baseline(SNAPSHOTS, path)
            with closing(sqlite3.connect(path)) as db:
                dates = db.execute("SELECT DISTINCT snapshot_date FROM weekly_scorecard ORDER BY 1").fetchall()
                self.assertEqual(len(dates), 31)
                for day_text, in dates:
                    day = date.fromisoformat(day_text)
                    end = day + timedelta(days=30)
                    complete = end <= date(2026, 10, 31)
                    self.assertEqual(day.weekday(), 4)
                    eligible, churners, expected = set(), set(), []
                    for subscriber, signup, cancelled in members:
                        if signup > day or (cancelled and cancelled <= day):
                            continue
                        eligible.add(subscriber)
                        if cancelled and cancelled <= end:
                            churners.add(subscriber)
                        # Four full membership weeks are needed. Week eleven exceeds coverage.
                        age = (day - signup).days
                        if not 27 <= age < 76:
                            continue
                        recent = previous = 0
                        for week_end, count in workouts[subscriber]:
                            lag = (day - week_end).days
                            if 0 <= lag < 14:
                                recent += count
                            elif 14 <= lag < 28:
                                previous += count
                        expected.append((recent - previous, subscriber))
                    expected.sort()
                    rankings = db.execute("""SELECT rank, activity_change_2w, subscriber_id
                        FROM weekly_rankings WHERE snapshot_date=? ORDER BY rank""", (day_text,)).fetchall()
                    self.assertEqual(rankings, [(i, change, sub) for i, (change, sub)
                                                in enumerate(expected, 1)], day_text)
                    actual = db.execute("""SELECT budget, eligible, rankable, declined, selected,
                        eligible_churners, churners_found, precision, window_complete FROM weekly_scorecard
                        WHERE snapshot_date=? ORDER BY budget""", (day_text,)).fetchall()
                    reference = []
                    for budget in (25, 50, 100):
                        picks = {sub for _, sub in expected[:budget]}
                        found = len(picks & churners) if complete else None
                        precision = found / len(picks) if complete and picks else None
                        reference.append((budget, len(eligible), len(expected), sum(x < 0 for x, _ in expected),
                                          len(picks), len(churners) if complete else None, found, precision,
                                          int(complete)))
                    self.assertEqual(actual, reference, day_text)
