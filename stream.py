"""Transactional subscriber event scoring and delayed-label model evaluation."""

import hashlib
import hmac
import json
import math
import re
import secrets
import time

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

import database
from delivery import FOLLOW_UP, digest, utc
from mlops import InvalidInput, psi, score

MIN_TRAIN, VALIDATION, MIN_DRIFT = 80, 40, 30
SCHEMA = """
CREATE TABLE IF NOT EXISTS live_state(
 base TEXT PRIMARY KEY, secret TEXT NOT NULL, champion TEXT NOT NULL, challenger TEXT,
 previous TEXT, last_fit INTEGER, heartbeat INTEGER, retries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS receipts(
 eid TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, subject TEXT NOT NULL, kind TEXT NOT NULL,
 observed INTEGER NOT NULL, received INTEGER NOT NULL, response TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS subject_time ON receipts(subject,kind,observed);
CREATE INDEX IF NOT EXISTS receipt_time ON receipts(received);
CREATE TABLE IF NOT EXISTS live_scores(
 id TEXT PRIMARY KEY REFERENCES predictions(id), base TEXT, subject TEXT NOT NULL, ts INTEGER,
 features TEXT NOT NULL, candidate TEXT, shadow REAL, latency REAL);
CREATE INDEX IF NOT EXISTS live_recent ON live_scores(base,ts);
CREATE INDEX IF NOT EXISTS customer_scores ON live_scores(subject,ts);
CREATE TABLE IF NOT EXISTS candidates(
 version TEXT PRIMARY KEY, base TEXT, created INTEGER, status TEXT, model TEXT, size INTEGER,
 positives INTEGER, decided INTEGER, actor TEXT);
CREATE TABLE IF NOT EXISTS membership(
 version TEXT, subject TEXT, cohort TEXT, prediction TEXT, PRIMARY KEY(version,subject));
CREATE INDEX IF NOT EXISTS member_set ON membership(version,cohort);
CREATE TABLE IF NOT EXISTS incidents(
 id INTEGER PRIMARY KEY, base TEXT, signal TEXT, opened INTEGER, acknowledged TEXT, closed INTEGER,
 detail TEXT, severity TEXT);
CREATE INDEX IF NOT EXISTS incident_state ON incidents(base,closed);
CREATE TABLE IF NOT EXISTS decisions(
 id INTEGER PRIMARY KEY, base TEXT, ts INTEGER, actor TEXT, action TEXT, version TEXT);
"""


class Conflict(ValueError):
    pass


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fit(rows, fields):
    x = np.array([[json.loads(row["features"])[k] for k in fields] for row in rows])
    y = [r["outcome"] for r in rows]
    scaler = StandardScaler().fit(x)
    model = LogisticRegression(alpha=2.0, max_iter=1000, random_state=42).fit(scaler.transform(x), y)
    weights = model.coef_[0] / scaler.scale_
    raw = dict(
        fields=fields, weights=weights.tolist(), intercept=float(model.intercept_[0] - weights @ scaler.mean_)
    )
    check = np.array([probability(raw, json.loads(r["features"])) for r in rows])
    if not np.allclose(check, model.predict_proba(scaler.transform(x))[:, 1], atol=1e-10, rtol=0):
        raise ValueError("Refit consistency failure")
    return raw


def probability(model, features):
    z = model["intercept"] + sum(
        w * features[k] for k, w in zip(model["fields"], model["weights"], strict=True)
    )
    if not math.isfinite(z):
        raise ValueError("Invalid fitted score")
    return 1 / (1 + math.exp(-max(-700, min(700, z))))


