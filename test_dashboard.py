import csv
import unittest
from datetime import date, timedelta

from dashboard import RANKINGS, load_profiles, load_replay
from data_pipeline import RAW


class ReplayTests(unittest.TestCase):
    def test_profile_timeline_against_raw_records(self):
        weeks, _ = load_replay()
        load_profiles(weeks)
        with (RAW / "workouts.csv").open(newline="") as stream:
            logs = {(int(r["subscriber_id"]), r["week_start"]): int(r["workouts"])
                    for r in csv.DictReader(stream)}
        with (RAW / "subscribers.csv").open(newline="") as stream:
            members = {int(r["subscriber_id"]): r for r in csv.DictReader(stream)}
        for day, week in weeks.items():
            self.assertEqual(set(week["profiles"]), {r["id"] for r in week["rows"]})
            for member, profile in week["profiles"].items():
                raw = members[member]
                self.assertEqual(set(profile), {"signup", "plan", "region", "channel", "activity", "factors"})
                for field in ("plan", "region", "channel"):
                    self.assertEqual(profile[field], raw[field])
                start = date.fromisoformat(raw["signup_date"])
                expected = []
                while start + timedelta(days=6) <= date.fromisoformat(day):
                    expected.append(dict(start=str(start), count=logs.get((member, str(start)), 0)))
                    start += timedelta(days=7)
                self.assertEqual(expected, profile["activity"])

    def test_hidden_results_and_phase_five_parity(self):
        weeks, outcomes = load_replay()
        self.assertEqual(len(weeks), 4)
        for day, week in weeks.items():
            self.assertEqual({r["id"] for r in week["rows"]}, set(outcomes[day]))
            for row in week["rows"]:
                self.assertEqual(set(row), {"id", "tenure", "previous", "recent", "change", "scores", "rank"})
                self.assertEqual(row["recent"] - row["previous"], row["change"])

        with RANKINGS.with_name("scorecard.csv").open(newline="") as stream:
            checks = 0
            for expected in csv.DictReader(stream):
                day = expected["period"]
                if day == "September":
                    continue
                with self.subTest(day=day, model=expected["method"], budget=expected["budget"]):
                    selected = [r["id"] for r in weeks[day]["rows"]
                                if r["rank"][expected["method"]] <= int(expected["budget"])]
                    hits = sum(outcomes[day][member] for member in selected)
                    self.assertEqual(len(selected), int(expected["selected"]))
                    self.assertEqual(hits, int(expected["churners_found"]))
                    self.assertAlmostEqual(hits / len(selected), float(expected["precision"]))
                    checks += 1
            self.assertEqual(checks, 36)
