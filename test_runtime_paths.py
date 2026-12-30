"""Local HTTP and private-console integration tests. All writes use disposable state."""
import csv
import io
import json
import os
import secrets
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import dashboard
import delivery
import mlops
import production
from test_build_paths import cli

SCORE = {"tenure_days": 41, "workouts": [3, 4, 3, 2, 1, 0]}


class ReplayHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.server = dashboard.create_server(0, cls.root)
        cls.addClassCleanup(cls.server.server_close)
        worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        worker.start()
        cls.addClassCleanup(worker.join)
        cls.addClassCleanup(cls.server.shutdown)

    def send(self, url, code=200, payload=None, **headers):
        c = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            if isinstance(payload, dict):
                payload = json.dumps(payload)
            with patch.object(dashboard.ReplayHandler, "log_message"):
                c.request("GET" if payload is None else "POST", url, payload,
                          {"Content-Type": "application/json", **headers})
                with c.getresponse() as r:
                    body = r.read()
                    self.assertEqual(r.status, code, (url, body[:100]))
                    self.assertEqual(int(r.getheader("Content-Length")), len(body))
                    if r.getheader("Content-Type").startswith("application/json"):
                        return json.loads(body)
                    return body
        finally:
            c.close()

    def test_pages_assets_and_blind_replay(self):
        for route in ("/", "/model-lab", "/strategy", "/experiments", "/ops"):
            self.assertIn(b"shell.js", self.send(route))
        for route in ("/shell.css", "/inter.woff2", "/api/strategy", "/api/experiments"):
            self.assertTrue(self.send(route))
        self.assertIn('rel="icon"', dashboard.workspace_page("<head></head>"))
        weeks = self.send("/api/weeks")
        for day, week in weeks.items():
            self.assertNotIn("churn_next_30d", json.dumps(week))
            labels = self.send("/api/outcomes/" + day)
            self.assertEqual({str(row["id"]) for row in week["rows"]}, set(labels))
        self.send("/absent", 404)
        with patch.object(dashboard, "read_report", side_effect=ValueError("damaged")):
            self.send("/api/strategy", 503)

    def test_review_refit_and_input_failures(self):
        self.assertTrue(self.send("/api/v1/health")["ready"])
        ops = self.send("/api/ops")
        key = next(a["id"] for w in self.server.ops.report["weeks"] for a in w["alerts"])
        self.assertIn(key, self.send("/api/ops/review", payload={"alert": key})["reviewed"])
        self.assertEqual(len(self.send("/api/ops/retrain", payload={"day": mlops.DAYS[0]})["fits"]), 4)
        self.assertTrue(ops)
        self.send("/api/ops/review", 422, {"alert": "unknown"})
        self.send("/api/ops/retrain", 422, {"day": "2026-01-01"})
        self.send("/api/ops/review", 422, {})
        self.send("/absent", 404, {})
        url = "/api/v1/predict"
        for body, status in [("{}", 422), ("[1]", 400), ("bad", 400), (" " * 4097, 413)]:
            self.send(url, status, body)
        self.send(url, 415, SCORE, **{"Content-Type": "text/plain"})
        self.send(url, 403, SCORE, Origin="https://elsewhere.example")
        for _ in range(31):
            self.assertTrue(0 <= self.send(url, payload=SCORE)["risk_30d"] <= 1)
        self.assertEqual(len(self.server.ops.monitor.window), 31)
        with patch.object(self.server, "ops", None):
            self.send("/api/ops", 503)
        with patch.object(self.server.ops, "snapshot", side_effect=OSError), redirect_stderr(io.StringIO()):
            self.send("/api/ops", 503)

    def test_degraded_start_and_command_line_port(self):
        with patch.object(mlops, "Operations", side_effect=OSError), redirect_stderr(io.StringIO()):
            with dashboard.create_server(0, self.root) as server:
                self.assertIsNone(server.ops)
            with patch("http.server.ThreadingHTTPServer.serve_forever") as serve:
                self.assertIn("127.0.0.1", cli("dashboard", "--port", 0))
                serve.assert_called_once()

    def test_invalid_replay_data_and_explanations(self):
        with dashboard.RANKINGS.open(newline="") as src:
            rows = list(csv.DictReader(src))
        target = self.root / "bad.csv"
        for bad in [rows[1:], rows + rows[:1], [dict(rows[0], logistic_score="nan"), *rows[1:]],
                    [dict(rows[0], churn_next_30d=str(1-int(rows[0]["churn_next_30d"]))), *rows[1:]]]:
            with target.open("w", newline="") as f:
                writer = csv.DictWriter(f, rows[0])
                writer.writeheader()
                writer.writerows(bad)
            with self.assertRaises(ValueError):
                dashboard.load_replay(rankings=target)
        for field in ("previous", "score"):
            weeks, _ = dashboard.load_replay()
            row = next(iter(weeks.values()))["rows"][0]
            if field == "score":
                row["scores"]["logistic"] += .02
            else:
                row[field] += 1
            with self.assertRaises(ValueError):
                dashboard.load_profiles(weeks)


