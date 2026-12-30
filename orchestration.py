"""Decision orchestration over the approved synthetic trial. No delivery adapters."""

import json
import math
import re
import secrets
from collections import Counter, defaultdict

from flask import Response, g, request

import database
from automation import ARM, unresolved
from delivery import digest
from mlops import InvalidInput
from stream import Conflict, encode

DAY = 86400
WINDOW = 30 * DAY
PURPOSE = "Retention study"
SCHEMA = """
CREATE TABLE IF NOT EXISTS campaign_events(
 release TEXT, approval INTEGER, revision INTEGER, token TEXT, fingerprint TEXT,
 actor TEXT, operation TEXT, recorded INTEGER, details TEXT,
 PRIMARY KEY(release,approval,revision), UNIQUE(release,token));
"""
LIMITS = {"batch": (150, 1, 300), "explore": (20, 10, 80), "budget": (3500, 0, 600000)}
CONTEXTS = ("Inactive", "Early tenure", "Established")


def settings(body):
    if not isinstance(body, dict) or set(body) - LIMITS.keys():
        raise InvalidInput("Unknown campaign setting.")
    out = {}
    for field, (default, lo, hi) in LIMITS.items():
        val = body.get(field, default)
        if type(val) is not int or not lo <= val <= hi:
            raise InvalidInput(f"{field.title()} must be an integer from {lo} to {hi}.")
        out[field] = val
    return out


def draw(seed, member, kind):
    # Independent reproducible random streams for allocation, permission and outcome.
    return int(digest(encode([seed, member, kind]))[:13], 16) / 2**52


def create(config, seed):
    return dict(
        config=settings(config),
        seed=seed,
        grants={},
        rows=[],
        waves=[],
        paused=False,
        closed=False,
        automatic=False,
    )


def permitted(state, member, now):
    grant = state["grants"].get(member)
    if not grant:
        return "Unknown"
    if not grant["allowed"]:
        return "Withdrawn"
    return "Granted" if grant["start"] <= now < grant["until"] else "Expired"


def access(state, member, allowed, days, now):
    if type(allowed) is not bool or type(days) is not int or not 1 <= days <= 365:
        raise InvalidInput("Specify a permission and a duration of 1 to 365 days.")
    state["grants"][member] = dict(allowed=allowed, start=now, until=now + days * DAY if allowed else now)


def features(engine, queue, policy):
    result = {}
    for member, action in queue:
        i = int(member[1:]) - 1
        if (
            not 0 <= i < len(engine.ids)
            or engine.ids[i] != member
            or member in result
            or action not in ARM[1:]
        ):
            raise Conflict("Invalid approved queue.")
        arm = ARM.index(action)
        x = engine.test.x[i]
        p = engine.fits[-1][0][i]
        segment = CONTEXTS[0 if x[4] else 1 if x[6] else 2]
        result[member] = dict(
            arm=arm,
            segment=segment,
            cost=policy["restart" if arm == 1 else "checkin"],
            value=policy["value"],
            p0=float(p[0]),
            p1=float(p[arm]),
            risk=float(x[0]),
        )
    return result


def completed(state):
    return [r for r in state["rows"] if r["wave"] <= len(state["waves"])]


def posterior(state):
    data = defaultdict(lambda: [[0, 0], [0, 0]])
    for row in completed(state):
        group = data[row["segment"], row["arm"]][int(row["sent"])]
        group[0] += row["retained"]
        group[1] += 1
    return data


def choose(profile, data, explore):
    # Beta posterior means with 12 prior observations anchored to the member's model scores.
    history = data[profile["segment"], profile["arm"]]
    base, treat = [(12 * profile[f"p{i}"] + wins) / (12 + n) for i, (wins, n) in enumerate(history)]
    net = (treat - base) * profile["value"] - profile["cost"]
    chance = explore / 200 if net <= 0 else 1 - explore / 200
    return chance, base, treat, net


def remaining(state, profiles, now):
    assigned = {r["id"] for r in state["rows"]}
    left = state["config"]["budget"] - sum(r["spent"] for r in state["rows"])
    pools = Counter()
    for key, p in profiles.items():
        if key in assigned:
            continue
        status = permitted(state, key, now)
        if status != "Granted":
            pools[status] += 1
        elif p["cost"] > left:
            pools["Over budget"] += 1
        else:
            pools["Eligible"] += 1
    return left, dict(pools)


