"""Serve the September replay locally using the saved Phase 5 rankings."""

import argparse
import csv
import hashlib
import json
import math
import os
import sqlite3
import subprocess
import sys
import traceback
from pathlib import Path
from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from build_baseline import SNAPSHOTS, validate_snapshot
from data_pipeline import DATABASE, ROOT


ASSETS = ROOT / "dashboard"
RANKINGS = ROOT / "data/phase5/rankings.csv"
METHODS = ("boosted", "logistic", "baseline")
FILES = {
    "shell.css": "text/css; charset=utf-8",
    "shell.js": "text/javascript; charset=utf-8",
    "ops.html": "text/html; charset=utf-8",
    "ops.css": "text/css; charset=utf-8",
    "ops.js": "text/javascript; charset=utf-8",
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "budget.js": "text/javascript; charset=utf-8",
    "budget.css": "text/css; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "profiles.js": "text/javascript; charset=utf-8",
    "profiles.css": "text/css; charset=utf-8",
    "reliability.js": "text/javascript; charset=utf-8",
    "reliability.css": "text/css; charset=utf-8",
    "overview.js": "text/javascript; charset=utf-8",
    "workspace.js": "text/javascript; charset=utf-8",
    "workspace.css": "text/css; charset=utf-8",
    "strategy.js": "text/javascript; charset=utf-8",
    "strategy.css": "text/css; charset=utf-8",
    "strategy.html": "text/html; charset=utf-8",
    "experiments.html": "text/html; charset=utf-8",
    "experiments.js": "text/javascript; charset=utf-8",
    "trial_math.js": "text/javascript; charset=utf-8",
    "experiments.css": "text/css; charset=utf-8",
    "icons.svg": "image/svg+xml",
    "inter.woff2": "font/woff2",
}


