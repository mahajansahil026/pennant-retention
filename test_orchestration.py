"""Campaign state, isolation, concurrent commands and feedback safety."""

import copy
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from unittest.mock import patch

import delivery
import orchestration as flow
import production
from mlops import InvalidInput
from stream import Conflict


class OrchestrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.origin = "https://command.example"
        cls.password = secrets.token_urlsafe(27)
        roles = {}
        for role in delivery.ROLES:
            roles.update(delivery.account(role, role, cls.password))
        cls.app = production.create_app(root.name, roles, cls.origin)
        cls.app.testing = True
        cls.key = cls.app.extensions["automation"].report({})["id"]

    def setUp(self):
        self.now = 1800000000
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine = copy.copy(self.app.extensions["automation"])
        self.engine.store = delivery.Store(tmp.name, {}, "test", self.engine.release, lambda: self.now)
        import automation

        with self.engine.store.db() as db:
            db.executescript(automation.SCHEMA)
        self.center = flow.CommandCenter(self.engine)
        self.policy("submit", 0, "planner")
        self.policy("approve", 1)
        self.members = list(self.center.example)[:8]
        self.seq = 0

    def policy(self, action, seq, name="reviewer"):
        result, status = self.engine.transition(
            dict(id=self.key, seq=seq, action=action, note="Trial approval", settings={}),
            dict(role="operator", name=name),
        )
        self.assertEqual(status, 201)

    def message(self, op, data=None):
        return dict(
            token=secrets.token_hex(16),
            policy=self.key,
            approval=2,
            revision=self.seq,
            operation=op,
            data=data or {},
        )

    def run_action(self, op, data=None):
        r = self.center.command(self.message(op, data), "runner")
        self.seq = r["revision"]

    def consent(self, i, allow=True, days=90):
        self.run_action(
            "consent", dict(member=self.members[i], allowed=allow, days=days, reference="study-19")
        )

    def test_concurrent_idempotence(self):
        req = self.message("create")
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda _: self.center.command(req, "runner"), range(4)))
        self.assertEqual(sum(r["duplicate"] for r in replies), 3)
        self.assertEqual(self.center.overview()["revision"], 1)
        with self.assertRaises(Conflict):
            self.center.command(dict(req, operation="advance"), "runner")
        with self.assertRaises(Conflict):
            self.center.command(req, "other")
        with self.assertRaises(Conflict):
            self.run_action("advance")

    def test_permission_expiration_recheck_and_frequency(self):
        self.run_action("create")
        with self.assertRaises(Conflict):
            self.run_action("advance")
        self.consent(0, days=1)
        self.consent(1)
        self.consent(2)
        self.consent(1, False)
        self.now += flow.DAY
        self.run_action("advance")
        data = self.center.export(2, "reviewer")
        self.assertEqual([r["id"] for r in data["campaign"]["rows"]], [self.members[2]])
        self.assertNotIn("seed", data["campaign"])
        self.now += flow.WINDOW
        self.run_action("feedback", dict(results={self.members[2]: 1}))
        self.consent(2)
        with self.assertRaises(Conflict):
            self.run_action("advance")
        self.assertEqual(self.center.overview()["summary"]["permission"]["Expired"], 1)

    def test_maturity_atomic_feedback_and_resume(self):
        self.run_action("create", dict(batch=2))
        for i in range(4):
            self.consent(i)
        self.run_action("schedule", dict(automatic=True))
        self.run_action("advance")
        first = dict(results={self.members[0]: 1})
        self.now += flow.WINDOW - 1
        with self.assertRaises(Conflict):
            self.run_action("feedback", first)
        self.now += 1
        with self.assertRaises(Conflict):
            self.run_action("feedback", dict(results={self.members[0]: 1, self.members[3]: 0}))
        self.run_action("feedback", first)
        self.assertEqual(self.center.overview()["summary"]["waves"], [])
        with self.assertRaises(Conflict):
            self.run_action("advance")
        self.consent(2, False)
        self.run_action("feedback", dict(results={self.members[1]: 0}))
        result = self.center.export(2, "reviewer")["campaign"]
        self.assertEqual([r["id"] for r in result["rows"]], [self.members[i] for i in (0, 1, 3)])
        self.assertEqual(len(result["waves"]), 1)
        self.assertEqual(result["rows"][-1]["due"], self.now + flow.WINDOW)
        with self.assertRaises(Conflict):
            self.run_action("feedback", first)

    def test_policy_pause_retire_and_reapproval(self):
        self.run_action("create")
        self.consent(0)
        self.policy("pause", 2)
        with self.assertRaises(Conflict):
            self.run_action("advance")
        self.policy("resume", 3)
        self.run_action("pause", dict(note="Hold for review"))
        with self.assertRaises(Conflict):
            self.run_action("advance")
        self.run_action("resume", dict(note="Review finished"))
        self.policy("retire", 4)
        with self.assertRaises(Conflict):
            self.run_action("advance")
        self.policy("submit", 5, "planner")
        self.policy("approve", 6)
        with self.assertRaises(Conflict):
            self.run_action("advance")
        self.assertEqual(self.center.overview()["revision"], 0)
        self.assertEqual(self.center.export(2, "runner")["revision"], 4)

    def test_rehearsal_determinism_and_anomaly(self):
        body = dict(config={}, shock=True, query="")
        demo = self.center.demo(body)
        self.assertEqual(demo, self.center.demo(body))
        self.assertTrue(demo["summary"]["blocked"])
        self.assertEqual(demo["summary"]["waves"][-1]["groups"][0]["segment"], "Inactive")
        self.assertEqual(len(demo["summary"]["waves"]), 3)
        self.assertEqual(self.center.overview()["events"], [])
        normal = self.center.demo(dict(body, shock=False))
        self.assertFalse(normal["summary"]["blocked"])
        self.assertEqual(normal["summary"]["assigned"], 1089)
        self.assertEqual(normal["summary"]["waves"][:2], demo["summary"]["waves"][:2])
        self.assertNotEqual(normal["summary"]["waves"][2], demo["summary"]["waves"][2])
        self.assertEqual(self.center.demo(dict(body, config=dict(budget=0)))["summary"]["assigned"], 0)

    def test_retirement_cannot_orphan_pending_feedback(self):
        self.run_action("create")
        self.consent(0)
        self.run_action("advance")
        self.policy("pause", 2)
        self.run_action("close", dict(note="End assignments"))
        with self.assertRaisesRegex(Conflict, "feedback"):
            self.policy("retire", 3)
        self.assertFalse(self.center.overview()["source"]["active"])
        self.now += flow.WINDOW
        self.run_action("feedback", dict(results={self.members[0]: 1}))
        self.policy("retire", 3)
        self.assertIsNone(self.center.overview()["source"])
        self.assertEqual(self.center.export(2, "runner")["campaign"]["waves"][0]["retained"], 1)

    def test_retirement_preserves_investigation_until_review(self):
        self.run_action("create")
        state, self.now = flow.run_demo(self.center.example, {}, True)
        body = flow.encode(state)
        with self.engine.store.db() as db:
            db.execute("UPDATE campaigns SET body=?,checksum=?", (body, delivery.digest(body)))
        with self.assertRaisesRegex(Conflict, "investigation"):
            self.policy("retire", 2)
        self.run_action("review", dict(note="Results reviewed"))
        self.policy("retire", 2)
        self.assertIsNone(self.center.overview()["source"])

    def test_model_feedback_direction(self):
        state = flow.create({}, "demo")
        p = dict(segment="Inactive", arm=1, p0=0.5, p1=0.7, cost=3, value=80)
        self.assertEqual(flow.choose(p, flow.posterior(state), 20)[0], 0.9)
        state["rows"] = [
            dict(wave=1, segment="Inactive", arm=1, sent=i % 2 == 0, retained=i % 2) for i in range(40)
        ]
        self.assertEqual(flow.choose(p, flow.posterior(state), 20)[0], 0.9)
        state["waves"] = [{}]
        self.assertEqual(flow.choose(p, flow.posterior(state), 20)[0], 0.1)
        self.assertEqual(flow.choose(dict(p, arm=2), flow.posterior(state), 20)[0], 0.9)

    def test_rehearsal_budget_permission_and_investigation_grid(self):
        profiles = self.center.example
        batches = (1, 15, 29, 30, 31, 100, 150, 299, 300)
        budgets = (0, 1, 2, 3, 11, 100, 255, 3500, 600000)
        for batch, budget, explore, shock in product(batches, budgets, (10, 20, 45, 80), (False, True)):
            config = dict(batch=batch, budget=budget, explore=explore)
            with self.subTest(config=config, shock=shock):
                state, now = flow.run_demo(profiles, config, shock)
                rows, waves = state["rows"], state["waves"]
                summary = flow.summarize(state, profiles, now)
                self.assertEqual(len({r["id"] for r in rows}), len(rows))
                self.assertEqual(sum(summary["pools"].values()) + len(rows), len(profiles))
                self.assertLessEqual(len(rows), 8 * batch)
                cost = sum(profiles[r["id"]]["cost"] for r in rows if r["sent"])
                self.assertLessEqual(cost, budget)
                self.assertEqual(summary["available"], budget - cost)
                self.assertFalse(any(w["alert"] for w in waves[:-1]))
                self.assertEqual(sum(w["n"] for w in waves), len(rows))
                for r in rows:
                    grant = state["grants"][r["id"]]
                    self.assertTrue(grant["allowed"] and grant["start"] <= r["assigned"] < grant["until"])
                    self.assertEqual(r["recorded"], r["assigned"] + 30 * 86400)
                    self.assertIn(r["probability"], (explore / 200, 1 - explore / 200))
                for w in waves:
                    self.assertEqual(w["alert"], w["n"] >= 30 and w["z"] >= 3)
                    self.assertAlmostEqual(w["loss"], w["expected"] - w["retained"])
                    # Independently sum weighted residuals, then subtract realized spend.
                    value = 0
                    for r in rows:
                        if r["wave"] == w["number"]:
                            p = r["probability"]
                            weight = 1 if r["sent"] else -p / (1 - p)
                            value += (r["retained"] - r["baseline"]) * weight * profiles[r["id"]]["value"]
                    self.assertAlmostEqual(w["net"], value - w["spent"])

    def test_alert_and_gate(self):
        state, now = flow.run_demo(self.center.example, {}, True)
        with self.assertRaises(Conflict):
            flow.dispatch(state, self.center.example, now)
        state, _ = self.center.apply(
            state, self.center.example, "review", dict(note="Verified test shock"), now, "reviewer"
        )
        self.assertFalse(flow.unresolved(state))
        self.assertGreater(flow.dispatch(state, self.center.example, now), 0)
        self.assertTrue(all(r["consent_until"] > r["assigned"] for r in state["rows"]))

    def test_integrity_validation_and_closed(self):
        for config in [dict(explore=0), dict(batch=True), dict(budget=-5), dict(arm=1)]:
            with self.assertRaises(InvalidInput):
                self.run_action("create", config)
        self.run_action("create")
        self.run_action("close", dict(note="Finished test"))
        with self.assertRaises(Conflict):
            self.run_action("advance")
        with self.engine.store.db() as db:
            db.execute("UPDATE campaigns SET body='{}'")
        with self.assertRaises(Conflict):
            self.center.export(2, "runner")

    def test_failed_job_rolls_back_and_retries(self):
        self.run_action("create")
        self.consent(0)
        req = self.message("advance")
        with patch.object(self.center.store, "event", side_effect=RuntimeError("test storage failure")):
            with self.assertRaises(RuntimeError):
                self.center.command(req, "runner")
        saved = self.center.overview()
        self.assertEqual((saved["revision"], saved["summary"]["assigned"]), (2, 0))
        accepted = self.center.command(req, "runner")
        self.assertEqual(accepted, dict(revision=3, duplicate=False))
        self.assertTrue(self.center.command(req, "runner")["duplicate"])
        self.assertEqual(len(self.center.export(2, "runner")["campaign"]["rows"]), 1)

    def test_net_by_hand_and_bounded_ledger(self):
        # Contacted retention contributes (1 - .5)*£10 - £1.
        # Control retention contributes (1 - (.5 + .5/.5))*£10.
        state = flow.create({}, "demo")
        state["rows"] = [
            dict(
                id=str(i),
                wave=1,
                spent=i,
                retained=None,
                segment="Inactive",
                due=self.now,
                probability=0.5,
                baseline=0.5,
                expected=0.5,
                sent=bool(i),
            )
            for i in (0, 1)
        ]
        self.assertTrue(
            flow.accept(state, {"0": 1, "1": 1}, {"0": {"value": 10}, "1": {"value": 10}}, self.now)
        )
        self.assertEqual(state["waves"][0]["net"], -1)
        one = self.center.demo(dict(config={}, query="", shock=False, offset=0, group="assigned"))
        two = self.center.demo(dict(config={}, query="", shock=False, offset=15, group="assigned"))
        self.assertEqual(one["total"], 1089)
        self.assertFalse({r["member"] for r in one["members"]} & {r["member"] for r in two["members"]})
        with self.assertRaises(InvalidInput):
            self.center.overview(offset=-1)

    def test_pause_blocks_automatic_progression(self):
        self.run_action("create", dict(batch=1))
        self.consent(0)
        self.consent(1)
        self.run_action("schedule", dict(automatic=True))
        self.run_action("advance")
        self.now += flow.WINDOW
        self.policy("pause", 2)
        self.run_action("feedback", dict(results={self.members[0]: 1}))
        self.assertEqual(self.center.overview()["summary"]["assigned"], 1)
        self.policy("resume", 3)
        self.run_action("advance")
        self.assertEqual(self.center.overview()["summary"]["assigned"], 2)

    def test_gateway(self):
        kw = dict(base_url=self.origin, headers={"Origin": self.origin})
        c = self.app.test_client()
        self.assertEqual(c.get("/api/command", **kw).status_code, 401)
        for role in delivery.ROLES:
            c = self.app.test_client()
            self.assertEqual(
                c.post("/login", data=dict(username=role, password=self.password), **kw).status_code, 303
            )
            self.assertEqual(c.get("/api/command", **kw).status_code, 200)
            self.assertEqual(
                c.post(
                    "/api/command/rehearsal", json=dict(config={}, shock=False, query=""), **kw
                ).status_code,
                200,
            )
            self.assertEqual(
                c.post("/api/command/change", json=self.message("create"), **kw).status_code,
                409 if role == "operator" else 403,
            )
            self.assertEqual(
                c.get("/api/command/audit/2", **kw).status_code, 422 if role == "operator" else 403
            )
            self.assertEqual(c.post("/api/command/change", json={}, base_url=self.origin).status_code, 403)


    def test_invalid_commands_leave_audit_and_campaign_unchanged(self):
        with self.assertRaises(InvalidInput):
            self.center.command({}, "runner")
        with self.assertRaises(InvalidInput):
            self.run_action("create", {"amount": float("nan")})
        with self.assertRaises(Conflict):
            self.run_action("advance")
        with self.assertRaises(Conflict):
            flow.features(self.engine, [("E00000", flow.ARM[1])], {})
        self.run_action("create")
        note = {"note": "Review campaign"}
        grant = dict(member=self.members[0], allowed=True, days=1, reference="study-19")
        for action, payload, error in [
            ("create", {}, Conflict), ("pause", ["bad"], InvalidInput),
            ("consent", dict(grant, days=0), InvalidInput),
            ("consent", dict(grant, reference=" "), InvalidInput),
            ("feedback", {"results": {}}, InvalidInput),
            ("feedback", {"results": {self.members[0]: True}}, InvalidInput),
            ("review", note, Conflict), ("resume", note, Conflict),
            ("close", {"note": "no"}, InvalidInput), ("other", {}, InvalidInput)
        ]:
            with self.subTest(action=action), self.assertRaises(error):
                self.run_action(action, payload)
        self.assertEqual(len(self.center.export(2, "runner")["events"]), 1)
        with patch.object(self.center, "audit", return_value=[]), self.assertRaises(Conflict):
            self.center.export(2, "runner")
        self.run_action("close", note)
        with self.assertRaises(Conflict):
            self.consent(0)
        self.consent(0, False)

    def test_rehearsal_search_and_validation(self):
        for body in [{}, dict(config={}, shock=False, query="!invalid")]:
            with self.assertRaises(InvalidInput):
                self.center.demo(body)
        self.assertEqual(self.center.demo(dict(config={}, shock=False, query="E99999"))["members"], [])
