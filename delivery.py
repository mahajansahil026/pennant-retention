"""Deployment state. Credentials are supplied separately from the built image."""

import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

import database

ROLES = ("viewer", "analyst", "operator")
HASHER = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
NAME = re.compile(r"[a-z][a-z0-9_.-]{2,39}")
IDLE = 1800
LIFETIME = 8 * 3600
FOLLOW_UP = 30 * 86400


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def account(name, role, password):
    if not NAME.fullmatch(name) or role not in ROLES:
        raise ValueError("Use 3–40 lowercase username characters and a supported role.")
    if not 14 <= len(password) <= 256 or not password.strip():
        raise ValueError("Use a password of 14 to 256 characters.")
    return {name: {"role": role, "hash": HASHER.hash(password)}}


def validate_accounts(raw):
    accounts = json.loads(raw)
    if not isinstance(accounts, dict) or not accounts:
        raise ValueError("PENNANT_USERS must contain at least one account.")
    for name, entry in accounts.items():
        if (
            not NAME.fullmatch(name)
            or not isinstance(entry, dict)
            or set(entry) != {"role", "hash"}
            or entry["role"] not in ROLES
            or not isinstance(entry["hash"], str)
            or not re.fullmatch(
                r"\$argon2id\$v=19\$m=32768,t=3,p=1\$[A-Za-z0-9+/]{22}\$[A-Za-z0-9+/]{43}", entry["hash"]
            )
        ):
            raise ValueError("Invalid account. Generate the account with production.py account.")
    return accounts


SCHEMA = """
                CREATE TABLE IF NOT EXISTS owner (id INTEGER PRIMARY KEY CHECK(id=1), config TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, name TEXT, binding TEXT,
                   started INTEGER, touched INTEGER);
                CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY, ts INTEGER, actor TEXT,
                   event TEXT, status INTEGER, revision TEXT);
                CREATE INDEX IF NOT EXISTS recent_activity ON activity(ts);
                CREATE TABLE IF NOT EXISTS traffic (slot INTEGER, revision TEXT, requests INTEGER,
                   errors INTEGER, ms REAL, PRIMARY KEY(slot,revision));
                CREATE TABLE IF NOT EXISTS predictions (id TEXT PRIMARY KEY, ts INTEGER, version TEXT,
                   risk REAL, outcome INTEGER CHECK(outcome IN (0,1)), recorded INTEGER);
                CREATE INDEX IF NOT EXISTS model_time ON predictions(version,ts);
            """


