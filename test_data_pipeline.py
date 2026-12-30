import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from data_pipeline import RAW, build_database


class PipelineTests(unittest.TestCase):
    def test_repeat_build(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "clean.sqlite"
            first_audit = build_database(RAW, output)
            first_bytes = output.read_bytes()
            self.assertEqual(first_audit, build_database(RAW, output))
            self.assertEqual(first_bytes, output.read_bytes())

    def test_cleaning_and_failed_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / "clean.sqlite"
            (root / "subscribers.csv").write_text(
                "subscriber_id,signup_date,plan,channel,region,cancelled_on\n"
                "1,2026-07-01,monthly,Referral,London,2026-08-08\n"
                "2,2026-07-10,annual,Referral,Wales,\n"
            )
            source = root / "workouts.csv"
            good = ("subscriber_id,week_start,workouts\n"
                    "1,2026-08-07,2\n"
                    "1,2026-08-07, 02\n"
                    "1,2026-08-14,3\n")
            source.write_text(good)
            audit = build_database(root, output)
            self.assertIn(("workouts", "duplicate_rows_removed", 1), audit)
            self.assertIn(("subscribers", "blank_cancelled_on", 1), audit)
            with closing(sqlite3.connect(output)) as db:
                self.assertEqual(db.execute("SELECT workouts FROM workouts").fetchall(), [(2,)])
                self.assertEqual(db.execute("SELECT workouts FROM excluded_workouts").fetchall(), [(3,)])
            previous = output.read_bytes()
            for extra, error in [
                ("1,2026-08-07,7", "conflicting records"),
                ("1,2026-08-21,", "missing required field"),
                ("3,2026-08-21,1", "unknown subscriber"),
            ]:
                with self.subTest(extra=extra):
                    source.write_text(good + extra + "\n")
                    with self.assertRaisesRegex(ValueError, error):
                        build_database(root, output)
                    self.assertEqual(previous, output.read_bytes())
