"""Phase 17. Analytical identities, historical isolation and authenticated workflows."""

import csv
import io
import json
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

import delivery
import intelligence
import production
from mlops import InvalidInput
from stream import Conflict

ORIGIN = "https://pennant.example"


class IntelligenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.password = secrets.token_urlsafe(26)
        accounts = {}
        for role in delivery.ROLES:
            accounts.update(delivery.account(role, role, cls.password))
        cls.now = 1800000000
        cls.app = production.create_app(
            tmp.name, delivery.validate_accounts(json.dumps(accounts)), ORIGIN, clock=lambda: cls.now
        )
        cls.app.testing = True
        cls.engine = cls.app.extensions["intelligence"]
        cls.live = cls.app.extensions["live"]

    def setUp(self):
        self.client = self.app.test_client()

    def post(self, path, data):
        return self.client.post(
            "/api/intelligence/" + path, base_url=ORIGIN, headers={"Origin": ORIGIN}, json=data
        )

    def get(self, path=""):
        return self.client.get("/api/intelligence" + path, base_url=ORIGIN)

    def login(self, role):
        response = self.client.post(
            "/login",
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
            data=dict(username=role, password=self.password),
        )
        self.assertEqual(response.status_code, 303)

    def test_two_renewals_by_hand(self):
        s = dict(self.engine.defaults, monthly=20, margin=50, effect=50, horizon=2, cost=1, discount=0)
        x = dict(id=1, p=0.25, plan="monthly", recent=1, change=-2, tenure=45)
        rows = intelligence.assess([x], s)
        r = rows[0]
        self.assertEqual(r["exposure"], 5)
        self.assertEqual(r["clv"], 13.125)
        self.assertEqual(r["increment"], 1.1875)
        self.assertAlmostEqual(r["break_even"], 1 / 4.375)
        self.assertEqual(r["action"], "Schedule check-in")
        self.assertEqual(
            intelligence.forecast(rows, s),
            [dict(month=1, baseline=15, planned=17.5), dict(month=2, baseline=11.25, planned=13.125)],
        )

    def test_all_snapshots_reconcile(self):
        for day in self.engine.days:
            r = self.engine.analyze(dict(day=day))
            a = r["stats"]
            self.assertAlmostEqual(a["exposure"] + r["curve"][0]["baseline"], a["recurring"])
            self.assertLessEqual(a["band"][0], a["band"][1])
            self.assertEqual(a["contacts"], 25)
            self.assertEqual(a["actual"], sum(self.engine.labels[day].values()))
            for group in r["groups"].values():
                for k, field in [
                    ("selected", "contacts"),
                    ("n", "n"),
                    ("hits", "hits"),
                    ("positives", "actual"),
                ]:
                    self.assertEqual(sum(row[k] for row in group["groups"]), a[field])
            for i, point in enumerate(r["curve"]):
                self.assertGreaterEqual(point["planned"], point["baseline"])
                self.assertLessEqual(point["planned"], r["curve"][max(0, i - 1)]["planned"])
        self.assertEqual((a["n"], a["hits"], a["actual"]), (57, 7, 9))
        self.assertAlmostEqual(a["exposure"], 312.884347, places=5)
        self.assertAlmostEqual(a["net"], 21.85, places=2)

    def test_no_outcome_leakage(self):
        for day in self.engine.days:
            original = self.engine.analyze(dict(day=day))
            labels = self.engine.labels[day]
            try:
                self.engine.labels[day] = {i: 1 - y for i, y in labels.items()}
                alt = self.engine.analyze(dict(day=day))
            finally:
                self.engine.labels[day] = labels
            for name in ("curve", "sensitivity", "rows", "segments"):
                self.assertEqual(original[name], alt[name])
            self.assertNotEqual(original["stats"]["actual"], alt["stats"]["actual"])

    def test_degenerate_cases(self):
        for params in [
            {"effect": 0},
            {"capacity": 0},
            {"margin": 0},
            {"cost": 100, "horizon": 1},
            {"monthly": 0, "annual": 0},
        ]:
            r = self.engine.analyze(params)
            self.assertEqual(r["stats"]["contacts"], 0)
            self.assertIsNone(r["stats"]["roi"])
            self.assertTrue(all(v["planned"] == v["baseline"] for v in r["curve"]))
        r = self.engine.analyze(dict(plan="annual", stress=100, cost=0, capacity=100))
        self.assertIsNone(r["groups"]["plan"]["gap"])
        self.assertTrue(all(0 <= v["risk"] <= 1 for v in r["rows"]))
        group = intelligence.audit([r["rows"][0]], {r["rows"][0]["id"]: 0}, "plan")["groups"][0]
        self.assertTrue(group["limited"])
        self.assertIsNone(group["recall"])

    def test_local_questions(self):
        ask = self.engine.assistant.ask
        for q, intent in [
            ("Who should we contact?", "contacts"),
            ("Compare CLV by plan", "value"),
            ("Which region has the most revenue at risk?", "exposure"),
            ("How many churned in London?", "churn"),
            ("What if we contact 10?", "return"),
            ("fairness by channel", "audit"),
            ("model performance", "reliability"),
        ]:
            self.assertEqual(ask(q, {})["intent"], intent)
        self.assertTrue(all("CLV" in v for v in ask("Compare CLV by plan", {})["facts"]))
        self.assertEqual(ask("How many churned in London?", {})["n"], 14)
        s = ask("What if we contact 10 for a 20% reduction on September 18?", {})["scenario"]
        self.assertEqual((s["day"], s["effect"], s["capacity"]), ("2026-09-18", 20, 10))
        for q in [
            "churn by age",
            "stock price",
            "weather",
            "profit in 2027",
            "delete all customers",
            "revenue in October",
            "what if we contact 10.5",
            "contact -5",
            "churn by country",
            "churn in Paris",
            "retention for Tokyo",
            "what if -20% reduction",
        ]:
            self.assertFalse(ask(q, {})["supported"], q)

    def test_bad_inputs_and_access(self):
        self.assertEqual(self.get().status_code, 401)
        self.assertEqual(self.post("analysis", {}).status_code, 401)
        self.login("viewer")
        self.assertEqual(
            self.client.post("/api/intelligence/analysis", base_url=ORIGIN, json={}).status_code, 403
        )
        self.assertEqual(self.post("review", {}).status_code, 403)
        for bad in [
            [],
            dict(day="2026-09-02"),
            dict(label=1),
            dict(cost=True),
            dict(horizon=0),
            dict(effect=101),
            dict(margin=2.5),
            dict(region="missing"),
        ]:
            self.assertEqual(self.post("analysis", bad).status_code, 422)
        self.assertEqual(self.post("ask", dict(question="x" * 251, scenario={})).status_code, 422)
        self.assertEqual(self.post("export", dict(format="sql", scenario={})).status_code, 422)
        self.client = self.app.test_client()
        self.login("analyst")
        self.assertEqual(self.post("review", {}).status_code, 403)

    def test_exports_and_review(self):
        self.login("operator")
        r = self.post("analysis", {}).json
        decision = dict(scenario={}, id=r["id"], disposition="Reviewed", rationale="Review small groups")
        self.assertEqual(self.post("review", dict(decision, scenario=dict(effect=20))).status_code, 409)
        self.assertEqual(self.post("review", decision).status_code, 201)
        self.assertEqual(self.post("review", decision).status_code, 409)
        self.assertEqual(self.post("analysis", {}).json["review"]["reviewer"], "operator")
        data = self.post("export", dict(format="csv", scenario={})).text
        records = list(csv.DictReader(io.StringIO(data)))
        self.assertEqual(len(records), 57)
        self.assertEqual(sum(r["selected"] == "True" for r in records), 25)
        html = self.post("export", dict(format="html", scenario={})).text
        self.assertIn(r["id"], html)
        self.assertIn("£312.88", html)
        self.assertNotIn("Review small groups", html)

    def test_concurrent_decision(self):
        e = self.engine
        case = e.analyze(dict(capacity=11))

        def submit(_):
            try:
                e.decide(
                    dict(
                        scenario=case["scenario"],
                        id=case["id"],
                        disposition="Needs investigation",
                        rationale="Verify activity",
                    ),
                    "operator",
                )
                return True
            except Conflict:
                return False

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(submit, range(4))), 1)

    def test_weekly_idempotency_rollover_and_integrity(self):
        self.login("viewer")
        e = self.engine
        period = self.get().json["archives"][0]
        body = e.archive(period)
        self.assertNotIn("rows", body)
        self.assertNotIn("subscriber_id", json.dumps(body))
        self.assertIn("Live operations", self.get("/weekly/" + period).text)
        type(self).now += 604800
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(e.weekly, [self.live] * 4))
        self.login("viewer")
        periods = self.get().json["archives"]
        self.assertEqual(periods[1:], [period])
        self.assertEqual(e.archive(period), body)
        with e.store.db() as db:
            db.execute("UPDATE business_reports SET body=? WHERE period=?", ("{}", period))
        with self.assertRaises(InvalidInput):
            e.archive(period)