def dispatch(state, profiles, now):
    if state["closed"] or state["paused"] or unresolved(state):
        raise Conflict("The campaign is closed, paused or awaiting incident review.")
    if any(r["retained"] is None for r in state["rows"]):
        raise Conflict("Wait for all prior outcomes before the next wave.")
    seen = {r["id"] for r in state["rows"]}
    config = state["config"]
    data = posterior(state)
    wave = len(state["waves"]) + 1
    left, _ = remaining(state, profiles, now)
    batch = []
    for member, p in profiles.items():
        if member in seen or permitted(state, member, now) != "Granted" or p["cost"] > left:
            continue
        prob, base, treat, net = choose(p, data, config["explore"])
        sent = draw(state["seed"], member, "allocation") < prob
        cost = p["cost"] if sent else 0
        left -= cost
        batch.append(
            dict(
                id=member,
                wave=wave,
                segment=p["segment"],
                arm=p["arm"],
                probability=prob,
                sent=sent,
                spent=cost,
                assigned=now,
                due=now + WINDOW,
                consent_until=state["grants"][member]["until"],
                retained=None,
                expected=treat if sent else base,
                baseline=base,
                treated=treat,
                predicted_net=net,
            )
        )
        if len(batch) >= config["batch"]:
            break
    if not batch:
        raise Conflict("No unassigned members with active permission fit the remaining budget.")
    state["rows"].extend(batch)
    return len(batch)


def investigate(batch):
    """Check forecast residuals and attribute the shortfall by disjoint member contexts."""
    groups = []
    n = len(batch)
    for context in CONTEXTS:
        rows = [r for r in batch if r["segment"] == context]
        if not rows:
            continue
        expected = sum(r["expected"] for r in rows)
        observed = sum(r["retained"] for r in rows)
        groups.append(
            dict(segment=context, n=len(rows), expected=expected, observed=observed, loss=expected - observed)
        )
    loss = sum(g["loss"] for g in groups)
    variance = sum(r["expected"] * (1 - r["expected"]) for r in batch)
    z = loss / math.sqrt(max(variance, 1e-9))
    groups.sort(key=lambda g: -g["loss"])
    alert = n >= 30 and z >= 3
    top = groups[0]
    message = (
        f"{top['segment']} accounts for the largest shortfall, {top['loss']:.1f} fewer retentions than forecast. Compare data completeness, contact quality and control outcomes before resuming."
        if alert
        else "Fewer than 30 outcomes. Evidence is limited."
        if n < 30
        else "No shortfall crossed the investigation threshold."
    )
    return dict(z=z, loss=loss, groups=groups, alert=alert, message=message, review=None)


def accept(state, results, profiles, now):
    if not isinstance(results, dict) or not 1 <= len(results) <= 300:
        raise InvalidInput("Provide a nonempty outcome batch.")
    pending = {r["id"]: r for r in state["rows"] if r["retained"] is None}
    for member, value in results.items():
        if type(value) is not int or value not in (0, 1):
            raise InvalidInput("Retention must be zero or one.")
        if member not in pending or pending[member]["due"] > now:
            raise Conflict("No outstanding mature assignment matches this member.")
    for member, value in results.items():
        pending[member].update(retained=value, recorded=now)
    if len(results) != len(pending):
        return False
    batch = [r for r in state["rows"] if r["wave"] == len(state["waves"]) + 1]
    # Contact propensity is the probability of taking the proposed action.
    # Off-policy baseline is always no contact. Subtract actual experimental spend.
    net = 0
    for r in batch:
        q0 = r["baseline"]
        y = r["retained"]
        control = q0 + (0 if r["sent"] else (y - q0) / (1 - r["probability"]))
        net += (y - control) * profiles[r["id"]]["value"] - r["spent"]
    state["waves"].append(
        dict(
            number=batch[0]["wave"],
            n=len(batch),
            sent=sum(r["sent"] for r in batch),
            spent=sum(r["spent"] for r in batch),
            retained=sum(r["retained"] for r in batch),
            expected=sum(r["expected"] for r in batch),
            net=net,
            finished=now,
            **investigate(batch),
        )
    )
    return True


