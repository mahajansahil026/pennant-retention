"""Point-in-time, concurrency and model safety tests with private ledgers."""

import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

import delivery
import production
import stream


class EventTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.origin = "https://events.example"
        cls.token = secrets.token_urlsafe(32)
        cls.password = secrets.token_urlsafe(32)
        cls.monitor = secrets.token_urlsafe(32)
        cls.app = production.create_app(
            tmp.name,
            delivery.account("reader", "viewer", cls.password),
            cls.origin,
            event_hash=delivery.digest(cls.token),
            metrics_hash=delivery.digest(cls.monitor),
        )
        cls.app.testing = True
        cls.ops = cls.app.extensions["operations"]

    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.now = 1800000000
        self.store = delivery.Store(self.workspace.name, {}, "qa", self.ops.version, lambda: self.now)
        self.live = stream.Stream(self.store, self.ops)

    def event(self, i, kind="snapshot", offset=0):
        e = dict(subject=f"member-{i}", event_id=f"{kind}-{i}", type=kind, observed_at=self.now - offset)
        if kind == "snapshot":
            e.update(tenure_days=41, workouts=[4, 3, 4, 3, 0, 0] if i % 4 == 0 else [2, 3, 2, 4, 3, 4])
        return e

    def labeled(self, start, size):
        for i in range(start, start + size):
            self.live.ingest(self.event(i))
        self.now += delivery.FOLLOW_UP
        for i in range(start, start + size):
            self.live.ingest(self.event(i, "cancelled" if i % 4 == 0 else "active"))
        self.live.control("tick")
        self.now += 1

    def test_exact_retry_across_connections_and_restart(self):
        e = self.event(1)
        with ThreadPoolExecutor(8) as pool:
            batch = list(pool.map(self.live.ingest, [e] * 20))
        self.assertEqual(len({r["prediction_id"] for r in batch}), 1)
        self.assertEqual(sum(r["duplicate"] for r in batch), 19)
        self.now += 1000
        again = stream.Stream(self.store, self.ops)
        self.assertTrue(again.ingest(e)["duplicate"])
        with self.assertRaises(stream.Conflict):
            again.ingest(dict(e, subject="wrong"))
        self.assertEqual(again.summary(False)["stats"]["scores"], 1)
        with self.store.db() as db:
            self.assertNotIn(e["subject"], str(list(map(dict, db.execute("SELECT * FROM receipts")))))

    def test_replay_id_and_labels_survive_a_base_release_change(self):
        from unittest.mock import patch

        e = self.event(5)
        first = self.live.ingest(e)
        with patch.object(self.ops, "version", "next-bundle"):
            new = stream.Stream(self.store, self.ops)
            self.assertEqual(new.ingest(e)["prediction_id"], first["prediction_id"])
            self.now += delivery.FOLLOW_UP
            new.ingest(self.event(5, "active"))
        self.assertEqual(self.live.summary(True)["stats"]["labeled"], 1)

    def test_time_checks_and_strict_inputs(self):
        for delta in (-1, 301):
            with self.assertRaises((stream.InvalidInput, stream.Conflict)):
                self.live.ingest(self.event(0, offset=delta))
        for change in [dict(churn=1), dict(tenure_days=False), dict(workouts=[]), dict(event_id="?")]:
            with self.assertRaises(stream.InvalidInput):
                self.live.ingest(dict(self.event(0), **change))
        self.assertEqual(self.live.summary(False)["events"], 0)
        self.live.ingest(self.event(1))
        with self.assertRaises(stream.Conflict):
            self.live.ingest(dict(self.event(1), event_id="repeat", observed_at=self.now - 1))

    def test_outcome_boundaries_and_missing_evidence(self):
        for i in range(4):
            self.live.ingest(self.event(i))
        self.now += delivery.FOLLOW_UP - 1
        self.live.ingest(self.event(0, "cancelled"))
        self.live.ingest(self.event(1, "active"))
        self.live.control("tick")
        self.assertEqual(self.live.summary(True)["stats"]["labeled"], 0)
        self.now += 1
        self.live.ingest(self.event(2, "cancelled"))
        self.now += 1
        self.live.ingest(self.event(3, "cancelled"))
        self.live.control("refresh")
        with self.store.db() as db:
            self.assertEqual(
                [r[0] for r in db.execute("SELECT outcome FROM predictions ORDER BY rowid")], [1, None, 1, 0]
            )
        with self.assertRaises(stream.Conflict):
            self.live.ingest(self.event(0, "active"))
        self.now += 86401
        self.live.control("tick")
        incident = self.live.summary(True)["incidents"][0]
        self.assertEqual(incident["signal"], "Missing evidence")
        self.live.control("ack", str(incident["id"]), "operator")
        self.assertIs(self.live.summary(False)["incidents"][0]["acknowledged"], True)
        self.live.ingest(dict(self.event(1, "active"), event_id="later"))
        self.live.control("refresh")
        self.assertTrue(self.live.summary(True)["incidents"][0]["closed"])

    def test_distribution_alert_threshold_and_persistence(self):
        for i in range(29):
            self.live.ingest(self.event(4 * i))
        self.live.control("refresh")
        self.assertEqual(self.live.summary(True)["incidents"], [])
        self.live.ingest(self.event(120))
        self.live.control("refresh")
        self.live.control("refresh")
        view = self.live.summary(True)
        self.assertEqual(len(view["incidents"]), 1)
        self.assertEqual(view["incidents"][0]["signal"], "Distribution shift")
        self.assertGreater(view["signals"][0]["psi"], 0.25)
        self.assertEqual(sum(bin["volume"] for bin in view["trend"]), 30)

    def test_forward_evaluation_approval_and_rollback(self):
        self.labeled(0, 80)
        version = self.live.summary(True)["comparison"]["version"]
        with self.assertRaises(stream.Conflict):
            self.live.control("approve", version, "owner")
        self.live.ingest(dict(self.event(1), event_id="repeat-1"))
        self.assertEqual(self.live.summary(True)["comparison"]["enrolled"], 0)
        self.labeled(80, 40)
        # Additional scores must not expand the frozen validation cohort.
        self.live.ingest(self.event(220))
        view = self.live.summary(True)
        self.assertTrue(view["comparison"]["eligible"])
        self.assertEqual(view["champion"], self.ops.version)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT count(DISTINCT subject) FROM membership").fetchone()[0], 120)
        self.live.control("approve", version, "owner")
        active = stream.Stream(self.store, self.ops)
        self.assertEqual(active.ingest(self.event(222))["version"], version)
        self.assertEqual(
            active.active(self.ops.simulate(dict(tenure_days=27, workouts=[1, 1, 1, 1])))["version"], version
        )
        with self.assertRaises(stream.Conflict):
            active.control("rollback", "stale", "owner")
        active.control("rollback", version, "owner")
        self.assertEqual(active.ingest(self.event(223))["version"], self.ops.version)
        self.assertEqual(self.live.summary(True)["history"][0]["action"], "Restored")

    def test_unrepresentative_evaluation_cannot_ship(self):
        self.labeled(0, 80)
        for i in range(80, 120):
            self.live.ingest(self.event(i))
        self.now += delivery.FOLLOW_UP
        for i in range(80, 120):
            self.live.ingest(self.event(i, "active"))
        review = self.live.summary(True)["comparison"]
        self.assertFalse(review["eligible"])
        self.assertEqual(review["labeled"], 40)
        with self.assertRaises(stream.Conflict):
            self.live.control("approve", review["version"], "owner")
        self.live.control("reject", review["version"], "owner")
        self.assertIsNone(self.live.summary(True)["comparison"])

    def test_feed_token_scope_and_viewer(self):
        c = self.app.test_client()
        headers = {"Authorization": "Bearer " + self.token}

        def post(path, e):
            return c.post(path, json=e, headers=headers, base_url=self.origin)

        event = dict(self.event(20), observed_at=self.app.extensions["live"].now())
        url = "/api/v1/events"
        self.assertEqual(post(url, event).status_code, 201)
        self.assertEqual(post(url, event).status_code, 200)
        self.assertEqual(post(url, dict(event, subject="other")).status_code, 409)
        for path in ["/api/v1/predict", "/api/live/control", "/api/live/rehearsal", "/api/v1/outcomes"]:
            self.assertEqual(post(path, {}).status_code, 403)
        headers = {"Origin": self.origin}
        c.post(
            "/login",
            data={"username": "reader", "password": self.password},
            headers=headers,
            base_url=self.origin,
        )
        for path in [url, "/api/live/control", "/api/live/rehearsal"]:
            self.assertEqual(post(path, event).status_code, 403)
        self.assertEqual(c.get("/api/live", base_url=self.origin).status_code, 200)
        self.assertEqual(c.get("/api/live/metrics", base_url=self.origin).status_code, 403)

    def test_metrics_scope_and_incident_redaction(self):
        c = self.app.test_client()
        headers = {"Authorization": "Bearer " + self.monitor}
        sample = c.get("/api/live/metrics", base_url=self.origin, headers=headers)
        self.assertEqual(sample.status_code, 200)
        self.assertIn("pennant_worker_age_seconds", sample.text)
        self.assertNotIn("member-", sample.text)
        for path in ("/api/live", "/api/weeks", "/api/ops"):
            self.assertEqual(c.get(path, base_url=self.origin, headers=headers).status_code, 403)
        self.assertEqual(
            c.post("/api/v1/events", base_url=self.origin, headers=headers, json={}).status_code, 403
        )


    def test_conflicting_evidence_and_stale_controls(self):
        self.live.ingest(self.event(1))
        with self.assertRaises(stream.Conflict):
            self.live.ingest(self.event(1, "cancelled"))
        self.live.ingest(self.event(1, "active"))
        with self.assertRaises(stream.Conflict):
            self.live.ingest(dict(self.event(1, "active"), event_id="another-1"))
        for action, target in [("train", ""), ("ack", "999"), ("approve", "missing")]:
            with self.subTest(action=action), self.assertRaises(stream.Conflict):
                self.live.control(action, target, "reviewer")
        with self.store.db() as db, self.assertRaisesRegex(RuntimeError, "integrity"):
            self.live.model(db, "missing")

    def test_tick_lock_throttling_latency_and_bad_refit(self):
        from unittest.mock import patch
        import json
        with patch.object(stream.database, "lock", return_value=False), patch.object(self.live, "train") as fit:
            self.live.control("tick")
            fit.assert_not_called()
        with patch.object(self.live, "signals", return_value=([{"psi": 0}], 40, 501)), \
                patch.object(self.live, "train") as fit:
            self.live.control("tick")
            self.live.control("tick")
            fit.assert_called_once()
        with self.store.db() as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM incidents WHERE signal='Scoring latency'").fetchone())
        with self.assertRaisesRegex(ValueError, "Invalid fitted"):
            stream.probability(dict(fields=[], weights=[], intercept=float("nan")), {})
        rows = [dict(features=json.dumps({"x": i}), outcome=i % 2) for i in range(20)]
        with patch.object(stream, "probability", return_value=0), self.assertRaisesRegex(ValueError, "consistency"):
            stream.fit(rows, ["x"])


    def test_late_inconsistent_receipt_is_never_labeled(self):
        self.live.ingest(self.event(1))
        self.now += delivery.FOLLOW_UP
        with self.store.db() as db:
            db.execute("""INSERT INTO receipts(eid,fingerprint,subject,kind,observed,received,response)
                       SELECT 'obsolete','bad',subject,'cancelled',ts,ts,'{}' FROM live_scores""")
            self.live.label(db, self.now)
            self.assertIsNone(db.execute("SELECT outcome FROM predictions").fetchone()[0])

    def test_broken_previous_model_prevents_rollback(self):
        with self.store.db() as db:
            db.execute("UPDATE live_state SET previous='absent' WHERE base=?", (self.live.base,))
        with self.assertRaisesRegex(RuntimeError, "integrity"):
            self.live.control("rollback", self.live.base, "operator")
        self.assertEqual(self.live.summary(True)["champion"], self.live.base)
