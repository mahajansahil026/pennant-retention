"""Rebuild Pennant from raw inputs and verify the installed release in isolation."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BUILD = ("build_cohort.py", "data_pipeline.py", "build_weekly_snapshots.py",
         "build_baseline.py", "train_models.py", "optimize_models.py",
         "build_strategy.py", "build_experiments.py", "mlops.py")
PYTHON = [sys.executable, "-B", "-W", "error"]
PUBLIC_OUTPUTS = (
    "clean.sqlite", "cohort_2026-07-31.csv", "weekly_snapshots.csv", "weekly_workout_rankings.csv",
    "weekly_baseline_scorecard.csv", "workout_baseline.sqlite", "phase5/explanations.json",
    "phase5/models.joblib", "phase5/rankings.csv", "phase5/scorecard.csv", "phase5/validation.csv",
    "phase11/latest.txt", "phase11/report.html", "phase12/strategy.json", "phase12/strategy.sha256",
    "phase13/manifest.json",
)
MODEL_FILES = {"calibration.csv", "drift.csv", "folds.csv", "models.joblib", "out_of_time.csv",
               "predictions.csv", "report.html", "scorecard.csv", "search.csv", "summary.md"}
TRIAL_FILES = {"experiment.json", "trial.csv", "uplift.joblib"}


def execute(cmd, cwd, env=None):
    result = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace", timeout=600)
    if result.returncode:
        print(result.stdout, flush=True)
        raise SystemExit(f"Failed in {cwd.name}: {' '.join(cmd)}")
    return result.stdout


def check_release(data):
    """Check the published manifests before ignoring report build time."""
    run_id = (data / "phase11/latest.txt").read_text().strip()
    if len(run_id) != 16 or any(c not in "0123456789abcdef" for c in run_id):
        raise ValueError("Invalid model release pointer")
    run = data / "phase11" / run_id
    manifest = json.loads((run / "manifest.json").read_text())
    trial = data / "phase13"
    experiment = json.loads((trial / "manifest.json").read_text())
    if set(manifest["files"]) != MODEL_FILES or set(experiment["artifacts"]) != TRIAL_FILES:
        raise ValueError("Release manifests do not cover the required model and trial files")
    for folder, files in [(run, manifest["files"]), (trial, experiment["artifacts"])]:
        for name, expected in files.items():
            if hashlib.sha256((folder / name).read_bytes()).hexdigest() != expected:
                raise ValueError(f"Artifact differs from manifest: {folder / name}")
    if (manifest["run_id"] != run_id or experiment["run"] != run_id
            or experiment["version"] != manifest["version"]):
        raise ValueError("Inconsistent release IDs")
    if (run / "report.html").read_bytes() != (run.parent / "report.html").read_bytes():
        raise ValueError("Published report differs from the current release")
    strategy = data / "phase12/strategy.json"
    if hashlib.sha256(strategy.read_bytes()).hexdigest() != strategy.with_suffix(".sha256").read_text().strip():
        raise ValueError("Strategy data differs from published checksum")
    return manifest


def fingerprint(data, files):
    meta = check_release(data)
    run_manifest = Path("phase11") / meta["run_id"] / "manifest.json"
    result = {}
    for key in files:
        path = data / key
        payload = path.read_bytes()
        if key == run_manifest:
            meta["files"].pop("report.html")  # Checked above, contains the build timestamp.
            payload = json.dumps(meta, sort_keys=True).encode()
        if key == run_manifest or key.name == "report.html":
            payload = payload.replace(meta["created"].encode(), b"<build-time>")
        result[key] = hashlib.sha256(payload).hexdigest()
    return result


def compare(rebuilt, installed):
    # Enumeration of the newly built files alone cannot detect a skipped export.
    missing = [name for name in PUBLIC_OUTPUTS if not (rebuilt / name).is_file()]
    if missing:
        raise ValueError(f"Rebuild omitted required outputs: {missing}")
    files = sorted(p.relative_to(rebuilt) for p in rebuilt.rglob("*")
                   if p.is_file() and p.relative_to(rebuilt).parts[0] not in {"raw", "phase14"})
    new, old = fingerprint(rebuilt, files), fingerprint(installed, files)
    different = [str(name) for name in files if new[name] != old[name]]
    if different:
        raise ValueError(f"Rebuilt outputs differ: {different}")
    print(f"Matched {len(files)} published artifacts, excluding build timestamps.", flush=True)
    for path in installed.rglob("*.sqlite"):
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as con:
            if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError(f"Integrity check failed: {path}")
            if con.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError(f"Foreign key check failed: {path}")


def browser_checks():
    """Runs in the temporary project so even a write made by a browser test is private."""
    import dashboard

    with dashboard.create_server() as server:
        if not server.ops or not server.ops.snapshot(True)["ready"]:
            raise RuntimeError("Local service checks failed")
        server.RequestHandlerClass.log_message = lambda *args: None
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            env = dict(os.environ, PENNANT_PYTHON=sys.executable, PENNANT_TEST_URL=url)
            tests = sorted(p.name for p in ROOT.glob("test_*.cjs"))
            print(execute(["node", "--test", "--test-concurrency=4", *tests], ROOT, env))
        finally:
            server.shutdown()
            worker.join()


def verify():
    with tempfile.TemporaryDirectory(prefix="pennant-verify-") as temp:
        stage = Path(temp)
        for pattern in ("*.py", "*.cjs"):
            for path in ROOT.glob(pattern):
                shutil.copyfile(path, stage / path.name)
        shutil.copytree(ROOT / "dashboard", stage / "dashboard")
        shutil.copytree(ROOT / "portfolio", stage / "portfolio")
        shutil.copytree(ROOT / "data/raw", stage / "data/raw")
        for script in BUILD:
            print("Building", script, flush=True)
            execute([*PYTHON, script], stage)
        compare(stage / "data", ROOT / "data")
        print(execute([*PYTHON, "portfolio/check.py", str(stage / "data")], ROOT), flush=True)
        print(execute([*PYTHON, "-m", "unittest", "discover"], stage), flush=True)
        print(execute([*PYTHON, "-c", "from verify_project import browser_checks; browser_checks()"],
                      stage), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("Use a positive repeat count.")
    modules = ROOT / "node_modules"
    if not modules.is_dir():
        modules = Path(tempfile.gettempdir()) / "pennant-qa/node_modules"
    os.environ.setdefault("NODE_PATH", str(modules))
    os.environ["PYTHONUTF8"] = "1"
    for iteration in range(args.repeat):
        print(f"Verification pass {iteration+1}/{args.repeat}", flush=True)
        verify()
    print("All verification passes completed.")


if __name__ == "__main__":
    main()