def read_rows(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        yield from csv.DictReader(stream)


def load_replay(snapshots=SNAPSHOTS, rankings=RANKINGS):
    weeks = {}
    outcomes = {}
    eligible = Counter()
    comparable = {}
    seen = set()
    for row in read_rows(snapshots):
        day = row["snapshot_date"]
        if not day.startswith("2026-09-"):
            continue
        validate_snapshot(row)
        key = day, int(row["subscriber_id"])
        if key in seen:
            raise ValueError(f"Duplicate weekly snapshot {key}")
        seen.add(key)
        eligible[day] += 1
        if row["activity_status"] == "comparable":
            comparable[key] = row

    for row in read_rows(rankings):
        day = row["snapshot_date"]
        subscriber = int(row["subscriber_id"])
        history = comparable.pop((day, subscriber), None)
        if history is None or history["window_complete"] != "1":
            raise ValueError(f"Missing, repeated or incomplete snapshot for {subscriber} on {day}")
        cancelled = int(row["churn_next_30d"])
        if cancelled not in (0, 1) or cancelled != int(history["churn_next_30d"]):
            raise ValueError(f"Inconsistent label for {subscriber} on {day}")
        outcomes.setdefault(day, {})[subscriber] = cancelled
        week = weeks.setdefault(day, {
            "eligible": eligible[day], "end": history["window_end"], "rows": [],
        })
        scores = {model: float(row[model + "_score"]) for model in ("boosted", "logistic")}
        if not all(math.isfinite(score) and 0 <= score <= 1 for score in scores.values()):
            raise ValueError(f"Invalid risk score for {subscriber} on {day}")
        week["rows"].append({
            "id": subscriber, "tenure": int(history["tenure_days"]),
            "previous": int(history["previous_2w_workouts"]), "recent": int(history["recent_2w_workouts"]),
            "change": int(history["activity_change_2w"]), "scores": scores,
            "rank": {model: int(row[model + "_rank"]) for model in METHODS},
        })
    if comparable or set(weeks) != set(eligible) or len(weeks) != 4:
        raise ValueError("Rebuild Phase 5 to include all September rankings.")
    for day, week in weeks.items():
        if week["end"] != str(date.fromisoformat(day) + timedelta(days=30)):
            raise ValueError(f"Invalid follow-up window on {day}")
        for model in METHODS:
            ordered = sorted(week["rows"], key=lambda r: (
                r["change"] if model == "baseline" else -r["scores"][model], r["id"]))
            if any(row["rank"][model] != i for i, row in enumerate(ordered, 1)):
                raise ValueError(f"Invalid {model} ranks on {day}")
    return weeks, outcomes


def load_profiles(weeks):
    explanations = json.loads(RANKINGS.with_name("explanations.json").read_text(encoding="utf-8"))
    with closing(sqlite3.connect(DATABASE.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        members = {row[0]: row[1:] for row in db.execute(
            "SELECT subscriber_id, signup_date, plan, channel, region FROM subscribers"
        )}
        counts = {(member, start): value for member, start, value in db.execute(
            "SELECT subscriber_id, week_start, workouts FROM workouts"
        )}
    for day, week in weeks.items():
        profiles = {}
        for row in week["rows"]:
            member = row["id"]
            signup, plan, channel, region = members[member]
            start = date.fromisoformat(signup)
            tenure = (date.fromisoformat(day) - start).days
            activity = []
            for index in range((tenure + 1) // 7):
                week_start = start + timedelta(weeks=index)
                activity.append({"start": str(week_start), "count": counts.get((member, str(week_start)), 0)})
            recent = sum(w["count"] for w in activity[-2:])
            previous = sum(w["count"] for w in activity[-4:-2])
            if (tenure, previous, recent, recent - previous) != (
                    row["tenure"], row["previous"], row["recent"], row["change"]):
                raise ValueError(f"Activity differs from snapshot for {member} on {day}")
            factors = {}
            for method, score in row["scores"].items():
                explanation = explanations[method]
                impacts = explanation["impacts"][day][str(member)]
                reference = explanation["reference"]
                if len(impacts) != 3 or not math.isclose(reference + sum(impacts), score, abs_tol=1e-10):
                    raise ValueError(f"Explanation differs from {method} score for {member} on {day}")
                factors[method] = {"reference": reference, "impacts": impacts}
            profiles[member] = dict(signup=signup, plan=plan, channel=channel, region=region,
                                    activity=activity, factors=factors)
        week["profiles"] = profiles


REPORTS = {
    "/api/strategy": "phase12/strategy.json",
    "/api/experiments": "phase13/experiment.json",
    "/model-lab": "phase11/report.html",
}


def workspace_page(page):
    """Mount shared navigation on served pages, leaving the verified offline report intact."""
    if 'rel="icon"' not in page:
        page = page.replace("</head>", '<link rel="icon" href="data:,"></head>', 1)
    return page.replace("<head>", '<head><script defer src="/shell.js"></script>', 1).replace(
        "</head>", '<link rel="stylesheet" href="/shell.css"></head>', 1
    )


def read_report(path, data=ROOT / "data"):
    """Avoid mixing files from different releases during a rebuild."""
    release = data / "phase11"
    run = (release / "latest.txt").read_text().strip()
    if len(run) != 16 or any(c not in "0123456789abcdef" for c in run):
        raise ValueError("Invalid run ID")
    manifest = json.loads((release / run / "manifest.json").read_bytes())
    if manifest["run_id"] != run:
        raise ValueError("Inconsistent release")
    payload = (data / REPORTS[path]).read_bytes()
    if path == "/model-lab":
        if hashlib.sha256(payload).hexdigest() != manifest["files"]["report.html"]:
            raise ValueError("Stale model report")
        return payload, "text/html; charset=utf-8"
    if path == "/api/strategy":
        expected = (data / "phase12/strategy.sha256").read_text(encoding="ascii").strip()
        if hashlib.sha256(payload).hexdigest() != expected:
            raise ValueError("Stale or damaged strategy data")
    content = json.loads(payload)
    if content["run"] != run or content["version"] != manifest["version"]:
        raise ValueError("Mismatched model release")
    if path == "/api/experiments":
        trial = json.loads((data / "phase13/manifest.json").read_bytes())
        if (trial["run"] != run or trial["version"] != manifest["version"] or
                hashlib.sha256(payload).hexdigest() != trial["artifacts"]["experiment.json"]):
            raise ValueError("Stale trial")
    elif (content["default"] != manifest["champion"] or
          set(content["methods"]) != set(manifest["settings"]) or
          sum(len(rows) for rows in content["weeks"].values()) != manifest["test_rows"]):
        raise ValueError("Incomplete strategy data")
    return payload, "application/json"


class ReplayHandler(BaseHTTPRequestHandler):
    def reply(self, status, data):
        payload = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def operations(self, path, body=None):
        ops = self.server.ops
        if ops is None:
            return self.reply(503, {"error": "Operations unavailable. Check the ML environment and release files."})
        from mlops import InvalidInput
        try:
            if path == "/api/v1/health":
                health = ops.snapshot(True)
                return self.reply(200 if health["ready"] else 503, health)
            if path == "/api/v1/predict":
                return self.reply(200, ops.predict(body))
            if path == "/api/ops/retrain" and set(body) == {"day"} and isinstance(body["day"], str):
                ops.retrain(body["day"])
            elif path == "/api/ops/review" and set(body) == {"alert"} and isinstance(body["alert"], str):
                ops.review(body["alert"])
            elif path != "/api/ops":
                raise InvalidInput("Invalid operation payload.")
            return self.reply(200, ops.snapshot())
        except InvalidInput as exc:
            return self.reply(422, {"error": str(exc)})
        except Exception:
            traceback.print_exc()
            return self.reply(503, {"error": "Operation failed. Verify release files and local storage."})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/v1/predict", "/api/ops/retrain", "/api/ops/review"):
            return self.reply(404, {"error": "Unknown endpoint."})
        host = self.headers.get("Host")
        allowed = {f"{name}:{self.server.server_port}" for name in ("127.0.0.1", "localhost")}
        if host not in allowed or self.headers.get("Origin") not in (None, "http://" + host):
            return self.reply(403, {"error": "Use the local dashboard origin."})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error": "Use application/json."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                return self.reply(413, {"error": "Expected 1 to 4096 bytes."})
            body = json.loads(self.rfile.read(size).decode("utf8"))
            if not isinstance(body, dict):
                raise ValueError()
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "Expected a JSON object."})
        return self.operations(path, body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/api/ops", "/api/v1/health"):
            return self.operations(path)
        name = "index.html" if path == "/" else path[1:]
        if path in ("/strategy", "/experiments", "/ops"):
            name += ".html"
        if path in REPORTS:
            try:
                payload, content_type = read_report(path)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                return self.reply(503, {"error": "Rebuild the report for the current model release."})
        elif name in FILES:
            payload = (ASSETS / name).read_bytes()
            content_type = FILES[name]
        elif path in self.server.api:
            payload = json.dumps(self.server.api[path]).encode()
            content_type = "application/json"
        else:
            self.send_error(404)
            return
        if content_type.startswith("text/html"):
            payload = workspace_page(payload.decode("utf-8")).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        cache = "private, max-age=3600" if name in {"icons.svg", "inter.woff2"} else "no-store"
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(payload)


def create_server(port=0, ops_dir=None):
    weeks, outcomes = load_replay()
    load_profiles(weeks)
    server = ThreadingHTTPServer(("127.0.0.1", port), ReplayHandler)
    try:
        from mlops import Operations, OUTPUT
        server.ops = Operations(ops_dir or OUTPUT)
    except Exception:
        traceback.print_exc()
        server.ops = None
    server.api = {"/api/weeks": weeks}
    server.api.update({f"/api/outcomes/{day}": labels for day, labels in outcomes.items()})
    return server


def serve(port, ops_dir=None):
    with create_server(port, ops_dir) as server:
        print(f"Pennant replay at http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8501)
    args = parser.parse_args()
    # Preserve the original launch command on the local Windows installation.
    pinned = Path(os.environ.get("LOCALAPPDATA", "")) / "venvs/pennant-churn/Scripts/python.exe"
    if sys.prefix == sys.base_prefix and pinned.is_file() and Path(sys.executable) != pinned:
        sys.exit(subprocess.call([str(pinned), "-B", __file__, "--port", str(args.port)]))
    serve(args.port)
