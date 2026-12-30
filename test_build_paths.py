"""Exercise release writers and validate failure paths without touching published outputs."""
import csv
import io
import json
import os
import runpy
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import build_baseline as baseline
import build_cohort
import build_experiments as experiments
import build_strategy as strategy
import build_weekly_snapshots as weekly
import data_pipeline as pipeline
import mlops
import model_report
import optimize_models as ml
import train_models as train
import verify_project as verifier

ROOT = pipeline.ROOT


def cli(name, *args):
    path = ROOT / (name + ".py")
    output = io.StringIO()
    with patch.object(sys, "argv", [str(path), *map(str, args)]), redirect_stdout(output):
        runpy.run_path(str(path), run_name="__main__")
    return output.getvalue()


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()


class Writers(Sandbox):
    def test_cohort_to_rankings_from_raw_data(self):
        db = self.data / "clean.sqlite"
        snapshots = self.data / "weekly_snapshots.csv"
        ranks = self.data / "weekly_workout_rankings.csv"
        with (patch.object(pipeline, "ROOT", self.root), patch.object(pipeline, "DATABASE", db),
              patch.object(pipeline, "build_database", partial(pipeline.build_database, destination=db)),
              patch.object(weekly, "OUTPUT", snapshots), patch.object(baseline, "SNAPSHOTS", snapshots),
              patch.object(baseline, "RANKINGS", ranks)):
            self.assertIn("116 eligible", cli("build_cohort"))
            self.assertIn("weekly_snapshots", cli("build_weekly_snapshots"))
            self.assertIn("weekly_workout_rankings", cli("build_baseline"))
            self.assertIn("430 training rows", cli("train_models"))
        for path in self.data.rglob("*"):
            if path.is_file():
                original = pipeline.ROOT / path.relative_to(self.root)
                if path.suffix == ".joblib":
                    # In-process serialization can differ. The clean CLI rebuild
                    # separately verifies identical bytes in verify_project.py.
                    actual, expected = map(train.joblib.load, (path, original))
                    features = [row.features for row in train.load_rows()]
                    models, reference = actual.pop("models"), expected.pop("models")
                    self.assertEqual(actual, expected)
                    self.assertEqual(models.keys(), reference.keys())
                    for method, model in models.items():
                        self.assertEqual(model.predict_proba(features).tolist(),
                                         reference[method].predict_proba(features).tolist())
                    continue
                self.assertEqual(mlops.checksum(path), mlops.checksum(original), path.name)
        with self.assertRaisesRegex(ValueError, "coverage"):
            build_cohort.build_cohort(pipeline.COVERAGE_END + timedelta(days=1))

    def test_frozen_experiment_republish_and_corruption(self):
        # Fit once. Reuse those fits to test repeat publication and interrupted writes.
        output = self.data / "phase11"
        trained = ml.train(ml.training_rows(ml.prepare(), ml.FREEZE))
        with patch.object(ml, "train", return_value=trained), redirect_stdout(io.StringIO()):
            target = ml.run(output)
            self.assertEqual(target.name, (ml.OUTPUT / "latest.txt").read_text().strip())
            self.assertEqual(ml.run(output), target)
            path = target / "manifest.json"
            saved = json.loads(path.read_bytes())
            html = (output / "report.html").read_bytes()
            path.write_text(json.dumps(dict(saved, version="wrong")))
            with self.assertRaisesRegex(ValueError, "manifest"):
                ml.run(output)
            path.write_text(json.dumps(saved))
            scorecard = target / "scorecard.csv"
            scorecard.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "Modified run"):
                ml.run(output)
            saved["files"]["scorecard.csv"] = mlops.checksum(scorecard)
            path.write_text(json.dumps(saved))
            with self.assertRaisesRegex(ValueError, "Non-reproducible"):
                ml.run(output)
            self.assertEqual((output / "report.html").read_bytes(), html)

    def test_trial_and_strategy_publication(self):
        # Two cluster samples keep this unit test short. verify_project rebuilds all 80.
        dest = self.data / "phase12/strategy.json"
        samples = strategy.bootstrap_indices
        with (patch.object(strategy, "bootstrap_indices", lambda rows: samples(rows, 2)),
              patch.object(strategy, "REPLICATES", 2), redirect_stdout(io.StringIO())):
            strategy.run(dest)
        self.assertEqual(mlops.checksum(dest), dest.with_suffix(".sha256").read_text().strip())
        payload = json.loads(dest.read_bytes())
        self.assertEqual(sum(map(len, payload["weeks"].values())), 234)
        self.assertEqual(len(payload["weeks"]["2026-09-18"][0]["scores"]["logistic"]["boot"]), 2)
        with patch.object(pipeline, "ROOT", self.root):
            self.assertIn("6000 evaluation", cli("build_experiments"))
        for f in (self.data / "phase13").iterdir():
            self.assertEqual(mlops.checksum(f), mlops.checksum(experiments.OUTPUT / f.name))
        with self.assertRaisesRegex(ValueError, "equally"):
            experiments.synthesize(7, 42, "bad", {})

    def test_stale_model_inputs_and_unusable_training_data(self):
        rows = ml.prepare()
        history = ml.training_rows(rows, ml.FREEZE)
        test = [r for r in rows if r.day in train.TEST]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            ml.train(history + history[:1])
        with self.assertRaisesRegex(ValueError, "observations"):
            ml.walk_forward([], ml.CANDIDATES[0])
        with self.assertRaisesRegex(ValueError, "classes"):
            ml.fit_calibration([])
        with self.assertRaisesRegex(ValueError, "probabilities"):
            ml.quality([1], [float("nan")])
        with patch.object(ml, "minimize", return_value=SimpleNamespace(success=False, message="fixture")):
            with self.assertRaisesRegex(ValueError, "Calibration failed"):
                ml.fit_calibration([dict(label=i, day="2026-07-01", probability=.5) for i in range(2)])
        with self.assertRaisesRegex(ValueError, "Unknown model"):
            train.fit_model("absent", 1, history)
        with self.assertRaisesRegex(ValueError, "Phase 4"):
            train.replay([], {})
        with self.assertRaisesRegex(ValueError, "population"):
            ml.references(test[1:])
        with self.assertRaisesRegex(ValueError, "labels differ"):
            ml.references([replace(test[0], label=1-test[0].label), *test[1:]])
        with patch.object(ml, "load_rows", return_value=[]), self.assertRaisesRegex(ValueError, "snapshots"):
            ml.prepare()
        example = train.Snapshot(ml.FREEZE, 1, (27, 1, 0, -1), 0)
        with self.assertRaisesRegex(ValueError, "coverage"):
            ml.engineer(example, example.day, {})
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            ml.engineer(example, example.day - timedelta(days=27), {})
        with self.assertRaisesRegex(ValueError, "lacks a class"):
            list(strategy.bootstrap_indices(history[:1]))
        with self.assertRaisesRegex(ValueError, "Missing"):
            model_report.evaluate([], [], {}, "logistic", [])
        with self.assertRaisesRegex(ValueError, "counts differ"):
            model_report.evaluate(history, test, {"model": []}, "logistic", [])
        with self.assertRaisesRegex(ValueError, "count differs"):
            model_report.monitor(history, test, [], [], [])

    def test_reject_mixed_bundle_and_bad_release_pointer(self):
        root = self.data / "phase11"
        shutil.copytree(ml.OUTPUT, root)
        pointer = root / "latest.txt"
        version = root / pointer.read_text().strip()
        rows = ml.prepare()
        history = ml.training_rows(rows, ml.FREEZE)
        test = [r for r in rows if r.day in train.TEST]
        with patch.object(ml, "OUTPUT", root):
            with self.assertRaisesRegex(ValueError, "Rebuild"):
                strategy.load_release(history[:-1], test)
            with patch.object(strategy.joblib, "load", return_value={"freeze": "yesterday"}):
                with self.assertRaisesRegex(ValueError, "Wrong model"):
                    strategy.load_release(history, test)
            (version / "predictions.csv").write_bytes(b"truncated")
            with self.assertRaisesRegex(ValueError, "file has changed"):
                strategy.load_release(history, test)
            pointer.write_text("broken")
            with self.assertRaisesRegex(ValueError, "run ID"):
                strategy.load_release(history, test)

    def test_raw_and_snapshot_contracts(self):
        for field, value in [("workouts", "1.1"), ("subscriber_id", str(2**53))]:
            with self.assertRaises(ValueError):
                pipeline.normalize(field, value)
        for text in ["invalid\n", "subscriber_id,week_start,workouts\n1,2026-07-01\n"]:
            (self.root / "workouts.csv").write_text(text)
            with self.assertRaises(ValueError):
                pipeline.read_table(self.root, "workouts")
        (self.root / "subscribers.csv").write_text(
            "subscriber_id,signup_date,plan,channel,region,cancelled_on\n1,2026-07-01,M,A,B,\n")
        for start in ["2026-06-30", "2026-11-01", "2026-07-02"]:
            (self.root / "workouts.csv").write_text("subscriber_id,week_start,workouts\n1," + start + ",1\n")
            db = self.data / "sample.sqlite"
            with self.assertRaises(ValueError):
                pipeline.build_database(self.root, db)
                weekly.build_weekly_snapshots(db, self.data / "out.csv")
        (self.root / "subscribers.csv").write_text(
            "subscriber_id,signup_date,plan,channel,region,cancelled_on\n1,2026-07-01,M,A,B,2026-06-30\n")
        with self.assertRaisesRegex(ValueError, "subscription dates"):
            pipeline.build_database(self.root, db)

        with weekly.OUTPUT.open(newline="") as f:
            row = next(r for r in csv.DictReader(f) if r["activity_status"] == "comparable")
        for bad in [dict(activity_change_2w="invalid"), dict(last_completed_week_end="")]:
            with self.assertRaises(ValueError):
                baseline.validate_snapshot(dict(row, **bad))
        with self.assertRaisesRegex(ValueError, "Missing outcome"):
            baseline.validate_snapshot({k: v for k, v in row.items() if k != "outcome"})
        csvpath = self.root / "snap.csv"
        for records in [[], [row, row], [dict(row, tenure_days="1")]]:
            with csvpath.open("w", newline="") as f:
                writer = csv.DictWriter(f, row)
                writer.writeheader()
                writer.writerows(records)
            with self.assertRaises(ValueError):
                if records:
                    train.load_rows(csvpath)
                else:
                    baseline.build_baseline(csvpath, db)