def summarize(state, profiles, now):
    left, pools = remaining(state, profiles, now)
    rows = state["rows"]
    done = completed(state)
    pending = [r for r in rows if r["retained"] is None]
    data = posterior(state)
    contexts = []
    for (segment, arm), pairs in sorted(data.items()):
        group = [r for r in done if r["segment"] == segment and r["arm"] == arm]
        rates = [w / n if n else None for w, n in pairs]
        contexts.append(
            dict(
                segment=segment,
                arm=ARM[arm],
                contacted=pairs[1][1],
                control=pairs[0][1],
                contact_rate=rates[1],
                control_rate=rates[0],
                probability=sum(r["probability"] for r in group) / len(group),
            )
        )
    status = (
        "Closed"
        if state["closed"]
        else "Paused"
        if state["paused"]
        else "Review required"
        if unresolved(state)
        else "Awaiting feedback"
        if pending
        else "Complete"
        if len(rows) == len(profiles)
        else "Ready"
        if pools.get("Eligible")
        else "No eligible members"
    )
    return dict(
        status=status,
        config=state["config"],
        population=len(profiles),
        available=left,
        pools=pools,
        assigned=len(rows),
        inactive_grants=sum(permitted(state, r["id"], now) != "Granted" for r in rows),
        sent=sum(r["sent"] for r in rows),
        spent=state["config"]["budget"] - left,
        observed=len(rows) - len(pending),
        net=sum(w["net"] for w in state["waves"]),
        waves=state["waves"],
        pending=len(pending),
        due=pending[0]["due"] if pending else None,
        permission=dict(Counter(permitted(state, m, now) for m in profiles)),
        contexts=contexts,
        automatic=state["automatic"],
        paused=state["paused"],
        closed=state["closed"],
        blocked=unresolved(state),
    )