class Console(unittest.TestCase):
    origin = "https://console.example"

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.secret = secrets.token_urlsafe(24)
        cls.app = production.create_app(tmp.name, delivery.account("owner", "operator", cls.secret), cls.origin)
        cls.app.testing = True

    def setUp(self):
        self.client = self.app.test_client()
        result = self.client.post("/login", data={"username": "owner", "password": self.secret},
                                  base_url=self.origin, headers={"Origin": self.origin})
        self.assertEqual(result.status_code, 303)

    def get(self, route):
        return self.client.get(route, base_url=self.origin)

    def send(self, route, payload, code=200):
        response = self.client.post(route, json=payload, base_url=self.origin, headers={"Origin": self.origin})
        self.assertEqual(response.status_code, code, response.data[:100])
        return response.json

    def test_signed_in_reports_and_audit_failure(self):
        for route in ["/api/session", "/api/v1/health", "/model-lab", "/api/strategy", "/api/experiments",
                      "/strategy", "/ops", "/experiments", "/app.js"]:
            self.assertEqual(self.get(route).status_code, 200, route)
        self.assertEqual(self.get("/missing").status_code, 404)
        with patch.object(self.app.extensions["delivery"], "track", side_effect=OSError), redirect_stdout(io.StringIO()) as log:
            self.assertEqual(self.get("/api/weeks").status_code, 200)
            self.assertIn("audit_unavailable", log.getvalue())
        with patch.object(dashboard, "read_report", side_effect=ValueError), redirect_stdout(io.StringIO()):
            self.assertEqual(self.get("/model-lab").status_code, 503)

    def test_live_rehearsal_restores_champion_and_keeps_real_state(self):
        before = self.get("/api/live").json
        self.send("/api/live/rehearsal", {"bad": 1}, 422)
        result = self.send("/api/live/rehearsal", {})
        self.assertTrue(result["synthetic"] and result["restored"] and result["review"]["eligible"])
        self.assertEqual(self.get("/api/live").json["stats"], before["stats"])
        self.send("/api/live/control", {}, 422)
        self.send("/api/live/control", {"action": "refresh", "target": ""})
        self.send("/api/v1/events", [], 422)
        live = self.app.extensions["live"]
        receipt = self.send("/api/v1/events", dict(SCORE, type="snapshot", event_id="unique",
                            subject="sample", observed_at=live.now()), 201)
        self.send("/api/v1/outcomes", {"prediction_id": receipt["prediction_id"], "churn": 0}, 409)
        self.send("/api/v1/outcomes", {"prediction_id": 42, "churn": 0}, 422)

    def test_incomplete_rehearsal_cannot_promote(self):
        with patch("stream.VALIDATION", 41):
            result = self.send("/api/live/rehearsal", {})
        self.assertFalse(result["review"]["eligible"])
        self.assertEqual(result["review"]["enrolled"], 40)
        self.assertTrue(result["restored"])
        self.assertFalse(any(item["action"] == "Restored" for item in result["history"]))

    def test_local_restart_preserves_validation_log(self):
        import sqlite3
        from contextlib import closing
        origin = "http://127.0.0.1:8515"
        with tempfile.TemporaryDirectory() as root:
            for _ in range(2):
                app = production.create_app(root, None, origin)
                response = app.test_client().get("/livez", base_url=origin)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Strict-Transport-Security", response.headers)
                app.extensions["backend"].close()
            with closing(sqlite3.connect(Path(root) / "operations.sqlite")) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM events WHERE kind='Validation'").fetchone()[0], 1)

    def test_decision_api_and_invalid_commands(self):
        self.assertEqual(self.get("/api/automation").status_code, 200)
        self.send("/api/automation/choices", dict(settings={}, search="", group="all", page=0))
        self.assertEqual(len(self.send("/api/automation/rehearsal", {})["steps"]), 5)
        for route in ["/api/command?offset=nan", "/api/command/audit/9223372036854775808"]:
            self.assertEqual(self.get(route).status_code, 422)
        self.send("/api/intelligence/ask", {}, 422)
        self.send("/api/intelligence/review", {}, 422)
        # A second request must fail while a rehearsal holds the lock.
        def nested(_):
            self.send("/api/live/rehearsal", {}, 409)
            return {"finished": True}
        with patch("live_api.exercise", side_effect=nested):
            self.assertTrue(self.send("/api/live/rehearsal", {})["finished"])

    def test_private_setup_race_and_invalid_sessions(self):
        with tempfile.TemporaryDirectory() as root:
            first, second = [delivery.Store(root, None, "local", "model") for _ in range(2)]
            first.setup("owner", self.secret)
            with self.assertRaisesRegex(ValueError, "registered"):
                second.setup("another", self.secret)
            self.assertIsNone(first.identity("invalid"))
        for user, password in [("X", self.secret), ("owner", "short")]:
            with self.assertRaises(ValueError):
                delivery.account(user, "operator", password)

    def test_unavailable_candidate_degrades_readiness(self):
        live = self.app.extensions["live"]
        with patch.object(live, "state", return_value=dict(champion=live.base, challenger="absent")), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(self.get("/readyz").status_code, 503)

    def test_maintenance_workers_recover_and_stop(self):
        from unittest.mock import Mock
        business = self.app.extensions["intelligence"]
        live = self.app.extensions["live"]
        business.weekly(live)
        business.weekly(live)
        stop = Mock()
        stop.wait.side_effect = [False, False, True]
        stop.is_set.side_effect = [False, False, True]
        with redirect_stdout(io.StringIO()) as log, \
                patch.object(business, "weekly", side_effect=[OSError, None]) as weekly:
            business.worker(live, stop)
            self.assertEqual(weekly.call_count, 2)
            stop.wait.side_effect = None
            with patch.object(live, "control", side_effect=[OSError, None]) as run:
                live.worker(stop)
                self.assertEqual(run.call_count, 2)
        self.assertIn("weekly_brief_failed", log.getvalue())
        self.assertIn("maintenance_failed", log.getvalue())

    def test_scenario_question_boundaries(self):
        import intelligence
        business = self.app.extensions["intelligence"]
        ask = business.assistant.ask
        self.assertIsNone(intelligence.interval(0, 0))
        for prompt in ("monthly and annual churn", "purple dinosaurs"):
            self.assertFalse(ask(prompt, {})["supported"])
        self.assertEqual(ask("compare monthly and annual", {})["intent"], "overview")
        self.assertIn("own contact limit", ask("compare contacts by plan", {})["answer"])
        with patch.object(business, "select", return_value=[]), self.assertRaises(mlops.InvalidInput):
            business.analyze({})

    def test_mismatched_intelligence_sources(self):
        import intelligence
        ops = self.app.extensions["operations"]
        weeks, labels = dashboard.load_replay()
        dashboard.load_profiles(weeks)
        payload = json.loads(dashboard.read_report("/api/strategy")[0])
        def load():
            intelligence.Intelligence(ops, weeks, labels, payload, self.app.extensions["delivery"])
        with patch.object(ops, "run", "changed"), self.assertRaisesRegex(ValueError, "strategy"):
            load()
        with patch.dict(ops.files, {ops.folder / "predictions.csv": "wrong"}), self.assertRaisesRegex(ValueError, "Prediction release"):
            load()
        day = min(weeks)
        labels[day][-1] = 0
        with self.assertRaisesRegex(ValueError, "cohort"):
            load()
        weeks[day]["rows"].append(weeks[day]["rows"][0])
        payload["weeks"][day][0]["scores"][payload["default"]]["boot"] = []
        with self.assertRaisesRegex(ValueError, "refit mismatch"):
            load()

    def test_bad_settings_fail_before_boot(self):
        for kw in [dict(token_hash="bad"), dict(metrics_hash="bad"), dict(event_hash="bad"),
                   dict(revision="invalid version")]:
            with self.assertRaises(ValueError):
                production.create_app("unused", {}, self.origin, **kw)

    def test_cli_and_environment(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            users = Path(tmp) / "users.json"
            with patch("getpass.getpass", side_effect=["different", "password"]), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    cli("production", "account", "owner", "operator")
            with patch("getpass.getpass", return_value=self.secret):
                cli("production", "account", "owner", "operator", "--file", users)
                printed = cli("production", "account", "owner", "operator")
                self.assertIn("owner", json.loads(printed))
                self.assertNotIn(self.secret, printed)
            dsn = Path(tmp) / "dsn"
            os.environ.update(LOCALAPPDATA=tmp, PENNANT_USERS_FILE=str(users), PENNANT_STATE_DIR=tmp,
                              PENNANT_DATABASE_FILE=str(dsn), PENNANT_ORIGIN=self.origin)
            for key in ("PENNANT_USERS", "PENNANT_DATABASE_URL"):
                with patch.dict(os.environ, {key: "duplicate"}), self.assertRaises(ValueError):
                    production.from_env()
            dsn.write_text(" ")
            with self.assertRaises(ValueError):
                production.from_env()
            dsn.write_text("fixture")
            with patch.object(production, "create_app") as create:
                production.from_env()
                self.assertEqual(create.call_args.kwargs["dsn"], "fixture")
                del os.environ["PENNANT_DATABASE_FILE"]
                production.from_env()
                self.assertIsNone(create.call_args.kwargs["dsn"])
            for argv, host in [(["preview", "--port", "8580"], "127.0.0.1"), ([], "0.0.0.0")]:
                with (patch.object(sys, "argv", ["production.py", *argv]), patch.object(production, "serve") as serve,
                      patch.object(production, "create_app"), patch("threading.Thread"), redirect_stdout(io.StringIO())):
                    production.main()
                    if argv:
                        self.assertEqual(production.create_app.call_args.args[0], Path(tmp) / "Pennant/preview")
                    self.assertEqual(serve.call_args.kwargs["host"], host)
                    self.assertFalse(serve.call_args.kwargs["expose_tracebacks"])


class ReleaseController(unittest.TestCase):
    origin = "https://service.example"
    sha = "b" * 40

    def setUp(self):
        import deploy
        self.client = deploy.Render("srv-one", "example", self.origin)

    def test_monitor_release_and_rollback_http_contracts(self):
        from urllib.error import HTTPError

        def response(body, code=200):
            stream = io.BytesIO(json.dumps(body).encode())
            if code == 401:
                return HTTPError(self.origin, code, "Unauthorized", {}, stream)
            stream.status = code
            return stream

        info = {"commit": {"id": self.sha}, "status": "live"}
        env = dict(PENNANT_URL=self.origin, EXPECTED_REVISION=self.sha, GITHUB_SHA=self.sha,
                   ROLLBACK_ID="dep-old", RENDER_SERVICE_ID="srv-one", RENDER_API_KEY="example")
        for action, replies, payload in [
            ("monitor", [], None),
            ("release", [response([]), response({"id": "dep-new"}, 201),
                         response({"status": "queued"}), response(info)], {"commitId": self.sha}),
            ("rollback", [response(dict(info, status="deactivated")),
                          response({"id": "dep-back"}, 202), response(info)], {"deployId": "dep-old"}),
        ]:
            with self.subTest(action=action), patch.dict(os.environ, env), patch("time.sleep"), \
                    patch("urllib.request.build_opener") as factory:
                request = factory.return_value.open
                request.side_effect = replies + [
                    response({"live": True}), response({"ready": True, "revision": self.sha}),
                    response({"error": "Sign in required."}, 401)]
                self.assertIn("anonymous access checks passed", cli("deploy", action))
                calls = [c.args[0] for c in request.call_args_list]
                self.assertEqual([c.kwargs["timeout"] for c in request.call_args_list[-3:]], [90, 12, 12])
                self.assertEqual([json.loads(r.data) for r in calls if r.data], [payload] if payload else [])
                for r in calls:
                    self.assertEqual(r.get_header("Authorization"),
                                     None if r.full_url.startswith(self.origin) else "Bearer example")

    def test_transport_errors_and_invalid_configuration(self):
        import deploy
        self.assertIsNone(deploy.NoRedirect().redirect_request(None, None, 302, "", {}, self.origin))
        with self.assertRaises(ValueError):
            deploy.probe(self.origin + "/path")
        with self.assertRaises(ValueError):
            deploy.probe(self.origin, attempts=0)
        with self.assertRaises(ValueError):
            deploy.Render("srv-test", "", self.origin)
        with patch("deploy.build_opener") as factory:
            empty = io.BytesIO()
            empty.status = 202
            factory.return_value.open.return_value = empty
            self.assertEqual(deploy.request(self.origin, expected=(202,)), {})
            failure = io.BytesIO(b"failed")
            failure.status = 500
            factory.return_value.open.return_value = failure
            with self.assertRaises(RuntimeError) as error:
                deploy.request(self.origin + "?secret")
            self.assertNotIn("secret", str(error.exception))
        with patch("deploy.request", side_effect=OSError), patch("deploy.time.sleep") as delay:
            with self.assertRaises(OSError):
                deploy.probe(self.origin, attempts=2)
            delay.assert_called_once_with(5)

    def test_unconfirmed_changes_are_never_resubmitted(self):
        saved = {"commit": {"id": self.sha}, "status": "deactivated"}
        with patch.object(self.client, "api", side_effect=[saved, {}]) as api:
            with self.assertRaisesRegex(RuntimeError, "Check Render"):
                self.client.rollback("dep-old")
            self.assertEqual(api.call_count, 2)
        with patch.object(self.client, "api", return_value=dict(saved, status="live")):
            with self.assertRaisesRegex(RuntimeError, "inactive"):
                self.client.rollback("dep-new")
            with self.assertRaisesRegex(RuntimeError, "unexpected commit"):
                self.client.wait("dep-new", "c" * 40)
        with patch("deploy.time.monotonic", side_effect=[0, 1300]), self.assertRaises(TimeoutError):
            self.client.wait("dep-new", self.sha)
        pending = [{"deploy": {"id": "dep-other", "commit": None}}]
        with patch.object(self.client, "api", side_effect=[[], {}] + [pending]*12) as api, \
                patch("deploy.time.sleep"), self.assertRaisesRegex(RuntimeError, "could not be identified"):
            self.client.release(self.sha)
        self.assertEqual(sum(len(c.args) == 2 for c in api.call_args_list), 1)

    def test_first_release_failure_does_not_attempt_rollback(self):
        receipt = {"id": "dep-new", "status": "live", "commit": {"id": self.sha}}
        with patch.object(self.client, "api", side_effect=[[], receipt, receipt]) as api, \
                patch("deploy.probe", side_effect=RuntimeError("unhealthy")), \
                self.assertRaisesRegex(RuntimeError, "unhealthy"):
            self.client.release(self.sha)
        self.assertEqual(api.call_count, 3)
