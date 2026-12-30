"""Phase 18 • independent decision, evidence, lifecycle and isolation checks."""

import copy
import csv
import io
import json
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import numpy as np

import automation
import delivery
import production
import stream
from mlops import InvalidInput
from stream import Conflict

ORIGIN = "https://decisions.example"


class DecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.password = secrets.token_urlsafe(30)
        accounts = {}
        for name in [*delivery.ROLES, "second"]:
            accounts.update(delivery.account(name, "operator" if name == "second" else name, cls.password))
        cls.token = secrets.token_urlsafe(32)
        cls.app = production.create_app(
            folder.name,
            delivery.validate_accounts(json.dumps(accounts)),
            ORIGIN,
            token_hash=delivery.digest(cls.token),
        )
        cls.app.testing = True
        cls.engine = cls.app.extensions["automation"]
        cls.key = cls.engine.report({})["id"]

    def setUp(self):
        self.now = 1800000000
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.demo = copy.copy(self.engine)
        self.demo.store = delivery.Store(tmp.name, {}, "qa", self.engine.live.base, lambda: self.now)
        self.demo.live = stream.Stream(self.demo.store, self.app.extensions["operations"])
        with self.demo.store.db() as db:
            db.executescript(automation.SCHEMA)

    def client(self, role):
        c = self.app.test_client()
        r = c.post(
            "/login",
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
            data=dict(username=role, password=self.password),
        )
        self.assertEqual(r.status_code, 303)
        return c

    def post(self, c, route, body):
        return c.post("/api/automation/" + route, base_url=ORIGIN, headers={"Origin": ORIGIN}, json=body)

    def decision(self, action, seq):
        return dict(id=self.key, settings={}, action=action, note="Verify members", seq=seq)

    def move(self, action, seq, actor="operator"):
        return self.demo.transition(self.decision(action, seq), dict(name=actor, role="operator"))[1]

    def test_hand_calculated_correction(self):
        data = automation.trial.Trial(
            np.array(["a", "b", "c"]), np.zeros((3, 7)), np.array([1, 0, 2]), np.array([0, 2, 7])
        )
        p = np.array([[0.5, 0.75, 0.6]] * 3)
        metrics, values = automation.evaluate(
            data, p, np.array([1, 1, 0]), dict(automation.DEFAULT, value=10, restart=2)
        )
        # Treatment gets +3(1-.75), control gets -3(0-.5), unselected contributes zero.
        np.testing.assert_allclose(values, [8, 15.5, 0])
        self.assertEqual(metrics["net"]["estimate"], 23.5)
        self.assertEqual(metrics["forecast"], 1)
        self.assertEqual(metrics["matched"], 1)
        self.assertEqual(metrics["controls"], 1)

    def test_allocation_and_cost(self):
        p = np.array([[0.5, 0.7, 0.8], [0.4, 0.6, 0.7], [0.4, 0.3, 0.2]])
        se = np.array([[0, 0.25], [0, 0.25], [0, 0]])
        ids = np.array(["B", "A", "C"])
        s = dict(automation.DEFAULT, capacity=1, value=100, restart=0, checkin=0)
        picks = automation.allocate(p, se, np.array([0.8, 0.2, 0.9]), ids, s)[0]
        self.assertEqual(picks.tolist(), [1, 0, 0])
        s.update(caution=0, capacity=3)
        picks = automation.allocate(p, se, np.ones(3), ids, s)[0]
        self.assertEqual(picks.tolist(), [2, 2, 0])
        for scenario in [dict(capacity=0), dict(value=0), dict(checkin=100, restart=100, value=1)]:
            r = self.demo.report(scenario)
            self.assertEqual(r["current"]["contacts"], 0)
            self.assertEqual(r["current"]["net"]["estimate"], 0)
            self.assertTrue(r["blocks"])

    def test_independent_evaluation(self):
        info, original = self.demo.calculate({})
        self.demo.test = replace(
            self.demo.test, arm=(self.demo.test.arm + 1) % 3, cancelled_day=self.demo.test.retained
        )
        alt, updated = self.demo.calculate({})
        self.assertEqual(info["id"], alt["id"])
        for a, b in zip(original, updated, strict=True):
            np.testing.assert_array_equal(a, b)
        self.assertNotEqual(alt["current"]["net"], info["current"]["net"])
        self.assertEqual(info["current"]["forecast"], alt["current"]["forecast"])

    def test_reproducible_policy_and_trial(self):
        report = self.demo.report({})
        self.assertEqual(report, self.demo.report(report["settings"]))
        self.assertEqual([r["size"] for r in report["stages"]], [6000, 9000, 12000])
        self.assertEqual([r["n"] for r in report["trial"]], [2000] * 3)
        self.assertFalse(report["blocks"])
        self.assertAlmostEqual(
            sum(r["net"]["estimate"] for r in report["support"]), report["current"]["net"]["estimate"]
        )
        for field in ("matched", "controls"):
            self.assertEqual(sum(r[field] for r in report["support"]), report["current"][field])
        self.assertEqual(report["current"]["counts"], [4500, 1049, 451])
        self.assertAlmostEqual(report["current"]["net"]["estimate"], 9869.56, places=2)
        self.assertEqual(report["stages"][-1]["changed"], 176)
        for point in report["curve"]:
            self.assertLessEqual(point["contacts"], point["cap"])
            self.assertLessEqual(point["lower"], point["estimate"])
            self.assertGreaterEqual(point["upper"], point["estimate"])
        self.assertLess(report["difference"]["lower"], 0)
        self.assertGreater(report["difference"]["upper"], 0)

    def test_inputs_and_choices(self):
        for invalid in [
            {"capacity": 10000},
            {"capacity": False},
            {"mode": "ignore"},
            {"caution": 0.5},
            {"labels": []},
            [],
        ]:
            with self.assertRaises(InvalidInput):
                self.demo.report(invalid)
        r = self.demo.choices({}, search="e00825")
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["rows"][0]["driver"], "Inactivity")
        self.assertEqual(r["rows"][0]["history"][-1], r["rows"][0]["action"])
        self.assertEqual(len(r["rows"][0]["history"]), 3)
        for group, count in (("hold", 4500), ("restart", 1049), ("checkin", 451)):
            page = self.demo.choices({}, group=group)
            self.assertEqual(page["total"], count)
            for row in page["rows"]:
                self.assertNotIn("assignment", row)
                self.assertNotIn("retained", row)
        with self.assertRaises(InvalidInput):
            self.demo.choices({}, page=True)

    def test_gateway_boundaries(self):
        c = self.app.test_client()
        for path, expected in (
            ("/automation", 303),
            ("/api/automation", 401),
            ("/api/automation/queue/" + self.key, 401),
        ):
            self.assertEqual(c.get(path, base_url=ORIGIN).status_code, expected)
        self.assertEqual(
            c.get(
                "/api/automation", base_url=ORIGIN, headers={"Authorization": "Bearer " + self.token}
            ).status_code,
            403,
        )
        c = self.client("viewer")
        self.assertEqual(c.post("/api/automation/report", json={}, base_url=ORIGIN).status_code, 403)
        self.assertEqual(self.post(c, "report", {}).status_code, 200)
        self.assertEqual(self.post(c, "transition", self.decision("submit", 0)).status_code, 403)
        self.assertEqual(self.post(c, "rehearsal", {}).status_code, 403)
        self.assertEqual(self.post(c, "choices", dict(settings={})).status_code, 422)
        self.assertEqual(c.get("/api/automation/queue/" + self.key, base_url=ORIGIN).status_code, 403)

    def test_dual_approval_api(self):
        planner, op = self.client("analyst"), self.client("operator")
        self.assertEqual(self.post(planner, "transition", self.decision("submit", 0)).status_code, 201)
        self.assertEqual(self.post(planner, "transition", self.decision("approve", 1)).status_code, 403)
        self.assertEqual(
            self.post(
                op, "transition", dict(self.decision("approve", 1), settings=dict(value=90))
            ).status_code,
            409,
        )
        self.assertEqual(self.post(op, "transition", self.decision("approve", 1)).status_code, 201)
        url = "/api/automation/queue/" + self.key
        csv_rows = list(csv.DictReader(io.StringIO(op.get(url, base_url=ORIGIN).text)))
        self.assertEqual(len(set(r["synthetic_member"] for r in csv_rows)), 1500)
        self.assertTrue(all(r["source"] == "simulation" for r in csv_rows))
        self.assertEqual(self.post(op, "transition", self.decision("pause", 2)).status_code, 201)
        self.assertEqual(op.get(url, base_url=ORIGIN).status_code, 409)
        self.assertEqual(self.post(op, "transition", self.decision("resume", 3)).status_code, 201)
        self.assertEqual(self.post(op, "transition", self.decision("retire", 4)).status_code, 201)
        self.assertEqual(op.get(url, base_url=ORIGIN).status_code, 409)

    def test_approval_race_and_integrity(self):
        def submit(_):
            try:
                return self.move("submit", 0)
            except Conflict:
                return 409

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sorted(pool.map(submit, range(4))), [201, 409, 409, 409])
        self.assertEqual(self.move("approve", 1), 403)
        self.assertEqual(self.move("approve", 1, "second"), 201)
        with self.demo.store.db() as db:
            db.execute("UPDATE policy_queue SET body='[]'")
        with self.assertRaises(Conflict):
            self.demo.export(self.key)
        self.move("pause", 2)
        with self.assertRaises(Conflict):
            self.move("resume", 3)
        self.assertEqual(self.demo.status()["seq"], 3)
        self.assertEqual(self.move("retire", 3), 201)

    def test_block_reject_withdraw_and_rehearsal(self):
        s = dict(capacity=1)
        with self.assertRaises(Conflict):
            self.demo.transition(
                dict(self.decision("submit", 0), settings=s, id=self.demo.report(s)["id"]),
                dict(name="op", role="operator"),
            )
        self.assertEqual(self.move("submit", 0), 201)
        self.assertEqual(self.move("withdraw", 1, "second"), 403)
        self.assertEqual(self.move("withdraw", 1), 201)
        self.assertEqual(self.move("submit", 2), 201)
        self.assertEqual(self.move("reject", 3, "second"), 201)
        history = self.demo.status()["history"]
        rehearsal = self.demo.rehearse({})
        self.assertEqual([r["available"] for r in rehearsal["steps"]], [0, 1500, 0, 1500, 0])
        self.assertEqual(history, self.demo.status()["history"])

    def test_monitor_retraining_real_worker_path(self):
        live = self.demo.live
        live.control("tick")
        self.assertEqual(self.demo.monitor()["status"], "Waiting for labels")
        for i in range(80):
            live.ingest(
                dict(
                    type="snapshot",
                    subject=f"mem{i}",
                    event_id=f"snap{i}",
                    observed_at=self.now,
                    tenure_days=41,
                    workouts=[2, 2, 2, 2, 3, i % 3],
                )
            )
        self.now += delivery.FOLLOW_UP
        for i in range(80):
            live.ingest(
                dict(
                    type="cancelled" if i % 4 == 0 else "active",
                    subject=f"mem{i}",
                    event_id=f"out{i}",
                    observed_at=self.now,
                )
            )
        live.control("tick")
        m = self.demo.monitor()
        self.assertEqual(m["status"], "Shadow review")
        self.assertEqual(m["gates"][0]["actual"], 80)
        self.assertEqual(m["champion"], live.base)
        self.assertEqual(self.demo.report({})["id"], self.key)


    def test_rehearsal_checks_and_action_boundaries(self):
        from unittest.mock import patch
        with self.assertRaises(InvalidInput):
            self.demo.transition({}, {})
        with self.assertRaises(Conflict):
            self.demo.transition(dict(settings={}, id=self.key, seq=0, action="approve", note="Too early"),
                                 dict(role="operator", name="owner"))
        with self.assertRaises(Conflict):
            self.demo.rehearse({"value": 0})
        with patch.object(type(self.demo), "transition", return_value=({}, 403)), self.assertRaises(Conflict):
            self.demo.rehearse({})
        with patch.object(type(self.demo), "export", return_value="id\nrow"), self.assertRaises(Conflict):
            self.demo.rehearse({})
        for mode, excluded in [("restart", 2), ("checkin", 1)]:
            plan = self.demo.calculate(dict(mode=mode))[1]
            self.assertNotIn(excluded, plan[0])

    def test_corrupt_trial_and_predictions(self):
        from pathlib import Path
        from unittest.mock import patch
        engine = self.app.extensions["intelligence"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = json.loads((automation.TRIAL_PATH / "manifest.json").read_bytes())
            path = root / "trial.csv"
            path.write_bytes((automation.TRIAL_PATH / "trial.csv").read_bytes() + b"\n")
            meta = root / "manifest.json"
            meta.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "Trial release"):
                automation.read_data(engine, root)
            with path.open(newline="") as source:
                rows = list(csv.DictReader(source))
            rows[0]["retained_30d"] = str(1-int(rows[0]["retained_30d"]))
            with self.assertRaisesRegex(ValueError, "Outcome mismatch"):
                automation.sample([r for r in rows if r["cohort"] == "train"])
            rows[0]["retained_30d"] = str(1-int(rows[0]["retained_30d"]))
            rows.append(dict(rows[0], cohort="unknown"))
            with path.open("w", newline="") as dest:
                writer = csv.DictWriter(dest, rows[0])
                writer.writeheader()
                writer.writerows(rows)
            manifest["artifacts"]["trial.csv"] = automation.digest(path.read_bytes().decode())
            meta.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "Invalid trial split"):
                automation.read_data(engine, root)
            (root / "experiment.json").write_text('{"rows":[]}')
            with patch.object(automation, "read_data", return_value=(None, self.demo.test, "checksum")), \
                    patch.object(automation, "learn", side_effect=self.demo.fits), \
                    self.assertRaisesRegex(ValueError, "predictions disagree"):
                type(self.demo)(engine, self.demo.live, root)