def ledger(state, profiles, now, query, offset=0, group="all"):
    if not isinstance(query, str) or not re.fullmatch("[Ee]?[0-9]{0,5}", query):
        raise InvalidInput("Enter a synthetic member ID.")
    if (
        type(offset) is not int
        or not 0 <= offset <= 6000
        or offset % 15
        or group not in ("all", "pending", "ready", "unknown", "assigned")
    ):
        raise InvalidInput("Check the page and filter.")
    index = {r["id"]: r for r in state["rows"]}
    matches = []
    for m in profiles:
        if query.upper() not in m:
            continue
        assignment = index.get(m)
        valid = permitted(state, m, now)
        if (
            group == "pending"
            and (not assignment or assignment["retained"] is not None)
            or group == "assigned"
            and not assignment
            or group == "ready"
            and (assignment or valid != "Granted")
            or group == "unknown"
            and valid != "Unknown"
        ):
            continue
        matches.append(m)
    offset = min(offset, max(0, (len(matches) - 1) // 15) * 15)
    return dict(
        offset=offset,
        total=len(matches),
        members=[
            dict(
                member=m,
                permission=permitted(state, m, now),
                action=ARM[profiles[m]["arm"]],
                expires=state["grants"].get(m, {}).get("until"),
                assignment=index.get(m),
            )
            for m in matches[offset : offset + 15]
        ],
    )


def run_demo(profiles, config, shock):
    """Fresh simulated outcomes only. Evaluation labels never enter the replay."""
    state = create(config, "pennant-demo-19")
    now = 1800000000
    for m in profiles:
        u = draw(state["seed"], m, "consent")
        if u < 0.08:
            continue
        access(state, m, u >= 0.18, 45 if u < 0.28 else 365, now)
    for wave in range(1, 9):
        if not remaining(state, profiles, now)[1].get("Eligible"):
            break
        n = dispatch(state, profiles, now)
        outcomes = {}
        for row in state["rows"][-n:]:
            m = row["id"]
            p = profiles[m]
            probability = p["p1"] if row["sent"] else p["p0"]
            if shock and wave == 3 and p["segment"] == "Inactive":
                probability = max(0, probability - 0.55)
            outcomes[m] = int(draw(state["seed"], m, "response") < probability)
        now += WINDOW
        accept(state, outcomes, profiles, now)
        if unresolved(state):
            break
    return state, now


class CommandCenter:
    def __init__(self, engine):
        self.engine, self.store, self.release = engine, engine.store, engine.release
        info, plan = engine.calculate({})
        self.example = features(engine, json.loads(engine.materialize(plan)), info["settings"])
        with self.store.db() as db:
            db.executescript(SCHEMA)

    def source(self, db):
        history = self.engine.log(db)
        if not history or history[0]["action"] not in ("approve", "resume", "pause"):
            return None, {}
        last = history[0]
        seq = self.engine.approval(db)
        queue = self.engine.queue(db, last["policy"])
        return dict(
            approval=seq, policy=last["policy"], active=last["action"] != "pause", settings=last["settings"]
        ), features(self.engine, queue, last["settings"])

    def audit(self, db, approval=None):
        sql = "SELECT approval,revision,actor,operation,recorded,details FROM campaign_events WHERE release=?"
        args = [self.release]
        if approval is not None:
            sql += " AND approval=?"
            args.append(approval)
        return [
            dict(r)
            for r in db.execute(
                sql + " ORDER BY approval DESC,revision DESC" + (" LIMIT 30" if approval is None else ""),
                args,
            )
        ]

    def overview(self, query="", offset=0, group="all"):
        with self.store.db() as db:
            database.lock(db, "policy:" + self.release)
            source, profiles = self.source(db)
            revision, state = self.engine.load_campaign(db, source["approval"]) if source else (0, None)
            events = self.audit(db)
            for item in events:
                item.pop("details")
            now = int(self.store.clock())
            if not state:
                state = create({}, "")
            summary = summarize(state, profiles, now)
            members = ledger(state, profiles, now, query, offset, group)
        live = self.engine.live.summary(False)
        return dict(
            source=source,
            revision=revision,
            summary=summary,
            **members,
            events=events,
            purpose=PURPOSE,
            now=now,
            limits=LIMITS,
            live=dict(
                samples=live["samples"],
                version=live["champion"],
                heartbeat=live["heartbeat"],
                signals=live["signals"][:4],
                incidents=[
                    dict(kind=i["signal"], detail=i["detail"]) for i in live["incidents"] if not i["closed"]
                ],
            ),
        )

    def demo(self, body):
        if (
            not isinstance(body, dict)
            or set(body) - {"config", "shock", "query", "offset", "group"}
            or not {"config", "shock", "query"} <= set(body)
            or type(body["shock"]) is not bool
        ):
            raise InvalidInput("Specify settings, disturbance and member search.")
        state, now = run_demo(self.example, body["config"], body["shock"])
        return dict(
            summary=summarize(state, self.example, now),
            **ledger(
                state, self.example, now, body["query"], body.get("offset", 0), body.get("group", "all")
            ),
            now=now,
        )

    def apply(self, state, profiles, operation, data, now, actor):
        if not isinstance(data, dict):
            raise InvalidInput("Supply an operation object.")
        if operation == "create":
            if state:
                raise Conflict("This approval already has a campaign.")
            state = create(data, secrets.token_hex(24))
            return state, encode(state["config"])
        if not state:
            raise Conflict("Create the campaign first.")
        if state["closed"] and operation not in ("consent", "feedback", "review"):
            raise Conflict("This campaign is closed.")
        if operation == "consent" and set(data) == {"member", "allowed", "days", "reference"}:
            member = data["member"]
            if (
                not isinstance(member, str)
                or member not in profiles
                or not isinstance(data["reference"], str)
                or not re.fullmatch("[A-Za-z0-9_-]{3,48}", data["reference"])
            ):
                raise InvalidInput("Use an approved member and an opaque evidence reference.")
            if state["closed"] and data["allowed"]:
                raise Conflict("Closed campaigns only accept withdrawals.")
            access(state, member, data["allowed"], data["days"], now)
            return state, encode(
                dict(member=member, purpose=PURPOSE, reference=data["reference"], **state["grants"][member])
            )
        if operation == "schedule" and set(data) == {"automatic"} and type(data["automatic"]) is bool:
            state["automatic"] = data["automatic"]
            return state, "Automatic next wave " + ("enabled" if state["automatic"] else "disabled")
        if operation == "advance" and not data:
            n = dispatch(state, profiles, now)
            return state, f"Wave {len(state['waves']) + 1} assigned {n} members"
        if operation == "feedback" and set(data) == {"results"}:
            complete = accept(state, data["results"], profiles, now)
            return state, encode(dict(results=data["results"], wave_completed=complete))
        if operation in ("pause", "resume", "close", "review") and set(data) == {"note"}:
            note = data["note"]
            if not isinstance(note, str) or not 5 <= len(note.strip()) <= 200:
                raise InvalidInput("A reason of 5 to 200 characters is required.")
            if operation == "review":
                if not unresolved(state):
                    raise Conflict("No investigation needs review.")
                state["waves"][-1]["review"] = dict(actor=actor, at=now, note=note.strip())
            elif operation == "close":
                state["closed"] = True
            else:
                if (operation == "pause") == state["paused"]:
                    raise Conflict("Campaign state changed.")
                state["paused"] = operation == "pause"
            return state, note.strip()
        raise InvalidInput("Check operation and input fields.")

    def command(self, body, actor):
        if (
            not isinstance(body, dict)
            or set(body) != {"token", "approval", "policy", "revision", "operation", "data"}
            or not isinstance(body["token"], str)
            or not re.fullmatch("[A-Za-z0-9_-]{12,80}", body["token"])
            or type(body["approval"]) is not int
            or type(body["revision"]) is not int
            or not isinstance(body["operation"], str)
        ):
            raise InvalidInput("Specify campaign, revision, operation and a unique request ID.")
        token, approval, op = body["token"], body["approval"], body["operation"]
        try:
            fingerprint = digest(encode([actor, body]))
        except (ValueError, UnicodeError) as exc:
            raise InvalidInput("Invalid command data.") from exc
        with self.store.db() as db:
            database.lock(db, "policy:" + self.release)
            prior = db.execute(
                "SELECT fingerprint,revision FROM campaign_events WHERE release=? AND token=?",
                (self.release, token),
            ).fetchone()
            if prior:
                if prior["fingerprint"] != fingerprint:
                    raise Conflict("Request ID already used for another decision.")
                return dict(revision=prior["revision"], duplicate=True)
            source, profiles = self.source(db)
            if not source or source["approval"] != approval or source["policy"] != body["policy"]:
                raise Conflict("Approval has changed. Refresh the command center.")
            revision, state = self.engine.load_campaign(db, approval)
            if revision != body["revision"]:
                raise Conflict("Campaign revision changed. Refresh before acting.")
            if not source["active"] and op in ("advance", "create", "resume"):
                raise Conflict("Decision studio has paused this policy.")
            now = int(self.store.clock())
            state, details = self.apply(state, profiles, op, body["data"], now, actor)
            if (
                op == "feedback"
                and state["automatic"]
                and source["active"]
                and not state["closed"]
                and not state["paused"]
                and not unresolved(state)
                and not any(r["retained"] is None for r in state["rows"])
                and remaining(state, profiles, now)[1].get("Eligible")
            ):
                count = dispatch(state, profiles, now)
                details = encode(dict(**json.loads(details), automatic_assignments=count))
            payload = encode(state)
            db.execute(
                """INSERT INTO campaigns VALUES(?,?,?,?,?,?) ON CONFLICT(release,approval)
                DO UPDATE SET revision=excluded.revision,body=excluded.body,checksum=excluded.checksum""",
                (self.release, approval, source["policy"], revision + 1, payload, digest(payload)),
            )
            db.execute(
                "INSERT INTO campaign_events VALUES(?,?,?,?,?,?,?,?,?)",
                (self.release, approval, revision + 1, token, fingerprint, actor, op, now, details),
            )
            self.store.event(db, actor, "Campaign " + op + " " + str(approval), 200)
            return dict(revision=revision + 1, duplicate=False)

    def export(self, approval, actor):
        with self.store.db() as db:
            database.lock(db, "policy:" + self.release)
            revision, state = self.engine.load_campaign(db, approval)
            if not state:
                raise InvalidInput("Unknown campaign.")
            source = db.execute(
                "SELECT policy,settings FROM policy_log WHERE release=? AND seq=? AND action='approve'",
                (self.release, approval),
            ).fetchone()
            events = self.audit(db, approval)
            if not source or len(events) != revision:
                raise Conflict("Incomplete audit history.")
            self.store.event(db, actor, "Campaign audit export " + str(approval), 200)
            return dict(
                release=self.release,
                purpose=PURPOSE,
                policy=source["policy"],
                approval=approval,
                economics=json.loads(source["settings"]),
                simulation=True,
                revision=revision,
                events=events,
                campaign={k: v for k, v in state.items() if k != "seed"},
            )


def register(app, center):
    @app.get("/api/command")
    def command_status():
        offset = request.args.get("offset", "0")
        if not re.fullmatch(r"[0-9]{1,4}", offset):
            raise InvalidInput("Invalid offset.")
        return center.overview(request.args.get("member", ""), int(offset), request.args.get("group", "all"))

    @app.post("/api/command/rehearsal")
    def command_rehearsal():
        return center.demo(request.get_json())

    @app.post("/api/command/change")
    def command_change():
        return center.command(request.get_json(), g.user["name"])

    @app.get("/api/command/audit/<int:approval>")
    def command_audit(approval):
        if g.user["role"] != "operator":
            return {"error": "Operator access required."}, 403
        if approval > 2**63 - 1:
            raise InvalidInput("Unknown campaign.")
        return Response(
            encode(center.export(approval, g.user["name"])),
            mimetype="application/json",
            headers={"Content-Disposition": f'attachment; filename="simulation-audit-{approval}.json"'},
        )
