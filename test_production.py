"""Gateway and persistence checks with an isolated clock, release and user directory."""

import io
import json
import os
import secrets
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import delivery
import deploy
import production
import state_admin

ORIGIN = "https://pennant.example"
DATA = {"tenure_days": 41, "workouts": [3, 4, 3, 2, 1, 0]}


class Gateway(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.key, cls.password = secrets.token_urlsafe(32), secrets.token_urlsafe(22)
        users = {}
        for role in delivery.ROLES:
            users.update(delivery.account(role, role, cls.password))
        cls.now = 1800000000
        cls.app = production.create_app(cls.root, delivery.validate_accounts(json.dumps(users)),
                                        ORIGIN, "qa", delivery.digest(cls.key), lambda: cls.now)
        cls.app.testing = True
        cls.db = cls.app.extensions["delivery"]

    def setUp(self):
        type(self).now += delivery.FOLLOW_UP + 1
        self.client = self.app.test_client()

    def call(self, path, method="GET", **kw):
        return self.client.open(path, method=method, base_url=ORIGIN, **kw)

    def send(self, path, **kw):
        return self.call(path, "POST", headers={"Origin": ORIGIN}, **kw)

    def login(self, role="operator"):
        response = self.send("/login", data={"username": role, "password": self.password})
        self.assertEqual(response.status_code, 303)
        return response.headers["Set-Cookie"]

    def test_console_login_preserves_only_known_destinations(self):
        for view in ("command", "automation", "intelligence", "live"):
            target = "/login?view=" + view
            self.assertEqual(self.call("/" + view).location, target)
            self.assertIn('action="' + target + '"', self.call(target).get_data(as_text=True))
        credentials = dict(username="viewer", password=self.password)
        self.assertEqual(self.send("/login?view=command", data=credentials).location, "/command")
        self.send("/logout")
        self.assertEqual(self.send("/login?view=unknown", data=credentials).location, "/deployment")

    def test_public_boundary(self):
        for path in ["/", "/ops", "/strategy", "/experiments", "/model-lab", "/deployment", "/app.js"]:
            self.assertEqual(self.call(path).location, "/login")
        for path in ["/api/weeks", "/api/outcomes/2026-09-04", "/api/ops", "/api/session",
                     "/api/deployment", "/api/strategy", "/api/experiments", "/api/v1/openapi.json"]:
            self.assertEqual(self.call(path).status_code, 401)
        self.assertEqual(self.call("/readyz").json, {"ready": True, "revision": "qa"})
        self.assertEqual(self.call("/livez").json, {"live": True})
        self.assertEqual(self.send("/login", data={"setup": "1"}).status_code, 422)
        self.assertEqual(self.client.get("/login", base_url="https://elsewhere.example").status_code, 400)
        self.login()
        for path in ["/data/clean.sqlite", "/delivery.sqlite", "/.env", "/production.py", "/../README.md"]:
            self.assertEqual(self.call(path).status_code, 404)

    def test_origin_cookie_logout_and_idle_timeout(self):
        cookie = self.login()
        for part in ("__Host-pennant=", "HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
            self.assertIn(part, cookie)
        for headers in [{}, {"Origin": "https://elsewhere.example"}]:
            self.assertEqual(self.call("/api/v1/predict", "POST", json=DATA, headers=headers).status_code, 403)
        self.assertEqual(self.send("/logout").status_code, 303)
        self.assertEqual(self.call("/api/session").status_code, 401)
        self.login()
        type(self).now += delivery.IDLE - 1
        self.assertEqual(self.call("/api/deployment").status_code, 200)
        type(self).now += 1
        self.assertEqual(self.call("/api/deployment").status_code, 401)

    def test_deny_role_escalation_and_hide_activity(self):
        for role in ("viewer", "analyst"):
            self.login(role)
            self.assertEqual(self.call("/api/deployment").json["activity"], [])
            self.assertNotIn('id="record"', self.call("/deployment").text)
            for path in ("/api/ops/review", "/api/ops/retrain", "/api/v1/outcomes"):
                self.assertEqual(self.send(path, json={}).status_code, 403)
            self.assertEqual(self.send("/api/v1/predict", json=DATA).status_code, 200 if role=="analyst" else 403)
        self.login()
        self.assertTrue(self.call("/api/deployment").json["activity"])
        self.assertEqual(self.send("/api/ops/review", json={"alert": "2026-09-04/recall"}).status_code, 200)
        self.assertEqual(self.send("/api/ops/retrain", json={"day": "2026-09-04"}).status_code, 200)
        self.assertEqual(self.send("/api/v1/outcomes", json={"alert": "bad"}).status_code, 422)

    def test_scoped_token_session_binding_and_redaction(self):
        headers = {"Authorization": "Bearer " + self.key}
        self.assertEqual(self.call("/api/ops", headers=headers).status_code, 403)
        self.assertEqual(self.call("/api/v1/predict", "POST", json=DATA,
                                  headers={"Authorization":"Bearer invalid"}).status_code, 401)
        with patch.dict(self.app.config, TESTING=False), redirect_stdout(io.StringIO()) as out:
            res = self.call("/api/v1/predict?marker=private", "POST", json=DATA, headers=headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(json.loads(out.getvalue())["request_id"], res.headers["X-Request-ID"])
        for value in (self.key, "marker", "workouts", res.json["prediction_id"]):
            self.assertNotIn(value, out.getvalue())
        self.login()
        self.assertEqual(self.send("/api/v1/predict", json=DATA).json["risk_30d"], res.json["risk_30d"])
        with patch.dict(self.db.users["operator"], role="viewer"):
            self.assertEqual(self.call("/api/session").status_code, 401)

    def test_validation_and_api_schema(self):
        self.login()
        url = "/api/v1/predict"
        for args, status in [({"json":[]},400), ({"data":"x"},415), ({"json":{"large":"z"*5000}},413),
                             ({"json":dict(DATA, churn=1)},422), ({"json":dict(DATA,tenure_days=True)},422)]:
            self.assertEqual(self.send(url, **args).status_code, status)
        schema = self.call("/api/v1/openapi.json").json
        self.assertEqual(schema["openapi"], "3.1.0")
        fields = schema["paths"][url]["post"]["responses"]["200"]["content"]["application/json"]["schema"]
        self.assertEqual(set(fields["required"]), set(self.send(url, json=DATA).json))

    def test_sample_scores_are_isolated_from_outcomes_and_live_drift(self):
        self.login("viewer")
        self.assertEqual(self.send("/api/ops/simulate",json=DATA).status_code, 403)
        self.login("analyst")
        before = self.call("/api/deployment").json
        trial = self.send("/api/ops/simulate",json=DATA).json
        after = self.call("/api/deployment").json
        self.assertNotIn("prediction_id",trial)
        self.assertEqual(before["outcomes"],after["outcomes"])
        for key in ("requests","drift"):
            self.assertEqual(before["health"][key],after["health"][key])
        self.assertEqual(self.send("/api/v1/predict",json=DATA).json["risk_30d"],trial["risk_30d"])

    def test_delayed_outcome_once_and_only_once(self):
        self.login()
        result = self.send("/api/v1/predict", json=DATA).json
        path = "/api/v1/outcomes"
        body = dict(prediction_id=result["prediction_id"], churn=1)
        self.assertEqual(self.send(path, json=dict(body,churn=True)).status_code, 422)
        self.assertEqual(self.send(path, json=dict(body,prediction_id="0"*32)).status_code, 404)
        type(self).now += delivery.FOLLOW_UP - 1
        self.login()
        self.assertEqual(self.send(path, json=body).status_code, 409)
        type(self).now += 1
        self.assertEqual(self.send(path, json=body).status_code, 201)
        self.assertEqual(self.send(path, json=body).status_code, 200)
        self.assertEqual(self.send(path, json=dict(body,churn=0)).status_code, 409)
        stats = self.call("/api/deployment").json["outcomes"]
        self.assertEqual(stats["labeled"], 1)
        self.assertAlmostEqual(stats["brier"], (1-result["risk_30d"])**2)

    def test_readiness_degrades_without_shutdown(self):
        ops = self.app.extensions["operations"]
        with patch.object(ops, "checks", return_value={"Serving bundle": False}):
            self.assertEqual(self.call("/readyz").status_code, 503)
            self.assertEqual(self.call("/livez").status_code, 200)
        self.assertEqual(self.call("/readyz").status_code, 200)

    def test_rate_limit_and_absolute_timeout(self):
        for i in range(7):
            self.assertEqual(self.send("/login",data=dict(username="viewer",password="wrong")).status_code,
                             401 if i<6 else 429)
        type(self).now += 301
        self.login("viewer")
        for _ in range(delivery.LIFETIME//900 - 1):
            type(self).now += 900
            self.assertEqual(self.call("/api/weeks").status_code, 200)
        type(self).now += 900
        self.assertEqual(self.call("/api/weeks").status_code, 401)

    def test_backup_integrity_and_session_invalidation(self):
        self.login()
        result = self.send("/api/v1/predict", json=DATA).json
        with tempfile.TemporaryDirectory() as tmp:
            backup, restore = Path(tmp)/"copy", Path(tmp)/"restore"
            state_admin.transfer(self.root, backup)
            state_admin.transfer(backup, restore, restore=True)
            with closing(sqlite3.connect(restore/"delivery.sqlite")) as con:
                self.assertEqual(con.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)
                self.assertTrue(con.execute("SELECT id FROM predictions WHERE id=?",
                                            (result["prediction_id"],)).fetchone())
            with self.assertRaises(FileExistsError):
                state_admin.transfer(backup, restore, restore=True)
            (backup/"operations.sqlite").write_bytes(b"damaged")
            with self.assertRaises(ValueError):
                state_admin.transfer(backup, Path(tmp)/"damaged", restore=True)

    def test_no_production_bootstrap_or_cleartext_cloud(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            production.from_env()
        with self.assertRaises(ValueError):
            production.create_app(self.root, None, ORIGIN)
        with self.assertRaises(ValueError):
            production.create_app(self.root, self.db.users, "http://public.example")
        for raw in ("{}", '{"bob":{"role":"operator","hash":"plaintext"}}', '[]'):
            with self.assertRaises(ValueError):
                delivery.validate_accounts(raw)
        with tempfile.TemporaryDirectory() as tmp:
            preview = delivery.Store(tmp, None, "qa", "model")
            preview.setup("demo", self.password)
            again = delivery.Store(tmp, None, "qa", "model")
            self.assertEqual(again.login("demo", self.password)[1], 200)
            with self.assertRaises(ValueError):
                again.setup("other", self.password)


class Deployment(unittest.TestCase):
    def setUp(self):
        self.client = deploy.Render("srv-test", "fake", ORIGIN)
        self.old = dict(id="dep-old", commit=dict(id="a"*40), status="live")
        self.new = dict(id="dep-new", commit=dict(id="b"*40), status="live")

    def test_post_release_failure_reverts_and_still_fails(self):
        api = [[{"deploy": self.old}], self.new, self.new, self.new, dict(self.old,status="deactivated"),
               dict(id="dep-back"), dict(self.old,id="dep-back")]
        with patch.object(self.client,"api",side_effect=api) as calls, patch("deploy.probe",
                side_effect=[None, RuntimeError("unhealthy"), None]) as probe:
            with self.assertRaisesRegex(RuntimeError,"unhealthy"):
                self.client.release("b"*40)
            calls.assert_any_call("/deploys", {"commitId": "b"*40})
            calls.assert_any_call("/rollback", {"deployId":"dep-old"})
            probe.assert_called_with(ORIGIN, "a"*40)

    def test_queued_request_not_reposted_and_monitor_catches_wrong_revision(self):
        api = [[], {}, [{"deploy": self.new}], self.new]
        with patch.object(self.client,"api",side_effect=api) as calls, patch("deploy.probe"), patch("deploy.time.sleep"):
            self.client.release("b"*40)
            self.assertEqual(len([c for c in calls.call_args_list if len(c.args)==2]), 1)
        with patch("deploy.request", side_effect=[{"live":True},{"ready":True,"revision":"old"},
                                                 {"error":"Sign in required."}]), self.assertRaises(RuntimeError):
            deploy.probe(ORIGIN,"expected",1)

    def test_rejects_ambiguous_targets_and_build_failures(self):
        with self.assertRaises(ValueError):
            self.client.rollback("../wrong")
        with self.assertRaises(ValueError):
            self.client.release("main")
        with patch.object(self.client, "api", return_value={"status":"build_failed"}), self.assertRaises(RuntimeError):
            self.client.wait("dep-id","b"*40)
        with patch.object(self.client,"recent",return_value=[dict(status="queued")]), self.assertRaises(RuntimeError):
            self.client.release("b"*40)