class Stream:
    def __init__(self, store, ops):
        self.store, self.ops = store, ops
        self.base = ops.version
        self.fields = ops.bundle["features"][ops.bundle["champion"]]
        self.reference = ops.report["weeks"][0]["signals"]
        with store.db() as db:
            db.executescript(SCHEMA)
            # Subject linkage and idempotency must survive an offline bundle upgrade.
            database.lock(db, "stream-identity")
            existing = db.execute("SELECT secret FROM live_state ORDER BY base LIMIT 1").fetchone()
            db.execute(
                "INSERT INTO live_state(base,secret,champion) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                (self.base, existing[0] if existing else secrets.token_hex(32), self.base),
            )
            self.secret = self.state(db)["secret"].encode()

    def now(self):
        return int(self.store.clock())

    def state(self, db, shared=False):
        suffix = " FOR SHARE" if shared and isinstance(db, database.PgConnection) else ""
        return db.execute("SELECT * FROM live_state WHERE base=?" + suffix, (self.base,)).fetchone()

    def model(self, db, version):
        row = db.execute(
            "SELECT model FROM candidates WHERE version=? AND base=?", (version, self.base)
        ).fetchone()
        if not row or digest(row[0])[:16] != version:
            raise RuntimeError("Model integrity failure")
        return json.loads(row[0])

    def apply(self, db, version, result):
        if version != self.base:
            result.update(
                version=version,
                model="live-logistic",
                risk_30d=probability(self.model(db, version), result["features"]),
            )
        return result

    def active(self, result):
        with self.store.db() as db:
            return self.apply(db, self.state(db)["champion"], result)

    def label(self, db, now, subject=None):
        # A missing activity log is never a negative label.
        sql = """SELECT s.id,s.ts,
          (SELECT min(observed) FROM receipts WHERE subject=s.subject AND kind='cancelled') AS cancelled,
          (SELECT max(observed) FROM receipts WHERE subject=s.subject AND kind='active') AS active
          FROM live_scores s JOIN predictions p ON p.id=s.id
          WHERE p.outcome IS NULL AND s.ts<=?"""
        params = [now - FOLLOW_UP]
        if subject:
            sql += " AND s.subject=?"
            params.append(subject)
        sql = (
            "SELECT * FROM ("
            + sql
            + """) AS pending WHERE cancelled IS NOT NULL
                OR active>=ts+? ORDER BY ts,id LIMIT 500"""
        )
        for row in db.execute(sql, (*params, FOLLOW_UP)).fetchall():
            end = row["ts"] + FOLLOW_UP
            if row["cancelled"] is not None and row["cancelled"] <= row["ts"]:
                continue
            churn = int(row["cancelled"] is not None and row["cancelled"] <= end)
            db.execute(
                "UPDATE predictions SET outcome=?,recorded=? WHERE id=? AND outcome IS NULL",
                (churn, now, row["id"]),
            )

    def ingest(self, payload):
        start = time.perf_counter()
        kind = payload.get("type")
        required = {"event_id", "subject", "type", "observed_at"}
        if kind == "snapshot":
            required |= {"tenure_days", "workouts"}
        if kind not in ("snapshot", "cancelled", "active") or set(payload) != required:
            raise InvalidInput("Supply only the required fields for this event type.")
        if any(
            not isinstance(payload[k], str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{3,96}", payload[k])
            for k in ("subject", "event_id")
        ):
            raise InvalidInput(
                "Use opaque IDs of 3–96 letters, numbers, dots, colons, underscores or hyphens."
            )
        stamp = payload["observed_at"]
        if type(stamp) is not int or not 0 < stamp <= self.now():
            raise InvalidInput("Use a past or current Unix timestamp in seconds.")

        def key(value):
            return hmac.new(self.secret, value.encode(), hashlib.sha256).hexdigest()

        eid, subject, fingerprint = digest(payload["event_id"]), key(payload["subject"]), key(encode(payload))
        with self.store.db() as db:
            database.lock(db, "event:" + eid)
            receipt = db.execute("SELECT fingerprint,response FROM receipts WHERE eid=?", (eid,)).fetchone()
            if receipt:
                if receipt[0] != fingerprint:
                    raise Conflict("Event ID already used with different data.")
                db.execute("UPDATE live_state SET retries=retries+1 WHERE base=?", (self.base,))
                return dict(json.loads(receipt[1]), duplicate=True)
            database.lock(db, "subject:" + subject)
            now = self.now()
            previous = dict(
                db.execute(
                    "SELECT kind,max(observed) FROM receipts WHERE subject=? GROUP BY kind", (subject,)
                )
            )
            last_score = db.execute("SELECT max(ts) FROM live_scores WHERE subject=?", (subject,)).fetchone()[
                0
            ]
            if "cancelled" in previous:
                raise Conflict("This subscription is closed.")
            if kind == "cancelled" and stamp <= max(previous.get("active", 0), last_score or 0):
                raise Conflict("Cancellation conflicts with an existing observation.")
            if kind == "active" and stamp <= previous.get("active", 0):
                raise Conflict("Observation does not advance coverage.")
            response = dict(accepted=True, type=kind, received_at=now)
            if kind == "snapshot":
                if now - stamp > 300 or stamp <= previous.get(kind, 0):
                    raise Conflict("Supply a newer snapshot observed in the last five minutes.")
                state = self.state(db, shared=True)
                with self.ops.lock:
                    self.ops.require_ready()
                    result = score(self.ops.bundle, {k: payload[k] for k in ("tenure_days", "workouts")})
                self.apply(db, state["champion"], result)
                pid, candidate = secrets.token_hex(16), state["challenger"]
                shadow = None
                if candidate:
                    shadow = probability(self.model(db, candidate), result["features"])
                    # Fix membership before outcomes can be seen. No repeated training subscribers.
                    database.lock(db, "cohort:" + candidate)
                    n = db.execute(
                        "SELECT count(*) FROM membership WHERE version=? AND cohort='test'", (candidate,)
                    ).fetchone()[0]
                    if n < VALIDATION:
                        db.execute(
                            "INSERT INTO membership VALUES(?,?,'test',?) ON CONFLICT DO NOTHING",
                            (candidate, subject, pid),
                        )
                db.execute(
                    "INSERT INTO predictions(id,ts,version,risk) VALUES(?,?,?,?)",
                    (pid, now, result["version"], result["risk_30d"]),
                )
                db.execute(
                    "INSERT INTO live_scores VALUES(?,?,?,?,?,?,?,?)",
                    (
                        pid,
                        self.base,
                        subject,
                        now,
                        encode(result["features"]),
                        candidate,
                        shadow,
                        (time.perf_counter() - start) * 1000,
                    ),
                )
                response.update(
                    prediction_id=pid,
                    version=result["version"],
                    risk_30d=result["risk_30d"],
                    followup_due=utc(now + FOLLOW_UP),
                )
            db.execute(
                "INSERT INTO receipts VALUES(?,?,?,?,?,?,?)",
                (eid, fingerprint, subject, kind, stamp, now, encode(response)),
            )
            if kind != "snapshot":
                self.label(db, now, subject)
            return dict(response, duplicate=False)

    def training(self, db, now):
        return db.execute(
            """SELECT * FROM (
          SELECT s.subject,s.id,s.features,p.outcome,p.recorded,
          row_number() OVER (PARTITION BY s.subject ORDER BY s.ts DESC,s.id) AS rn
          FROM live_scores s JOIN predictions p ON p.id=s.id
          WHERE s.base=? AND p.outcome IS NOT NULL AND p.recorded<=? AND s.ts<=?
        ) AS latest WHERE rn=1 ORDER BY recorded DESC,id LIMIT 5000""",
            (self.base, now, now - FOLLOW_UP),
        ).fetchall()

    def history(self, db, actor, action, version):
        db.execute(
            "INSERT INTO decisions(base,ts,actor,action,version) VALUES(?,?,?,?,?)",
            (self.base, self.now(), actor, action, version),
        )
        self.store.event(db, actor, action + " " + version, 200)

    def train(self, db, state, now, actor):
        if state["challenger"] and actor == "scheduler":
            return
        rows = self.training(db, now)
        positives = sum(r["outcome"] for r in rows)
        fresh = sum(r["recorded"] > (state["last_fit"] or 0) for r in rows)
        if (
            state["challenger"]
            or len(rows) < MIN_TRAIN
            or min(positives, len(rows) - positives) < 10
            or fresh < 40
        ):
            if actor != "scheduler":
                raise Conflict(
                    "Need 80 labeled subscribers, 10 per class, 40 new labels and no pending review."
                )
            return
        model = fit(rows, self.fields)
        model.update(
            base=self.base,
            created=now,
            parent=state["champion"],
            sample=digest(encode([r["id"] for r in rows])),
        )
        raw = encode(model)
        version = digest(raw)[:16]
        db.execute(
            "INSERT INTO candidates VALUES(?,?,?,'shadow',?,?,?,NULL,NULL)",
            (version, self.base, now, raw, len(rows), positives),
        )
        db.executemany(
            "INSERT INTO membership VALUES(?,?,'train',?)", [(version, r["subject"], r["id"]) for r in rows]
        )
        db.execute("UPDATE live_state SET challenger=?,last_fit=? WHERE base=?", (version, now, self.base))
        self.history(db, actor, "Trained", version)

    def evaluation(self, db, version):
        if not version:
            return None
        meta = db.execute(
            "SELECT created,size,positives FROM candidates WHERE version=?", (version,)
        ).fetchone()
        rows = db.execute(
            """SELECT p.outcome,p.risk,s.shadow FROM membership m
            JOIN predictions p ON p.id=m.prediction JOIN live_scores s ON s.id=p.id
            WHERE m.version=? AND m.cohort='test' AND s.candidate=?""",
            (version, version),
        ).fetchall()
        labeled = [r for r in rows if r["outcome"] is not None]

        def loss(field):
            return sum((r[field] - r["outcome"]) ** 2 for r in labeled) / len(labeled) if labeled else None

        positives = sum(r["outcome"] for r in labeled)
        current, other = loss("risk"), loss("shadow")
        eligible = (
            len(labeled) == VALIDATION
            and min(positives, len(labeled) - positives) >= 5
            and other <= current - 0.005
        )
        return dict(
            **dict(meta),
            version=version,
            enrolled=len(rows),
            labeled=len(labeled),
            target=VALIDATION,
            churn=positives,
            champion=current,
            challenger=other,
            eligible=eligible,
        )

    def signals(self, db):
        rows = db.execute(
            """SELECT features,p.risk,s.latency FROM live_scores s JOIN predictions p ON p.id=s.id
            WHERE s.base=? ORDER BY s.ts DESC,s.id DESC LIMIT 200""",
            (self.base,),
        ).fetchall()
        if not rows:
            return [], 0, None
        values = [dict(json.loads(r[0]), risk=r[1]) for r in rows]
        signals = []
        for field in [*self.fields, "risk"]:
            ref = self.reference[field]
            sample = [r[field] for r in values]
            bins = np.bincount(np.searchsorted(ref["cuts"], sample), minlength=len(ref["reference"]))
            base = np.array(ref["reference"])
            distance = float(np.max(abs(np.cumsum(base / base.sum()) - np.cumsum(bins / bins.sum()))))
            signals.append(
                dict(
                    name=field,
                    psi=float(psi(base, bins)),
                    distance=distance,
                    mean=float(np.mean(sample)),
                    baseline=ref["before"],
                )
            )
        return (
            sorted(signals, key=lambda r: -r["psi"]),
            len(rows),
            float(np.percentile([r[2] for r in rows], 95)),
        )

    def alerts(self, db, now):
        signals, n, p95 = self.signals(db)
        overdue = db.execute(
            """SELECT count(*) FROM predictions p JOIN live_scores s ON p.id=s.id
            WHERE s.base=? AND p.ts<=? AND p.outcome IS NULL""",
            (self.base, now - FOLLOW_UP - 86400),
        ).fetchone()[0]
        conditions = {}
        if n >= MIN_DRIFT and signals[0]["psi"] >= 0.25:
            top = signals[0]
            conditions["Distribution shift"] = ("High", f"{top['name']} · PSI {top['psi']:.3f}")
        if overdue:
            conditions["Missing evidence"] = ("Watch", f"{overdue} predictions overdue by at least a day")
        if n >= MIN_DRIFT and p95 > 500:
            conditions["Scoring latency"] = ("High", f"p95 {p95:.0f} ms")
        for row in db.execute(
            "SELECT id,signal FROM incidents WHERE base=? AND closed IS NULL", (self.base,)
        ).fetchall():
            if row[1] in conditions:
                severity, detail = conditions.pop(row[1])
                db.execute("UPDATE incidents SET detail=?,severity=? WHERE id=?", (detail, severity, row[0]))
            else:
                db.execute("UPDATE incidents SET closed=? WHERE id=?", (now, row[0]))
        for name, (severity, detail) in conditions.items():
            db.execute(
                "INSERT INTO incidents(base,signal,opened,detail,severity) VALUES(?,?,?,?,?)",
                (self.base, name, now, detail, severity),
            )

    def control(self, action, target="", actor="scheduler"):
        with self.store.db() as db:
            if not database.lock(db, "control:" + self.base, wait=action != "tick"):
                return
            state, now = self.state(db), self.now()
            version = state["challenger"]
            if action in ("tick", "refresh", "train"):
                if action == "tick" and state["heartbeat"] and now - state["heartbeat"] < 15:
                    return
                self.label(db, now)
                self.alerts(db, now)
                self.train(db, state, now, actor if action == "train" else "scheduler")
                db.execute("UPDATE live_state SET heartbeat=? WHERE base=?", (now, self.base))
                return
            if action == "ack" and re.fullmatch(r"[0-9]{1,16}", target):
                if not db.execute(
                    """UPDATE incidents SET acknowledged=? WHERE base=? AND id=?
                     AND closed IS NULL AND acknowledged IS NULL""",
                    (actor, self.base, int(target)),
                ).rowcount:
                    raise Conflict("Incident is no longer open.")
                self.history(db, actor, "Acknowledged", target)
                return
            if action == "rollback":
                if version or not state["previous"] or target != state["champion"]:
                    raise Conflict("Resolve the pending review or refresh the active version.")
                if state["previous"] != self.base:
                    self.model(db, state["previous"])
                db.execute("UPDATE live_state SET champion=previous,previous=NULL WHERE base=?", (self.base,))
                db.execute("UPDATE candidates SET status='rolled back' WHERE version=?", (target,))
                self.history(db, actor, "Restored", state["previous"])
                return
            if action not in ("approve", "reject") or not version or target != version:
                raise Conflict("No matching review. Refresh the console.")
            if action == "approve":
                if not self.evaluation(db, version)["eligible"]:
                    raise Conflict("The prospective evaluation has not passed.")
                self.model(db, version)
                db.execute(
                    "UPDATE live_state SET previous=champion,champion=challenger WHERE base=?", (self.base,)
                )
            db.execute("UPDATE live_state SET challenger=NULL WHERE base=?", (self.base,))
            db.execute(
                "UPDATE candidates SET status=?,decided=?,actor=? WHERE version=?",
                ("approved" if action == "approve" else "rejected", now, actor, version),
            )
            self.history(db, actor, "Promoted" if action == "approve" else "Rejected", version)

    def summary(self, operator):
        with self.store.db() as db:
            state = self.state(db)
            signals, n, p95 = self.signals(db)
            stats = db.execute(
                """SELECT count(*) AS scores,count(p.outcome) AS labeled,
                count(CASE WHEN p.ts<=? THEN 1 END) AS mature,avg((p.risk-p.outcome)*(p.risk-p.outcome)) AS brier
                FROM live_scores s JOIN predictions p ON p.id=s.id WHERE s.base=?""",
                (self.now() - FOLLOW_UP, self.base),
            ).fetchone()
            recent = [
                dict(r)
                for r in db.execute("""SELECT kind,received,response FROM receipts
                 ORDER BY received DESC,eid DESC LIMIT 30""")
            ]
            for r in recent:
                r["risk"] = json.loads(r.pop("response")).get("risk_30d")
            incidents = [
                dict(r)
                for r in db.execute(
                    """SELECT * FROM incidents WHERE base=?
                ORDER BY CASE WHEN closed IS NULL THEN 0 ELSE 1 END,id DESC LIMIT 30""",
                    (self.base,),
                )
            ]
            history = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM decisions WHERE base=? ORDER BY id DESC LIMIT 12", (self.base,)
                )
            ]
            if not operator:
                for r in incidents:
                    r["acknowledged"] = bool(r["acknowledged"])
                for r in history:
                    r.pop("actor")
            slot = self.now() // 300
            buckets = {
                r[0]: dict(r)
                for r in db.execute(
                    """SELECT s.ts/300 AS slot,count(*) AS volume,
                avg(p.risk) AS risk FROM live_scores s JOIN predictions p ON s.id=p.id
                WHERE s.base=? AND s.ts>=? GROUP BY s.ts/300""",
                    (self.base, (slot - 11) * 300),
                )
            }
            trend = [buckets.get(i, dict(slot=i, volume=0, risk=None)) for i in range(slot - 11, slot + 1)]
            available = db.execute(
                """SELECT count(DISTINCT s.subject) FROM live_scores s
                JOIN predictions p ON s.id=p.id WHERE s.base=? AND p.outcome IS NOT NULL
                AND p.recorded<=? AND s.ts<=?""",
                (self.base, self.now(), self.now() - FOLLOW_UP),
            ).fetchone()[0]
            return dict(
                at=self.now(),
                trend=trend,
                engine=self.store.backend.engine,
                champion=state["champion"],
                previous=state["previous"],
                heartbeat=state["heartbeat"],
                retries=state["retries"],
                comparison=self.evaluation(db, state["challenger"]),
                stats=dict(stats),
                recent=recent,
                signals=signals,
                samples=n,
                p95=p95,
                incidents=incidents,
                history=history,
                events=db.execute("SELECT count(*) FROM receipts").fetchone()[0],
                training=min(5000, available),
            )

    def worker(self, stop):
        while not stop.is_set():
            try:
                self.control("tick")
            except Exception as exc:
                print(json.dumps(dict(event="maintenance_failed", kind=type(exc).__name__)), flush=True)
            stop.wait(15)
