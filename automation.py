"""Phase 18. Offline adaptive policies with a separate evaluation and approval boundary."""

import copy
import csv
import io
import json
import re
import tempfile
from pathlib import Path

import numpy as np
from flask import Response, g, request

import build_experiments as trial
import database
import delivery
from delivery import digest
from mlops import InvalidInput
from stream import Conflict, encode

SCHEMA = """
CREATE TABLE IF NOT EXISTS policy_log(
    release TEXT NOT NULL, seq INTEGER NOT NULL, policy TEXT NOT NULL, recorded INTEGER NOT NULL,
    actor TEXT NOT NULL, action TEXT NOT NULL, note TEXT NOT NULL, settings TEXT NOT NULL,
    PRIMARY KEY(release,seq));
CREATE TABLE IF NOT EXISTS policy_queue(
    release TEXT PRIMARY KEY, policy TEXT NOT NULL, body TEXT NOT NULL, checksum TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS campaigns(
    release TEXT, approval INTEGER, policy TEXT, revision INTEGER, body TEXT, checksum TEXT,
    PRIMARY KEY(release,approval));
"""
VERSION = "policy-18.1"
DEFAULT = dict(capacity=1500, value=80, restart=3, checkin=2, caution=1, mode="both")
BOUNDS = dict(capacity=(0, 6000), value=(0, 500), restart=(0, 100), checkin=(0, 100), caution=(0, 2))
ARM = trial.ARMS
FEATURES = (
    "Risk",
    "Tenure",
    "Recent workouts",
    "Previous workouts",
    "Inactivity",
    "Activity decline",
    "New membership",
)
BATCHES = (6000, 9000, 12000)


def unresolved(state):
    return any(w["alert"] and not w["review"] for w in state["waves"])


def validate(settings):
    if not isinstance(settings, dict) or set(settings) - DEFAULT.keys():
        raise InvalidInput("Use only the supported policy fields.")
    s = {**DEFAULT, **settings}
    for key, (lo, hi) in BOUNDS.items():
        if type(s[key]) is not int or not lo <= s[key] <= hi:
            raise InvalidInput(f"{key.title()} must be a whole number from {lo} to {hi}.")
    if s["mode"] not in ("both", "restart", "checkin"):
        raise InvalidInput("Choose a supported action set.")
    return s


def sample(rows):
    result = trial.Trial(
        np.array([r["synthetic_id"] for r in rows]),
        np.array([[float(r[k]) for k in trial.FEATURES] for r in rows]),
        np.array([ARM.index(r["assignment"]) for r in rows]),
        np.array([int(r["cancelled_day"] or 0) for r in rows]),
    )
    trial.validate(result)
    if not np.array_equal(result.retained, [int(r["retained_30d"]) for r in rows]):
        raise ValueError("Outcome mismatch")
    return result


def read_data(engine, root):
    meta = json.loads((root / "manifest.json").read_bytes())
    payload = (root / "trial.csv").read_bytes()
    if (
        meta["source"] != "synthetic"
        or meta["version"] != engine.version
        or meta["run"] != engine.ops.run
        or meta["features"] != list(trial.FEATURES)
        or meta["arms"] != list(ARM)
        or digest(payload.decode("utf8")) != meta["artifacts"]["trial.csv"]
    ):
        raise ValueError("Trial release mismatch")
    rows = list(csv.DictReader(io.StringIO(payload.decode("utf8"))))
    train = sample([r for r in rows if r["cohort"] == "train"])
    test = sample([r for r in rows if r["cohort"] == "evaluation"])
    if (
        len(rows) != 18000
        or len(train.ids) != 12000
        or len(test.ids) != 6000
        or set(train.ids) & set(test.ids)
        or not all(re.fullmatch("E[0-9]{5}", i) for i in test.ids)
    ):
        raise ValueError("Invalid trial split")
    return train, test, meta["artifacts"]["trial.csv"]