class ReleaseVerification(Sandbox):
    def copy_data(self):
        shutil.copytree(ROOT / "data", self.data, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("phase14", "phase15"))

    def test_manifests_fail_closed(self):
        self.copy_data()
        pointer = self.data / "phase11/latest.txt"
        run = self.data / "phase11" / pointer.read_text().strip()
        manifest = run / "manifest.json"
        for path, bad, reason in [
            (pointer, b"old", "pointer"),
            (manifest, json.dumps(dict(json.loads(manifest.read_bytes()), files={})).encode(), "required"),
            (run / "scorecard.csv", b"changed", "differs"),
            (self.data / "phase11/report.html", b"old", "Published report"),
        ]:
            original = path.read_bytes()
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                path.write_bytes(bad)
                verifier.check_release(self.data)
            path.write_bytes(original)
        (self.data / "phase5/rankings.csv").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "rankings.csv"):
            verifier.compare(self.data, ROOT / "data")

    def test_cli_repeats_stages_without_recursing_into_unittest(self):
        calls = []

        def simulate_build(cmd, cwd, **opts):
            # Use a known-good rebuild fixture at the subprocess boundary.
            calls.append(cmd)
            if cmd[-1] == verifier.BUILD[0]:
                self.assertTrue((cwd / "data/raw/subscribers.csv").is_file())
                self.assertFalse((cwd / "data/phase14").exists())
                shutil.copytree(ROOT / "data", cwd / "data", dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("phase14", "phase15"))
            return SimpleNamespace(returncode=0, stdout="OK")

        with (patch.object(sys, "argv", ["verify_project.py", "--repeat", "2"]),
              patch.dict(os.environ), patch.object(verifier.subprocess, "run", side_effect=simulate_build),
              redirect_stdout(io.StringIO()) as log):
            verifier.main()
        self.assertEqual(log.getvalue().count("Matched 30"), 2)
        self.assertEqual(sum("discover" in cmd for cmd in calls), 2)
        self.assertEqual(sum("browser_checks()" in cmd[-1] for cmd in calls), 2)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli("verify_project", "--repeat", 0)
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "Failed"):
            verifier.execute([sys.executable, "-c", "raise SystemExit(2)"], self.root)

    def test_node_resolution_with_and_without_local_dependencies(self):
        for local in (False, True):
            if local:
                (self.root / "node_modules").mkdir()
            expected = (self.root if local else Path(tempfile.gettempdir()) / "pennant-qa") / "node_modules"
            with patch.object(verifier, "ROOT", self.root), patch.object(verifier, "verify") as run, \
                    patch.object(sys, "argv", ["verify_project.py"]), patch.dict(os.environ), \
                    redirect_stdout(io.StringIO()):
                os.environ.pop("NODE_PATH", None)
                verifier.main()
                self.assertEqual(Path(os.environ["NODE_PATH"]), expected)
                run.assert_called_once()

    def test_browser_launcher_binds_loopback_and_stops_on_error(self):
        import dashboard
        create = dashboard.create_server
        with (patch.object(dashboard, "create_server", side_effect=lambda: create(0, self.root)),
              patch.object(verifier, "execute", side_effect=RuntimeError("node failed")) as run,
              self.assertRaisesRegex(RuntimeError, "node failed")):
            verifier.browser_checks()
        cmd, cwd, env = run.call_args.args
        self.assertIn("test_workspace.cjs", cmd)
        self.assertEqual(cwd, ROOT)
        self.assertTrue(env["PENNANT_TEST_URL"].startswith("http://127.0.0.1:"))
        with patch.object(dashboard, "create_server") as start:
            start.return_value.__enter__.return_value.ops = None
            with self.assertRaisesRegex(RuntimeError, "service checks"):
                verifier.browser_checks()

    def test_broken_foreign_key_stops_verification(self):
        self.copy_data()
        with closing(sqlite3.connect(self.data / "damaged.sqlite")) as db:
            db.executescript("CREATE TABLE parent(id INTEGER PRIMARY KEY);"
                             "CREATE TABLE child(id INTEGER REFERENCES parent(id));INSERT INTO child VALUES(1);")
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "Foreign key"):
            verifier.compare(ROOT / "data", self.data)


    def test_integrity_errors_stop_verification(self):
        self.copy_data()
        path = self.data / "damaged.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("CREATE TABLE records(name TEXT UNIQUE);"
                             "INSERT INTO records VALUES('original_record');")
            db.commit()
        # Only change one of the two copies, leaving the unique index inconsistent.
        image = path.read_bytes()
        self.assertEqual(image.count(b"original_record"), 2)
        path.write_bytes(image.replace(b"original_record", b"modified_record", 1))
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "Integrity check"):
            verifier.compare(ROOT / "data", self.data)

    def test_dashboard_rejects_mixed_report_releases(self):
        import dashboard
        self.copy_data()
        pointer = self.data / "phase11/latest.txt"
        run = pointer.read_text().strip()
        meta = pointer.parent / run / "manifest.json"
        strategy_path = self.data / "phase12/strategy.json"
        for file, changes, reason in [
            (pointer, None, "Invalid run ID"),
            (meta, dict(run_id="other"), "Inconsistent"),
            (meta, dict(version="different"), "Mismatched"),
            (meta, dict(test_rows=0), "Incomplete"),
        ]:
            original = file.read_bytes()
            file.write_text(json.dumps(dict(json.loads(original), **changes)) if changes else "invalid")
            with self.assertRaisesRegex(ValueError, reason):
                dashboard.read_report("/api/strategy", self.data)
            file.write_bytes(original)
        self.assertEqual(dashboard.read_report("/api/strategy", self.data)[0], strategy_path.read_bytes())

    def test_cli_writers_are_isolated(self):
        # Redirect the CLI's project root without changing the working directory.
        shutil.copytree(pipeline.RAW, self.data / "raw")
        resolve = Path.resolve
        def sandbox(path, *args, **kwargs):
            if path == ROOT / "data_pipeline.py":
                return self.root / path.name
            return resolve(path, *args, **kwargs)
        with patch.object(Path, "resolve", sandbox):
            self.assertIn("workouts.", cli("data_pipeline"))
        self.assertEqual(mlops.checksum(self.data / "clean.sqlite"), mlops.checksum(pipeline.DATABASE))
        for filename in ("optimize_models.py", "train_models.py", "build_weekly_snapshots.py"):
            shutil.copyfile(ROOT / filename, self.root / filename)
        with patch.object(pipeline, "ROOT", self.root):
            result = json.loads(cli("mlops"))
            self.assertTrue(all(result["checks"].values()))
            with patch.object(train, "load_rows", return_value=[]), self.assertRaisesRegex(ValueError, "snapshots"):
                cli("optimize_models")
            with patch.object(ml, "prepare", return_value=[]), self.assertRaisesRegex(ValueError, "Rebuild"):
                cli("build_strategy")
        python = self.root / "venvs/pennant-churn/Scripts/python.exe"
        python.parent.mkdir(parents=True)
        python.touch()
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}), patch.object(sys, "prefix", sys.base_prefix), \
                patch("subprocess.call", return_value=7) as launch, self.assertRaises(SystemExit) as status:
            cli("dashboard", "--port", 8507)
        self.assertEqual(status.exception.code, 7)
        self.assertEqual(launch.call_args.args[0][-2:], ["--port", "8507"])

    def test_model_and_snapshot_edge_cases(self):
        import numpy as np
        import dashboard
        from unittest.mock import Mock
        estimator = Mock()
        estimator.predict_proba.side_effect = [np.zeros((1, 2)), np.zeros((4, 2)), np.ones((1, 2))]
        with self.assertRaisesRegex(ValueError, "SHAP"):
            strategy.paired_shap(estimator, [[0]], [[1]])
        history = ml.prepare()
        with patch.object(ml, "training_rows", return_value=history), self.assertRaisesRegex(ValueError, "cutoff"):
            ml.walk_forward(history, ml.CANDIDATES[0])
        with patch.object(strategy, "MAX_WORKOUTS", -1), self.assertRaisesRegex(ValueError, "limits"):
            next(strategy.activities(history))
        with weekly.OUTPUT.open(newline="") as f:
            rows = list(csv.DictReader(f))
        short = next(r for r in rows if r["activity_status"] == "insufficient_history")
        with self.assertRaisesRegex(ValueError, "outside workout coverage"):
            baseline.validate_snapshot(dict(short, previous_2w_workouts="0"))
        # Exercise the replay's independent window guard if upstream validation is bypassed.
        for r in rows:
            r["window_end"] = "2027-01-01"
        read = dashboard.read_rows
        with patch.object(dashboard, "validate_snapshot"), \
                patch.object(dashboard, "read_rows", side_effect=[rows, list(read(dashboard.RANKINGS))]), \
                self.assertRaisesRegex(ValueError, "follow-up"):
            dashboard.load_replay()
        test = [r for r in history if r.day in train.TEST]
        reports = model_report.evaluate(history, test, {"logistic": np.full(len(test), .5)},
                                        "logistic", [{"probability": .5}])
        self.assertTrue(all(r["segment"] == "all" for r in reports["scorecard"]))

    def test_overlapping_trial_and_misaligned_features(self):
        import numpy as np
        rows = ml.prepare()
        history = ml.training_rows(rows, ml.FREEZE)
        test = [r for r in rows if r.day in train.TEST]
        key, bundle, saved = strategy.load_release(history, test)
        trial = experiments.synthesize(60, 42, "T", bundle)
        with patch.object(experiments, "synthesize", return_value=trial), patch.object(experiments, "fit_uplift"), \
                self.assertRaisesRegex(ValueError, "overlap"):
            experiments.publish(self.root)
        name = next(iter(bundle["models"]))
        with patch.object(strategy, "load_release", return_value=(key, bundle, saved)), \
                patch.object(strategy, "bootstrap_indices", return_value=[]), redirect_stdout(io.StringIO()):
            with patch.dict(bundle["features"], {name: []}), self.assertRaisesRegex(ValueError, "schema"):
                strategy.generate()
            saved[str(test[0].day), test[0].subscriber, name] = -1
            with patch.object(strategy, "bootstrap_scores"), \
                    patch.object(strategy, "paired_shap", return_value=(0, np.zeros((len(test), 1)))), \
                    self.assertRaisesRegex(ValueError, "scenario anchor"):
                strategy.generate()