class Store:
    def __init__(self, root, accounts, revision, model, clock=time.time, backend=None):
        self.backend = backend or database.Database()
        self.path = Path(root) / "delivery.sqlite"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock, self.revision, self.model = clock, revision, model
        self.started = int(clock())
        self.preview = accounts is None
        self.users = accounts or {}
        self.dummy = HASHER.hash(secrets.token_urlsafe(32))
        with self.db() as con:
            con.executescript(SCHEMA)
            if self.preview:
                owner = con.execute("SELECT config FROM owner").fetchone()
                if owner:
                    self.users = validate_accounts(owner[0])
            self.event(con, "system", "Started service", 200)

    def db(self):
        return self.backend.connect(self.path)

    def event(self, con, actor, event, status):
        con.execute(
            "INSERT INTO activity(ts,actor,event,status,revision) VALUES(?,?,?,?,?)",
            (int(self.clock()), actor, event, status, self.revision),
        )

    def setup(self, name, password):
        if not self.preview or self.users:
            raise ValueError("Local setup has already finished.")
        users = account(name, "operator", password)
        with self.db() as con:
            if not con.execute(
                "INSERT INTO owner VALUES(1,?) ON CONFLICT DO NOTHING", (json.dumps(users),)
            ).rowcount:
                raise ValueError("An account is already registered.")
            self.event(con, name, "Configured preview", 201)
        self.users = users

    def binding(self, name):
        return digest(json.dumps(self.users[name], sort_keys=True))

    def login(self, name, password):
        now = int(self.clock())
        actor = name if name in self.users else "unknown"
        with self.db() as con:
            # Bound password verification work across concurrent login attempts.
            database.lock(con, "login:" + actor)
            failed = con.execute(
                "SELECT count(*) FROM activity WHERE actor=? AND event='Sign in' AND status=401 AND ts>?",
                (actor, now - 300),
            ).fetchone()[0]
            if failed >= 6:
                return None, 429
            entry = self.users.get(name)
            try:
                valid = HASHER.verify(entry["hash"] if entry else self.dummy, password)
            except VerificationError, InvalidHashError:
                valid = False
            if not valid or not entry:
                self.event(con, actor, "Sign in", 401)
                return None, 401
            token = secrets.token_urlsafe(32)
            con.execute("DELETE FROM sessions WHERE started<=? OR touched<=?", (now - LIFETIME, now - IDLE))
            con.execute(
                "INSERT INTO sessions VALUES(?,?,?,?,?)", (digest(token), name, self.binding(name), now, now)
            )
            self.event(con, name, "Sign in", 200)
            return token, 200

    def identity(self, token, touch=True):
        if not token:
            return None
        with self.db() as con:
            key = digest(token)
            row = con.execute("SELECT * FROM sessions WHERE token=?", (key,)).fetchone()
            if not row:
                return None
            name, now = row["name"], int(self.clock())
            if (
                name not in self.users
                or row["binding"] != self.binding(name)
                or now - row["started"] >= LIFETIME
                or now - row["touched"] >= IDLE
            ):
                con.execute("DELETE FROM sessions WHERE token=?", (key,))
                return None
            if touch and now - row["touched"] >= 30:
                con.execute("UPDATE sessions SET touched=? WHERE token=?", (now, key))
            return {"name": name, "role": self.users[name]["role"]}

    def logout(self, token, name):
        with self.db() as con:
            con.execute("DELETE FROM sessions WHERE token=?", (digest(token),))
            self.event(con, name, "Sign out", 200)

    def record(self, result):
        now = int(self.clock())
        key = secrets.token_hex(16)
        with self.db() as con:
            con.execute(
                "INSERT INTO predictions(id,ts,version,risk) VALUES(?,?,?,?)",
                (key, now, result["version"], result["risk_30d"]),
            )
        return dict(**result, prediction_id=key, scored_at=utc(now), followup_due=utc(now + FOLLOW_UP))

    def outcome(self, key, churn):
        if (
            not isinstance(key, str)
            or not re.fullmatch("[a-f0-9]{32}", key)
            or type(churn) is not int
            or churn not in (0, 1)
        ):
            return {"error": "Supply a prediction ID and an integer 0 or 1."}, 422
        now = int(self.clock())
        with self.db() as con:
            database.lock(con, "outcome:" + key)
            row = con.execute("SELECT ts,outcome FROM predictions WHERE id=?", (key,)).fetchone()
            if not row:
                return {"error": "Unknown prediction."}, 404
            if row["ts"] + FOLLOW_UP > now:
                return {"error": "The 30-day observation window is incomplete."}, 409
            if row["outcome"] is not None:
                if row["outcome"] != churn:
                    return {"error": "Conflicting outcome."}, 409
                return {"recorded": True}, 200
            con.execute("UPDATE predictions SET outcome=?,recorded=? WHERE id=?", (churn, now, key))
            return {"recorded": True}, 201

    def track(self, actor, event, status, elapsed):
        now = int(self.clock())
        slot = now // 300 * 300
        with self.db() as con:
            if event:
                self.event(con, actor, event, status)
            con.execute(
                """INSERT INTO traffic VALUES(?,?,1,?,?)
                ON CONFLICT(slot,revision) DO UPDATE SET requests=traffic.requests+1,
                errors=traffic.errors+excluded.errors,ms=traffic.ms+excluded.ms""",
                (slot, self.revision, int(status >= 500), elapsed),
            )
            con.execute("DELETE FROM traffic WHERE slot<?", (now - 86400 * 7,))

    def summary(self, operator, model=None):
        model = model or self.model
        now = int(self.clock())
        start = now // 300 * 300 - 11 * 300
        with self.db() as con:
            slots = {
                row[0]: dict(row)
                for row in con.execute(
                    "SELECT * FROM traffic WHERE revision=? AND slot>=?", (self.revision, start)
                )
            }
            series = [
                slots.get(t, dict(slot=t, requests=0, errors=0, ms=0))
                for t in range(start, start + 3600, 300)
            ]
            stats = con.execute(
                """SELECT count(*) AS total, count(outcome) AS labeled,
                count(CASE WHEN ts<=? THEN 1 END) AS mature, avg((risk-outcome)*(risk-outcome)) AS brier
                FROM predictions WHERE version=?""",
                (now - FOLLOW_UP, model),
            ).fetchone()
            events = (
                [dict(row) for row in con.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 40")]
                if operator
                else []
            )
            releases = [
                dict(row)
                for row in con.execute(
                    "SELECT ts,revision FROM activity WHERE event='Started service' ORDER BY id DESC LIMIT 8"
                )
            ]
        return dict(
            at=now,
            started=self.started,
            revision=self.revision,
            model=model,
            series=series,
            outcomes=dict(stats),
            activity=events,
            releases=releases,
        )


def openapi(cookie):
    """OpenAPI description for the supported integration surface."""

    def json_type(schema):
        return {"application/json": {"schema": schema}}

    def obj(**fields):
        return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)

    def operation(summary, schema=None, result=None, token=False):
        responses = {"200": {"description": "Success", "content": json_type(result or {"type": "object"})}}
        for code, text in [
            (401, "Sign in required"),
            (403, "Insufficient access or wrong Origin"),
            (503, "Service unavailable"),
        ]:
            responses[str(code)] = dict(description=text)
        op = dict(summary=summary, responses=responses, security=[{"session": []}])
        if token:
            op["security"].append({"predictionToken": []})
        if schema:
            op["requestBody"] = dict(required=True, content=json_type(schema))
            for code, text in [
                (400, "Malformed JSON"),
                (413, "Body exceeds 4096 bytes"),
                (415, "JSON required"),
                (422, "Unsupported input"),
            ]:
                responses[str(code)] = dict(description=text)
        return {"post" if schema else "get": op}

    key = dict(type="string", pattern="^[0-9a-f]{32}$")
    stamp = dict(type="string", format="date-time")
    history = obj(
        tenure_days=dict(type="integer", minimum=27, maximum=75),
        workouts=dict(
            type="array",
            minItems=4,
            maxItems=10,
            description="Oldest first. Supply floor((tenure_days + 1) / 7) weekly counts.",
            items=dict(type="integer", minimum=0, maximum=5),
        ),
    )
    score = obj(
        prediction_id=key,
        risk_30d=dict(type="number", minimum=0, maximum=1),
        model=dict(type="string"),
        version=dict(type="string"),
        run=dict(type="string"),
        features=dict(type="object"),
        latency_ms=dict(type="number"),
        scored_at=stamp,
        followup_due=stamp,
    )
    outcome = operation(
        "Record a verified 30-day outcome as an operator",
        obj(prediction_id=key, churn=dict(type="integer", enum=[0, 1])),
    )
    outcome["post"]["responses"].update(
        {
            "201": dict(description="Recorded"),
            "404": dict(description="Unknown prediction"),
            "409": dict(description="Premature or conflicting label"),
        }
    )
    return dict(
        openapi="3.1.0",
        info=dict(
            title="Pennant scoring API",
            version="1.0.0",
            description="Use HTTPS. Session writes require a matching Origin. Tokens only authorize prediction.",
        ),
        components=dict(
            securitySchemes={
                "session": {"type": "apiKey", "in": "cookie", "name": cookie},
                "predictionToken": dict(type="http", scheme="bearer"),
            }
        ),
        paths={
            "/api/v1/predict": operation("Score as an analyst or operator", history, score, True),
            "/api/v1/health": operation("Inspect model diagnostics"),
            "/api/v1/outcomes": outcome,
        },
    )