def learn(train, x, n):
    """Use nested, balanced training batches. Held-out outcomes never enter a fit."""
    use = np.sort(np.concatenate([np.flatnonzero(train.arm == a)[: n // 3] for a in range(3)]))
    subset = trial.Trial(train.ids[use], train.x[use], train.arm[use], train.cancelled_day[use])
    models = trial.fit_uplift(subset)
    p = trial.predict(models, x)
    variances = []
    contributions = []
    for arm, model in enumerate(models):
        z = subset.x[subset.arm == arm]

        def design(matrix, model=model):
            return np.column_stack((np.ones(len(matrix)), model[0].transform(matrix)))

        t = design(z)
        m = model.predict_proba(z)[:, 1]
        # Approximate unpenalized information at the fitted coefficients.
        covariance = np.linalg.pinv(t.T @ ((m * (1 - m))[:, None] * t))
        design_test = design(x)
        gradient = design_test * (p[:, arm] * (1 - p[:, arm]))[:, None]
        variances.append(np.einsum("ij,ij->i", gradient @ covariance, gradient))
        contributions.append((x - subset.x.mean(axis=0)) * (model[1].coef_[0] / model[0].scale_))
    variance = np.column_stack(variances)
    se = np.sqrt(np.maximum(variance[:, 1:] + variance[:, [0]], 0))
    drivers = np.stack([c - contributions[0] for c in contributions[1:]], axis=1)
    return p, se, drivers


def allocate(p, se, risk, ids, s):
    costs = np.array([s["restart"], s["checkin"]])
    gain = p[:, 1:] - p[:, [0]]
    score = (gain - se * s["caution"]) * s["value"] - costs
    if s["mode"] != "both":
        score[:, 1 if s["mode"] == "restart" else 0] = -np.inf
    preferred = score.argmax(axis=1)
    best = score[np.arange(len(ids)), preferred]
    order = np.lexsort((ids, -risk, -best))
    chosen = order[best[order] > 1e-9][: s["capacity"]]
    decisions = np.zeros(len(ids), dtype=int)
    decisions[chosen] = preferred[chosen] + 1
    return decisions, order, best, preferred + 1


def interval(values):
    n = len(values)
    estimate = float(values.sum())
    width = float(1.96 * values.std(ddof=1) * np.sqrt(n)) if n > 1 else None
    return dict(
        estimate=estimate,
        lower=estimate - width if width is not None else None,
        upper=estimate + width if width is not None else None,
    )


def evaluate(test, p, actions, s):
    """Doubly robust policy contrast against no outreach with known randomization."""
    index = np.arange(len(actions))
    mu = p[index, actions]
    delta = mu - p[:, 0]
    correction = 3 * (test.retained - p[index, test.arm])
    dr = delta + correction * ((test.arm == actions).astype(int) - (test.arm == 0).astype(int))
    costs = np.array([0, s["restart"], s["checkin"]])[actions]
    net = dr * s["value"] - costs
    return dict(
        contacts=int(np.count_nonzero(actions)),
        counts=np.bincount(actions, minlength=3).tolist(),
        spend=int(costs.sum()),
        forecast=float(delta.sum() * s["value"] - costs.sum()),
        expected=float(delta.sum()),
        matched=int(np.count_nonzero((actions > 0) & (actions == test.arm))),
        controls=int(np.count_nonzero((actions > 0) & (test.arm == 0))),
        net=interval(net),
        retained=interval(dr),
    ), net


def evidence(test, p):
    observed = test.retained
    means = [observed[test.arm == a].mean() for a in range(3)]
    groups = []
    for a, name in enumerate(ARM):
        mask = test.arm == a
        n = int(mask.sum())
        gap = float(means[a] - means[0])
        # Two simultaneous contrasts with Bonferroni-adjusted normal intervals.
        width = float(2.2414 * np.sqrt(sum(means[j] * (1 - means[j]) / n for j in (0, a)))) if a else 0
        groups.append(
            dict(
                name=name,
                n=n,
                rate=float(means[a]),
                lift=gap,
                lower=gap - width,
                upper=gap + width,
                brier=float(np.mean((observed[mask] - p[mask, a]) ** 2)),
            )
        )
    return groups


TRIAL_PATH = Path(__file__).resolve().parent / "data/phase13"


class Automation:
    def __init__(self, engine, live, root=TRIAL_PATH):
        self.store, self.live = engine.store, live
        train, self.test, checksum = read_data(engine, root)
        self.release = digest(encode([VERSION, engine.release, checksum]))[:24]
        self.fits = [learn(train, self.test.x, n) for n in BATCHES]
        self.ids = self.test.ids
        self.risk = self.test.x[:, 0]
        self.trial = evidence(self.test, self.fits[-1][0])
        reference = json.loads((root / "experiment.json").read_bytes())["rows"]
        if [r["id"] for r in reference] != self.ids.tolist() or not np.allclose(
            self.fits[-1][0], np.array([r["p"] for r in reference]), rtol=0, atol=1e-7
        ):
            raise ValueError("Rebuilt trial predictions disagree")
        with self.store.db() as db:
            db.executescript(SCHEMA)

    def calculate(self, settings):
        s = validate(settings)
        stages = []
        previous = None
        for size, (p, se, _) in zip(BATCHES, self.fits, strict=True):
            actions, order, best, preferred = allocate(p, se, self.risk, self.ids, s)
            result, net = evaluate(self.test, p, actions, s)
            stages.append(
                dict(
                    size=size,
                    changed=int(np.count_nonzero(actions != previous)) if previous is not None else None,
                    **result,
                )
            )
            previous = actions
        # Reference uses the same contact count, then chooses the same preferred arm for the highest risks.
        risk_first = np.zeros_like(actions)
        high = np.lexsort((self.ids, -self.risk))[: result["contacts"]]
        risk_first[high] = preferred[high]
        reference, other = evaluate(self.test, p, risk_first, s)
        identifier = digest(encode([self.release, s, self.materialize((actions, order))]))[:24]
        support = []
        for arm in (1, 2):
            target = actions == arm
            support.append(
                dict(
                    name=ARM[arm],
                    selected=int(target.sum()),
                    matched=int(np.count_nonzero(target & (self.test.arm == arm))),
                    controls=int(np.count_nonzero(target & (self.test.arm == 0))),
                    net=interval(np.where(target, net, 0.0)),
                )
            )
        reasons = []
        if min(result["controls"], result["matched"]) < 50:
            reasons.append("Require at least 50 matched treatment and 50 control observations on the list.")
        for part in support:
            if part["selected"] and min(part["controls"], part["matched"]) < 30:
                reasons.append(
                    f"{part['name']} needs at least 30 matched assignments and 30 controls among its recipients."
                )
        if result["net"]["lower"] <= 0:
            reasons.append("The lower net estimate must exceed zero against no contact.")
        info = dict(
            id=identifier,
            settings=s,
            stages=stages,
            current=result,
            reference=reference,
            support=support,
            difference=interval(net - other),
            blocks=reasons,
        )
        return info, (actions, order, best, preferred)

    def report(self, settings):
        info, (_, order, _, _) = self.calculate(settings)
        s = info["settings"]
        curve = []
        p, se, _ = self.fits[-1]
        for cap in sorted({0, 250, 500, 1000, 1500, 2000, 3000, 4500, 6000, s["capacity"]}):
            a, *_ = allocate(p, se, self.risk, self.ids, dict(s, capacity=cap))
            result, _ = evaluate(self.test, p, a, s)
            curve.append(
                dict(cap=cap, contacts=result["contacts"], forecast=result["forecast"], **result["net"])
            )
        a = info["current"]
        diff = info["difference"]
        count = a["contacts"]
        statements = [
            f"The model selects {count:,} of 6,000 simulated members at a cost of £{a['spend']:,}. "
            + (
                f"{s['capacity'] - count:,} slots remain unused because no other action clears the adjusted value threshold."
                if s["capacity"] > count
                else "The contact limit is binding."
                if count
                else "The contact limit is zero."
            ),
            f"The randomized holdout estimates £{a['net']['estimate']:,.0f} net versus no contact. "
            + (
                "The evidence checks passed for a simulation."
                if not info["blocks"]
                else "Keep this policy under review."
            ),
            (
                "The paired interval favors personalized targeting."
                if diff["lower"] > 0
                else "The paired interval favors risk-first targeting."
                if diff["upper"] < 0
                else "The paired interval gives no clear winner over risk-first targeting."
            ),
            f"The last 3,000 training records changed {info['stages'][-1]['changed']:,} decisions on the same cohort.",
        ]
        return dict(
            **info,
            curve=curve,
            insights=statements,
            trial=self.trial,
            first=str(self.ids[order[0]]),
            release=self.release,
            version=VERSION,
        )

    def choices(self, settings, search="", group="all", page=0):
        if (
            group not in ("all", "restart", "checkin", "hold")
            or type(page) is not int
            or not 0 <= page < 600
            or not isinstance(search, str)
            or not re.fullmatch("[Ee]?[0-9]{0,5}", search)
        ):
            raise InvalidInput("Check the member ID, action and page.")
        info, (actions, order, best, preferred) = self.calculate(settings)
        p, se, drivers = self.fits[-1]
        prior = [allocate(p0, se0, self.risk, self.ids, info["settings"])[0] for p0, se0, _ in self.fits[:-1]]
        match = {"hold": 0, "restart": 1, "checkin": 2}.get(group)
        matches = [
            int(i) for i in order if (match is None or actions[i] == match) and search.upper() in self.ids[i]
        ]
        rows = []
        for i in matches[page * 10 : page * 10 + 10]:
            a = int(preferred[i])
            effect = drivers[i, a - 1]
            k = int(abs(effect).argmax())
            reason = (
                ("Below the adjusted value threshold" if best[i] <= 1e-9 else "Outside contact capacity")
                if not actions[i]
                else "Highest positive adjusted value"
            )
            rows.append(
                dict(
                    id=str(self.ids[i]),
                    action=int(actions[i]),
                    history=[int(arr[i]) for arr in [*prior, actions]],
                    preferred=a,
                    risk=float(self.risk[i]),
                    features=self.test.x[i, :4].tolist(),
                    probabilities=p[i].tolist(),
                    se=se[i].tolist(),
                    score=float(best[i]),
                    driver=FEATURES[k],
                    contribution=float(effect[k]),
                    reason=reason,
                )
            )
        return dict(id=info["id"], rows=rows, total=len(matches), page=page)

    def monitor(self):
        live = self.live.summary(False)
        with self.store.db() as db:
            state = self.live.state(db)
            records = self.live.training(db, self.live.now())
            fresh = sum(r["recorded"] > (state["last_fit"] or 0) for r in records)
            positive = sum(r["outcome"] for r in records)
        gates = [
            dict(name=label, actual=actual, need=need)
            for label, actual, need in (
                ("Mature subscribers", len(records), 80),
                ("Fresh labels", fresh, 40),
                ("Churned", positive, 10),
                ("Retained", len(records) - positive, 10),
            )
        ]
        status = (
            "Worker overdue"
            if not live["heartbeat"] or live["at"] - live["heartbeat"] > 60
            else "Shadow review"
            if live["comparison"]
            else "Waiting for labels"
            if any(g["actual"] < g["need"] for g in gates)
            else "Ready for next cycle"
        )
        return dict(
            gates=gates,
            status=status,
            champion=live["champion"],
            heartbeat=live["heartbeat"],
            stats=live["stats"],
            incidents=sum(not i["closed"] for i in live["incidents"]),
            comparison=live["comparison"],
        )

    def approval(self, db):
        return db.execute(
            "SELECT max(seq) FROM policy_log WHERE release=? AND action='approve'", (self.release,)
        ).fetchone()[0]

    def load_campaign(self, db, approval):
        saved = db.execute(
            "SELECT * FROM campaigns WHERE release=? AND approval=?", (self.release, approval)
        ).fetchone()
        if not saved:
            return 0, None
        if digest(saved["body"]) != saved["checksum"]:
            raise Conflict("Campaign failed its integrity check.")
        return saved["revision"], json.loads(saved["body"])

    def log(self, db):
        history = [
            dict(row)
            for row in db.execute(
                "SELECT seq,actor,policy,recorded,action,note,settings FROM policy_log WHERE release=? ORDER BY seq DESC LIMIT 30",
                (self.release,),
            )
        ]
        for row in history:
            row["settings"] = json.loads(row["settings"])
        return history

    def status(self):
        with self.store.db() as db:
            history = self.log(db)
        return dict(
            history=history,
            seq=history[0]["seq"] if history else 0,
            release=self.release,
            monitor=self.monitor(),
        )

    def materialize(self, plan):
        a, order, *_ = plan
        return encode([[str(self.ids[i]), ARM[int(a[i])]] for i in order if a[i]])

    def transition(self, body, user):
        if (
            not isinstance(body, dict)
            or set(body) != {"settings", "id", "seq", "note", "action"}
            or type(body["seq"]) is not int
            or not isinstance(body["note"], str)
            or not 5 <= len(body["note"].strip()) <= 300
            or body["action"] not in ("submit", "approve", "reject", "pause", "resume", "retire", "withdraw")
        ):
            raise InvalidInput("Provide a valid decision, revision and a reason of 5 to 300 characters.")
        info, plan = self.calculate(body["settings"])
        key = info["id"]
        if body["id"] != key:
            raise Conflict("The decision list changed. Recalculate before review.")
        actor, action = user["name"], body["action"]
        if user["role"] != "operator" and not (
            user["role"] == "analyst" and action in ("submit", "withdraw")
        ):
            return {"error": "Operator access required."}, 403
        with self.store.db() as db:
            database.lock(db, "policy:" + self.release)
            history = self.log(db)
            last = history[0] if history else None
            seq = last["seq"] if last else 0
            if seq != body["seq"]:
                raise Conflict("A newer decision exists. Refresh the review history.")
            state = last["action"] if last else "none"
            allowed = {
                "submit": ("approve", "reject", "withdraw"),
                "approve": ("pause", "retire"),
                "resume": ("pause", "retire"),
                "pause": ("resume", "retire"),
            }.get(state, ("submit",))
            if action not in allowed or (action != "submit" and last["policy"] != key):
                raise Conflict("This action does not match the current proposal.")
            if action in ("approve", "reject") and actor == last["actor"]:
                return {"error": "A different operator must review this submission."}, 403
            if action == "withdraw" and actor != last["actor"]:
                return {"error": "Only the submitter may withdraw."}, 403
            if action in ("submit", "approve", "resume") and info["blocks"]:
                raise Conflict("This policy does not meet the simulation evidence checks.")
            if action == "approve":
                data = self.materialize(plan)
                db.execute(
                    "INSERT INTO policy_queue VALUES(?,?,?,?)", (self.release, key, data, digest(data))
                )
            if action == "resume":
                self.queue(db, key)
            if action == "retire":
                # Retirement removes the queue needed to validate feedback. Use the
                # same lock as assignment so no new wave can slip past this check.
                _, campaign = self.load_campaign(db, self.approval(db))
                if campaign and any(r["retained"] is None for r in campaign["rows"]):
                    raise Conflict("Finish pending feedback in Campaign command before retiring. "
                                   "Pause the policy to stop new assignments immediately.")
                if campaign and unresolved(campaign):
                    raise Conflict("Review the open investigation in Campaign command before retiring.")
                db.execute("DELETE FROM policy_queue WHERE release=?", (self.release,))
            db.execute(
                "INSERT INTO policy_log VALUES(?,?,?,?,?,?,?,?)",
                (
                    self.release,
                    seq + 1,
                    key,
                    int(self.store.clock()),
                    actor,
                    action,
                    body["note"].strip(),
                    encode(info["settings"]),
                ),
            )
            self.store.event(db, actor, "Policy " + action + " " + key, 201)
        return {"seq": seq + 1, "action": action, "id": key}, 201

    def rehearse(self, settings):
        report = self.report(settings)
        if report["blocks"]:
            raise Conflict("Choose a scenario that passes the evidence checks.")
        with tempfile.TemporaryDirectory() as folder:
            demo = copy.copy(self)
            demo.store = delivery.Store(folder, None, "rehearsal", self.release)
            with demo.store.db() as db:
                db.executescript(SCHEMA)
            steps = []
            for seq, action in enumerate(("submit", "approve", "pause", "resume", "retire")):
                user = dict(
                    name="simulated_reviewer" if seq else "simulated_planner",
                    role="operator" if seq else "analyst",
                )
                body = dict(
                    id=report["id"], settings=settings, seq=seq, note="Isolated rehearsal", action=action
                )
                result, code = demo.transition(body, user)
                if code != 201:
                    raise Conflict("Rehearsal failed.")
                try:
                    n = len(demo.export(report["id"]).splitlines()) - 1
                except Conflict:
                    n = 0
                if n != (report["current"]["contacts"] if action in ("approve", "resume") else 0):
                    raise Conflict("Unexpected simulation state.")
                steps.append(dict(action=action, actor=user["name"], available=n))
        return dict(id=report["id"], steps=steps)

    def queue(self, db, key):
        row = db.execute(
            "SELECT body,checksum FROM policy_queue WHERE release=? AND policy=?", (self.release, key)
        ).fetchone()
        if not row or digest(row["body"]) != row["checksum"]:
            raise Conflict("Simulation queue unavailable or damaged.")
        return json.loads(row["body"])

    def export(self, key):
        with self.store.db() as db:
            database.lock(db, "policy:" + self.release)
            history = self.log(db)
            if (
                not history
                or history[0]["policy"] != key
                or history[0]["action"] not in ("approve", "resume")
            ):
                raise Conflict("Only an active simulation queue can be exported.")
            rows = self.queue(db, key)
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(["source", "policy", "rank", "synthetic_member", "action"])
        for rank, (member, arm) in enumerate(rows, 1):
            writer.writerow(["simulation", key, rank, member, arm])
        return stream.getvalue()


def register(app, engine):
    @app.get("/api/automation")
    def automation_status():
        return dict(**engine.status(), defaults=DEFAULT, arms=ARM, bounds=BOUNDS)

    @app.post("/api/automation/report")
    def automation_report():
        return engine.report(request.get_json())

    @app.post("/api/automation/choices")
    def automation_choices():
        body = request.get_json()
        if not isinstance(body, dict) or set(body) != {"settings", "search", "group", "page"}:
            raise InvalidInput("Specify the policy, search, action and page.")
        return engine.choices(**body)

    @app.post("/api/automation/transition")
    def automation_transition():
        return engine.transition(request.get_json(), g.user)

    @app.post("/api/automation/rehearsal")
    def automation_rehearsal():
        return engine.rehearse(request.get_json())

    @app.get("/api/automation/queue/<key>")
    def automation_queue(key):
        if g.user["role"] != "operator":
            return {"error": "Operator access required."}, 403
        return Response(
            engine.export(key),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="simulation-{key}.csv"'},
        )
