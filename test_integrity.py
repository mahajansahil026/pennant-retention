"""Cross-phase integrity checks against raw records and malformed input fixtures."""

import csv
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from build_baseline import SNAPSHOTS, build_baseline, validate_snapshot
from build_cohort import active_on, outcome_fields
from dashboard import RANKINGS, REPORTS, load_replay, read_report, read_rows
from data_pipeline import RAW, ROOT, build_database


def write_table(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_verifier_rejects_a_build_that_silently_omits_an_output(self):
        from verify_project import compare

        data = ROOT / "data"
        build = self.folder / "rebuild"
        shutil.copytree(data, build, ignore=shutil.ignore_patterns("phase14", "phase15"))
        (build / "phase5/validation.csv").unlink()
        with self.assertRaisesRegex(ValueError, "validation.csv"):
            compare(build, data)

    def test_verifier_rejects_trial_from_another_model_version(self):
        from verify_project import check_release

        build = self.folder / "rebuild"
        for name in ("phase11", "phase13"):
            shutil.copytree(ROOT / "data" / name, build / name)
        path = build / "phase13/manifest.json"
        trial = json.loads(path.read_text())
        trial["version"] = "different"
        path.write_text(json.dumps(trial))
        with self.assertRaisesRegex(ValueError, "Inconsistent release"):
            check_release(build)

    def test_reconcile_first_cohort_with_raw_dates_and_totals(self):
        day = date(2026, 7, 31)
        cohort = list(read_rows(ROOT / "data/cohort_2026-07-31.csv"))
        raw = list(read_rows(RAW / "subscribers.csv"))
        workouts = list(read_rows(RAW / "workouts.csv"))
        members = {r["subscriber_id"]: r for r in raw if r["signup_date"] <= str(day) and
                   (not r["cancelled_on"] or r["cancelled_on"] > str(day))}
        self.assertEqual(len(cohort), 116)
        self.assertCountEqual(members.keys(), [r["subscriber_id"] for r in cohort])
        self.assertEqual(sum(int(r["churn_next_30d"]) for r in cohort), 13)
        for row in cohort:
            person = members[row["subscriber_id"]]
            end = day + timedelta(days=30)
            event = person["cancelled_on"]
            in_window = str(day) < event <= str(end)
            count = sum(int(w["workouts"]) for w in workouts if w["subscriber_id"] == row["subscriber_id"]
                        and w["week_start"] <= str(day - timedelta(days=6)))
            self.assertEqual(row["workouts_in_completed_weeks"], str(count))
            self.assertEqual(row["cancelled_in_window_on"], event if in_window else "")
            self.assertEqual(row["churn_next_30d"], str(int(in_window)))
            self.assertEqual(row["tenure_days"], str((day - date.fromisoformat(person["signup_date"])).days))

    def test_every_friday_against_raw_memberships_and_workouts(self):
        # Reconstruct completed weeks by their end dates, independently of the
        # snapshot builder, including the ten-week source coverage boundary.
        members = list(read_rows(RAW / "subscribers.csv"))
        activity = {}
        for row in read_rows(RAW / "workouts.csv"):
            end = date.fromisoformat(row["week_start"]) + timedelta(days=6)
            activity.setdefault(row["subscriber_id"], {})[end] = int(row["workouts"])
        saved = list(read_rows(SNAPSHOTS))
        snapshots = {(r["snapshot_date"], r["subscriber_id"]): r for r in saved}
        self.assertEqual(len(saved), len(snapshots))
        for i in range(31):
            day = date(2026, 4, 3) + timedelta(weeks=i)
            until = day + timedelta(days=30)
            for member in members:
                key = member["subscriber_id"]
                start = date.fromisoformat(member["signup_date"])
                cancel = member["cancelled_on"]
                if day < start or (cancel and cancel <= str(day)):
                    continue
                r = snapshots.pop((str(day), key))
                self.assertEqual(int(r["tenure_days"]), (day - start).days)
                label = "1" if cancel and cancel <= str(until) else "0" if until <= date(2026, 10, 31) else ""
                self.assertEqual(r["churn_next_30d"], label)
                ends = [start + timedelta(days=6) + timedelta(weeks=j) for j in range(10)]
                complete = [activity.get(key, {}).get(d, 0) for d in ends if d <= day]
                comparable = len(complete) >= 4 and day < ends[-1] + timedelta(weeks=1)
                self.assertEqual(r["activity_status"] == "comparable", comparable)
                if comparable:
                    recent, previous = sum(complete[-2:]), sum(complete[-4:-2])
                    self.assertEqual((int(r["recent_2w_workouts"]), int(r["previous_2w_workouts"]),
                                      int(r["activity_change_2w"])), (recent, previous, recent - previous))
                else:
                    self.assertEqual(r["activity_change_2w"], "")
        self.assertFalse(snapshots)

    def test_day_zero_day_thirty_and_censoring(self):
        day = date(2026, 10, 1)
        self.assertFalse(active_on(day, day, day))
        for offset, label in [(1, 1), (30, 1), (31, 0)]:
            self.assertEqual(outcome_fields(day, day + timedelta(days=offset))["churn_next_30d"], label)
        self.assertIsNone(outcome_fields(day + timedelta(days=1), None)["churn_next_30d"])

    def test_incomplete_batches_never_replace_good_data(self):
        out = self.folder / "clean.sqlite"
        build_database(RAW, out)
        original = out.read_bytes()
        for empty in ("subscribers.csv", "workouts.csv"):
            for src in RAW.glob("*.csv"):
                data = src.read_bytes()
                (self.folder / src.name).write_bytes(data.splitlines()[0] if src.name == empty else data)
            with self.assertRaisesRegex(ValueError, "no data rows"):
                build_database(self.folder, out)
            self.assertEqual(out.read_bytes(), original)

    def test_invalid_activity_never_replaces_scorecard(self):
        rows = list(read_rows(SNAPSHOTS))
        target = self.folder / "scorecard.sqlite"
        build_baseline(SNAPSHOTS, target)
        original = target.read_bytes()
        source = self.folder / "snapshots.csv"
        good = next(r for r in rows if r["activity_status"] == "comparable")
        for change in [dict(activity_status="unrecognized"),
                       dict(recent_2w_workouts="-1"), dict(previous_2w_workouts="1.5")]:
            write_table(source, [dict(good, **change)])
            with self.assertRaises(ValueError):
                build_baseline(source, target)
            self.assertEqual(original, target.read_bytes())

    def test_replay_rejects_duplicate_snapshots_and_permuted_ranks(self):
        path = self.folder / "bad.csv"
        rows = list(read_rows(SNAPSHOTS))
        duplicate = next(r for r in rows if r["snapshot_date"] == "2026-09-04")
        write_table(path, [*rows, duplicate])
        with self.assertRaisesRegex(ValueError, "Duplicate weekly"):
            load_replay(snapshots=path)
        for key in ["baseline_rank", "boosted_rank", "logistic_rank"]:
            ranks = list(read_rows(RANKINGS))
            ranks[0][key], ranks[1][key] = ranks[1][key], ranks[0][key]
            write_table(path, ranks)
            with self.assertRaisesRegex(ValueError, "ranks"):
                load_replay(rankings=path)

    def test_rejects_future_activity_and_conflicting_snapshot_fields(self):
        rows = list(read_rows(SNAPSHOTS))
        row = next(r for r in rows if r["snapshot_date"] == "2026-09-18"
                   and r["activity_status"] == "comparable" and r["outcome"] == "churned")
        validate_snapshot(row)
        for field, bad in [("last_completed_week_end", "2026-10-25"),
                           ("last_completed_week_end", "2025-01-01"),
                           ("outcome", "stayed_30d"), ("churn_next_30d", "0"),
                           ("activity_change_2w", "999"), ("window_end", "")]:
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                validate_snapshot(dict(row, **{field: bad}))

    def test_modified_strategy_is_rejected_even_with_matching_version_and_counts(self):
        from verify_project import check_release
        for name in ("phase11", "phase12", "phase13"):
            shutil.copytree(ROOT / "data" / name, self.folder / name)
        path = self.folder / "phase12/strategy.json"
        obj = json.loads(path.read_bytes())
        obj["weeks"]["2026-09-18"][0]["scores"]["logistic"]["risk"] = 2
        path.write_text(json.dumps(obj))
        with self.assertRaisesRegex(ValueError, "damaged strategy"):
            read_report("/api/strategy", self.folder)
        with self.assertRaisesRegex(ValueError, "Strategy data"):
            check_release(self.folder)

    def test_published_reports_reject_mixed_versions_and_partial_writes(self):
        data = ROOT / "data"
        run = (data / "phase11/latest.txt").read_text().strip()
        for name in ["phase11/latest.txt", f"phase11/{run}/manifest.json", "phase13/manifest.json",
                     "phase12/strategy.sha256", *REPORTS.values()]:
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(data / name, path)
        for route, name in REPORTS.items():
            path = self.folder / name
            self.assertEqual(read_report(route, self.folder)[0], path.read_bytes())
            if route == "/api/strategy":
                report = json.loads(path.read_bytes())
                report["version"] = "previous"
                path.write_text(json.dumps(report))
            else:
                path.write_bytes(path.read_bytes()+b" ")
            with self.assertRaises(ValueError):
                read_report(route, self.folder)
            path.write_bytes(b"{")
            with self.assertRaises(ValueError):
                read_report(route, self.folder)

    def test_database_and_exports_agree(self):
        with closing(sqlite3.connect((ROOT / "data/workout_baseline.sqlite").as_uri()+"?mode=ro",
                                     uri=True)) as db:
            for table, path, order in [("weekly_rankings","weekly_workout_rankings.csv","rank"),
                                       ("weekly_scorecard","weekly_baseline_scorecard.csv","budget")]:
                stored = db.execute(f"SELECT * FROM {table} ORDER BY snapshot_date,{order}")
                export = list(read_rows(ROOT / "data" / path))
                self.assertEqual([d[0] for d in stored.description], list(export[0]))
                self.assertEqual([list(r.values()) for r in export],
                                 [["" if x is None else str(x) for x in row] for row in stored])
