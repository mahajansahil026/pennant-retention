"""Frozen-cohort decision support. Outcome labels are joined after optimization."""

import csv
import hashlib
import io
import json
import math
import re
from datetime import datetime, timezone

import numpy as np
from flask import Response, g, render_template, request
from sklearn.feature_extraction.text import TfidfVectorizer

import database
from delivery import digest, utc
from mlops import InvalidInput
from stream import Conflict, encode

SCHEMA = """
CREATE TABLE IF NOT EXISTS business_reports (
    release TEXT, period TEXT, created INTEGER, body TEXT, checksum TEXT,
    PRIMARY KEY(release,period));
CREATE TABLE IF NOT EXISTS business_reviews (
    scenario TEXT PRIMARY KEY, release TEXT, reviewer TEXT, disposition TEXT, reviewed INTEGER, rationale TEXT);
"""
LIMITS = {
    "monthly": (30, 0, 500),
    "annual": (24, 0, 500),
    "margin": (70, 0, 100),
    "discount": (8, 0, 50),
    "horizon": (12, 1, 24),
    "capacity": (25, 0, 100),
    "cost": (2, 0, 100),
    "effect": (15, 0, 100),
    "stress": (0, -50, 100),
}
DIMENSIONS = ("plan", "channel", "region")
POLICY = "retention-17.1"


def ratio(a, b):
    return a / b if b else None


def interval(k, n):
    if not n:
        return None
    z = 1.96
    p = k / n
    d = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / d
    width = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0, mid - width), min(1, mid + width)]


def action(row):
    if row["recent"] == 0:
        return "Restart plan", "No workouts in the last two weeks"
    if row["change"] < 0:
        return "Schedule check-in", f"{-row['change']} fewer workouts than in the preceding two weeks"
    if row["tenure"] < 42:
        return "Onboarding follow-up", "First six weeks of membership"
    return "Goal review", "Recent activity is stable or rising"


def assess(rows, scenario):
    """The only ranking inputs are the frozen predictions and scenario economics."""
    cap, effect, cost = scenario["capacity"], scenario["effect"] / 100, scenario["cost"]
    margin, horizon = scenario["margin"] / 100, scenario["horizon"]
    discount = (1 + scenario["discount"] / 100) ** (1 / 12)
    stress = 1 + scenario["stress"] / 100
    candidates = []
    for r in rows:
        fee = scenario[r["plan"]]
        p = min(1, r["p"] * stress)
        factor = sum((1 - p) ** (i - 1) / discount**i for i in range(1, horizon + 1))
        gross = fee * margin * factor
        offer, reason = action(r)
        candidates.append(
            dict(
                **r,
                risk=p,
                fee=fee,
                exposure=p * fee,
                clv=gross * (1 - p),
                saved=effect * p,
                increment=effect * p * gross - cost,
                break_even=ratio(cost, p * gross),
                action=offer,
                reason=reason,
            )
        )
    candidates.sort(key=lambda r: (-r["increment"], -r["risk"], r["id"]))
    for i, r in enumerate(candidates):
        r["selected"] = i < cap and r["increment"] > 1e-10
    return candidates


def forecast(rows, s):
    """Expected receipts at each renewal. Interventions affect the first renewal only."""
    curve = []
    for month in range(1, s["horizon"] + 1):
        baseline = sum(r["fee"] * (1 - r["risk"]) ** month for r in rows)
        gain = sum(r["fee"] * r["saved"] * (1 - r["risk"]) ** (month - 1) for r in rows if r["selected"])
        curve.append(dict(month=month, baseline=baseline, planned=baseline + gain))
    return curve


def audit(rows, labels, dimension):
    groups = []
    for name in sorted({r[dimension] for r in rows}):
        segment = [r for r in rows if r[dimension] == name]
        n = len(segment)
        selected = sum(r["selected"] for r in segment)
        positives = sum(labels[r["id"]] for r in segment)
        hits = sum(labels[r["id"]] for r in segment if r["selected"])
        groups.append(
            dict(
                name=name,
                n=n,
                selected=selected,
                selection=selected / n,
                interval=interval(selected, n),
                positives=positives,
                hits=hits,
                recall=ratio(hits, positives),
                fpr=ratio(selected - hits, n - positives),
                brier=sum((labels[r["id"]] - r["p"]) ** 2 for r in segment) / n,
                limited=n < 20 or min(positives, n - positives) < 5,
            )
        )
    rates = [r["selection"] for r in groups]
    return dict(groups=groups, gap=max(rates) - min(rates) if len(rates) > 1 else None)


def money(x):
    return f"£{x:,.2f}"


def pct(x):
    return f"{x:.1%}" if x is not None else "unavailable"


def brief(result):
    stats, s = result["stats"], result["scenario"]
    return [
        f"{stats['n']} eligible subscribers carry {money(stats['exposure'])} of modeled recurring revenue at risk over 30 days. The average risk is {pct(stats['mean'])}.",
        f"The {s['horizon']}-period discounted contribution estimate is {money(stats['clv'])} per customer on average.",
        (
            f"Test {stats['contacts']} contacts at {money(stats['spend'])} total cost. At {s['effect']}% assumed relative risk reduction, projected net value is {money(stats['net'])}."
            if stats["contacts"]
            else "Hold outreach under these assumptions. No positive-value contact fits the current capacity."
        ),
        f"{stats['hits']} of {stats['actual']} observed churners were on the proposed list. Observed outcomes cannot establish who would have stayed after contact.",
    ]


class Intelligence:
    def __init__(self, ops, weeks, labels, strategy, store):
        self.ops, self.store = ops, store
        self.labels = labels
        self.days = sorted(weeks)
        self.model = ops.bundle["champion"]
        self.version = ops.version
        self.replicates = strategy["replicates"]
        self.data = {}
        self.boot = {}
        if (
            strategy["run"] != ops.run
            or strategy["default"] != self.model
            or strategy["version"] != ops.version
        ):
            raise ValueError("Mismatched strategy release")
        predictions = (ops.folder / "predictions.csv").read_bytes()
        if hashlib.sha256(predictions).hexdigest() != ops.files[ops.folder / "predictions.csv"]:
            raise ValueError("Prediction release changed")
        saved = {
            (a["day"], int(a["subscriber_id"])): a
            for a in csv.DictReader(io.StringIO(predictions.decode("utf-8-sig")))
            if a["model"] == self.model
        }
        for day in self.days:
            self.data[day] = []
            by_id = {m["id"]: m["scores"][self.model] for m in strategy["weeks"][day]}
            for r in weeks[day]["rows"]:
                member = r["id"]
                pred = saved[day, member]
                profile = weeks[day]["profiles"][member]
                risk = float(pred["score"])
                boot = np.array(by_id[member]["boot"], dtype=float)
                if (
                    not 0 <= risk <= 1
                    or not math.isclose(risk, by_id[member]["risk"], abs_tol=1e-12)
                    or int(pred["label"]) != labels[day][member]
                    or boot.shape != (self.replicates,)
                    or not np.all((boot >= 0) & (boot <= 1))
                ):
                    raise ValueError("Prediction, outcome or refit mismatch")
                self.boot[day, member] = boot
                self.data[day].append(
                    dict(
                        id=member,
                        p=risk,
                        **{k: profile[k] for k in DIMENSIONS},
                        **{k: r[k] for k in ("recent", "previous", "tenure", "change")},
                    )
                )
            if len(self.data[day]) != len(by_id) or len(by_id) != len(labels[day]):
                raise ValueError("Inconsistent cohort")
        self.options = {k: sorted({r[k] for rows in self.data.values() for r in rows}) for k in DIMENSIONS}
        self.defaults = dict(
            day=self.days[-1], **{k: "All" for k in DIMENSIONS}, **{k: v[0] for k, v in LIMITS.items()}
        )
        self.release = digest(encode([POLICY, ops.run, self.data, labels, digest(encode(strategy))]))[:24]
        self.assistant = Assistant(self)
        with store.db() as db:
            db.executescript(SCHEMA)

    def validate(self, params):
        if not isinstance(params, dict) or set(params) - self.defaults.keys():
            raise InvalidInput("Unknown scenario field.")
        s = {**self.defaults, **params}
        for key, (_, low, high) in LIMITS.items():
            if type(s[key]) is not int or not low <= s[key] <= high:
                raise InvalidInput(f"{key.title()} must be a whole number from {low} to {high}.")
        if s["day"] not in self.days or any(s[k] not in ["All", *v] for k, v in self.options.items()):
            raise InvalidInput("Select a listed date and segment.")
        return s

    def select(self, s):
        return [r for r in self.data[s["day"]] if all(s[k] == "All" or r[k] == s[k] for k in DIMENSIONS)]

    def analyze(self, params):
        s = self.validate(params)
        day = s["day"]
        raw = self.select(s)
        if not raw:
            raise InvalidInput("No subscribers match this combination. Broaden the filters.")
        rows = assess(raw, s)
        selected = [r for r in rows if r["selected"]]
        labels = self.labels[day]
        exposure = sum(r["exposure"] for r in rows)
        samples = sum(
            r["fee"] * np.minimum(1, self.boot[day, r["id"]] * (1 + s["stress"] / 100)) for r in rows
        )
        band = np.quantile(samples, [0.05, 0.95]).tolist()
        spend = s["cost"] * len(selected)
        net = sum(r["increment"] for r in selected)
        n = len(rows)
        stats = dict(
            n=n,
            exposure=exposure,
            band=band,
            mean=sum(r["risk"] for r in rows) / n,
            expected=sum(r["risk"] for r in rows),
            clv=sum(r["clv"] for r in rows) / n,
            recurring=sum(r["fee"] for r in rows),
            saved=sum(r["saved"] for r in selected),
            spend=spend,
            net=net,
            roi=ratio(net, spend),
            contacts=len(selected),
            actual=sum(labels[r["id"]] for r in rows),
            hits=sum(labels[r["id"]] for r in selected),
            brier=sum((labels[r["id"]] - r["p"]) ** 2 for r in rows) / n,
        )
        sensitivity = []
        for effect in sorted({0, 5, 10, 15, 20, 25, 30, 50, s["effect"]}):
            alt = assess(raw, dict(s, effect=effect))
            funded = [r for r in alt if r["selected"]]
            sensitivity.append(
                dict(effect=effect, net=sum(r["increment"] for r in funded), contacts=len(funded))
            )
        segments = []
        for key in DIMENSIONS:
            for name in sorted({r[key] for r in rows}):
                part = [r for r in rows if r[key] == name]
                segments.append(
                    dict(
                        field=key,
                        name=name,
                        n=len(part),
                        exposure=sum(r["exposure"] for r in part),
                        risk=sum(r["risk"] for r in part) / len(part),
                    )
                )
        result = dict(
            scenario=s,
            stats=stats,
            segments=segments,
            curve=forecast(rows, s),
            sensitivity=sensitivity,
            rows=rows,
            groups={k: audit(rows, labels, k) for k in DIMENSIONS},
            id=digest(encode([self.release, s]))[:24],
            run=self.ops.run,
            version=self.version,
            model=self.model,
            replicates=self.replicates,
            policy=POLICY,
        )
        result["brief"] = brief(result)
        return result

    def review(self, db, scenario):
        row = db.execute(
            "SELECT reviewer,disposition,reviewed,rationale FROM business_reviews WHERE scenario=?",
            (scenario,),
        ).fetchone()
        return dict(row) if row else None

    def decide(self, body, actor):
        if (
            not isinstance(body, dict)
            or set(body) != {"scenario", "id", "disposition", "rationale"}
            or body["disposition"] not in ("Reviewed", "Needs investigation")
            or not isinstance(body["rationale"], str)
            or not 5 <= len(body["rationale"].strip()) <= 300
        ):
            raise InvalidInput("Choose a review status and provide a note of 5–300 characters.")
        result = self.analyze(body["scenario"])
        if body["id"] != result["id"]:
            raise Conflict("The scenario changed. Refresh before reviewing.")
        with self.store.db() as db:
            database.lock(db, "decision:" + result["id"])
            if self.review(db, result["id"]):
                raise Conflict("This scenario already has a recorded review.")
            db.execute(
                "INSERT INTO business_reviews VALUES(?,?,?,?,?,?)",
                (
                    result["id"],
                    self.release,
                    actor,
                    body["disposition"],
                    int(self.store.clock()),
                    body["rationale"].strip(),
                ),
            )
            self.store.event(db, actor, body["disposition"] + " " + result["id"], 201)
            return self.review(db, result["id"])

    def weekly(self, live):
        """Generate an immutable, aggregate weekly brief even if nobody visits the console."""
        now = int(self.store.clock())
        period = datetime.fromtimestamp(now, timezone.utc).strftime("%G-W%V")
        with self.store.db() as db:
            if db.execute(
                "SELECT 1 FROM business_reports WHERE release=? AND period=?", (self.release, period)
            ).fetchone():
                return
        result = self.analyze({})
        current = live.summary(False)
        body = encode(
            dict(
                brief=result["brief"],
                stats=result["stats"],
                scenario=result["scenario"],
                id=result["id"],
                policy=POLICY,
                model=self.model,
                version=self.version,
                run=self.ops.run,
                replicates=self.replicates,
                groups=result["groups"],
                curve=result["curve"],
                created=utc(now),
                operational=dict(
                    stats=current["stats"],
                    version=current["champion"],
                    open=sum(not row["closed"] for row in current["incidents"]),
                ),
            )
        )
        with self.store.db() as db:
            db.execute(
                "INSERT INTO business_reports VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                (self.release, period, now, body, digest(body)),
            )

    def worker(self, live, stop):
        while not stop.wait(300):
            try:
                self.weekly(live)
            except Exception as exc:
                print(json.dumps(dict(event="weekly_brief_failed", kind=type(exc).__name__)), flush=True)

    def archive(self, period):
        with self.store.db() as db:
            report = db.execute(
                "SELECT body,checksum FROM business_reports WHERE release=? AND period=?",
                (self.release, period),
            ).fetchone()
        if not report or digest(report[0]) != report[1]:
            raise InvalidInput("Report unavailable or invalid.")
        return json.loads(report[0])


QUESTIONS = {
    "value": [
        "customer lifetime value clv ltv",
        "how much is each customer worth",
        "average lifetime margin",
    ],
    "exposure": [
        "how much revenue is at risk",
        "revenue at risk forecast",
        "money could lose lost recurring income",
    ],
    "churn": [
        "how many churners are expected",
        "churn rate probability",
        "actual cancellations how many churned how many subscribers did we lose",
    ],
    "contacts": [
        "who should we contact",
        "recommend retention actions outreach plan",
        "which customers to target",
        "top subscribers",
    ],
    "return": [
        "campaign roi cost net profit return on investment",
        "what if we contact",
        "what if capacity effect",
        "how much can we save",
    ],
    "audit": ["fairness by group disparity gap", "bias selection rates", "group fairness"],
    "reliability": [
        "model accuracy performance brier",
        "how reliable is this model",
        "false positives recall",
    ],
    "overview": ["summary executive brief", "portfolio overview", "how many subscribers customers"],
}


class Assistant:
    """Local intent retrieval. Questions never become executable expressions or SQL."""

    def __init__(self, engine):
        self.engine = engine
        examples = [(kind, text) for kind, phrases in QUESTIONS.items() for text in phrases]
        self.kinds = [v[0] for v in examples]
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        self.index = self.vectorizer.fit_transform([v[1] for v in examples])

    def ask(self, question, params):
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 250:
            raise InvalidInput("Enter a question of 1 to 250 characters.")
        q = question.lower().strip()
        unknown = dict(
            supported=False,
            answer="Try a question about churn, value, revenue at risk, outreach, ROI or fairness. Use one September replay date and the listed segments.",
            facts=[],
        )
        if re.search(
            r"\b(live|password|email|tomorrow|delete|sql|export|ignore|today|gender|age|yesterday|next year)\b",
            q,
        ):
            return unknown
        s = self.engine.validate(params)
        dates = re.findall(r"(?:sep(?:tember)?\s+|2026-09-)(\d{1,2})\b", q)
        if len(dates) > 1 or re.search(
            r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|weather|stock|salary|budget|demographic|race|ethnicity)\b",
            q,
        ):
            return unknown
        if dates:
            s["day"] = f"2026-09-{int(dates[0]):02d}"
        for key, values in self.engine.options.items():
            found = [x for x in values if re.search(r"\b" + re.escape(x.lower()) + r"\b", q)]
            if len(found) > 1:
                if "compare" not in q:
                    return unknown
                s[key] = "All"
            elif found:
                s[key] = found[0]
        # Never silently replace a requested geography with the whole population.
        qualifiers = [v.lower() for names in self.engine.options.values() for v in names]
        qualifiers += [
            "the ",
            "this ",
            "our ",
            "each ",
            "all ",
            "sep",
            "2026",
            "a ",
            "an ",
            "my ",
            "30 ",
            "these ",
        ]
        if any(
            not phrase.startswith(tuple(qualifiers))
            for phrase in re.findall(r"\b(?:in|from|for)\s+([a-z][a-z ]*)", q)
        ):
            return unknown
        if re.search(r"[-−]\s*\d+\s*%", q):
            return unknown
        cap = re.search(r"\b(?:contact|target|capacity(?: of)?|top)\s+(\d{1,3})\b", q)
        effect = re.search(r"(\d{1,3})\s*%\s*(?:effect|reduction|relative|lift)", q)
        if cap:
            s["capacity"] = int(cap[1])
        if effect:
            s["effect"] = int(effect[1])
        remaining = re.sub(r"(?:sep(?:tember)?\s+|2026-09-)\d{1,2}\b|\b2026\b|\b30[ -]days?\b", "", q)
        for matched in (cap, effect):
            if matched:
                remaining = remaining.replace(matched.group(), "", 1)
        if ("what if" in q and not (cap or effect)) or re.search(r"[%\d£$]", remaining):
            return unknown
        scores = (self.index @ self.vectorizer.transform([q]).T).toarray().ravel()
        intent = self.kinds[int(scores.argmax())]
        if cap or effect:
            intent = "return" if "top" not in q else "contacts"
        elif re.search(r"\b(clv|ltv|lifetime|worth)\b", q):
            intent = "value"
        elif re.search(r"\b(revenue|exposure)\b", q):
            intent = "exposure"
        elif re.search(r"\b(churned|churners|cancellations)\b", q):
            intent = "churn"
        elif re.search(r"\b(churn|risk)\b", q) and not re.search(r"\b(model|income|money|contact)\b", q):
            intent = "churn"
        elif "compare" in q and "monthly" in q and "annual" in q:
            intent = "overview"
        elif max(scores) < 0.22:
            return unknown
        if re.search(r"\b(fair|fairness|disparity|bias)\b", q):
            intent = "audit"
        dim = "region" if re.search("region|location", q) else "channel" if "channel" in q else "plan"
        compare = bool(re.search(r"\bcompare\b|\bby\s+|which (?:region|plan|channel)", q))
        if compare:
            if not re.search(r"\b(plans?|monthly|annual|regions?|channels?)\b", q):
                return unknown
            s[dim] = "All"
        result = self.engine.analyze(s)
        a = result["stats"]
        facts = []
        if intent == "audit":
            groups = result["groups"][dim]
            gap = groups["gap"]
            answer = (
                f"Selection gap across {dim} groups is {100 * gap:.1f} percentage points. Small groups require caution."
                if gap is not None
                else "Select more than one group to compare selection rates."
            )
            facts = [f"{r['name']} · {r['selected']}/{r['n']} selected" for r in groups["groups"]]
        elif intent == "contacts":
            answer = result["brief"][2]
            facts = [
                f"#{r['id']} · {r['action']} · {pct(r['risk'])} risk" for r in result["rows"] if r["selected"]
            ][:5]
        elif intent == "return":
            answer = result["brief"][2] + f" Expected saves {a['saved']:.2f}. ROI {pct(a['roi'])}."
        elif intent == "churn":
            answer = f"{a['expected']:.2f} expected cancellations ({pct(a['mean'])} average risk). The replay recorded {a['actual']} among {a['n']} subscribers."
        elif intent == "value":
            answer = result["brief"][1]
        elif intent == "reliability":
            answer = f"Original Brier score {a['brier']:.4f}. The list includes {a['hits']} of {a['actual']} churners and {a['contacts'] - a['hits']} non-churners."
        elif intent == "exposure":
            answer = (
                result["brief"][0] + f" Subscriber refit range {money(a['band'][0])}–{money(a['band'][1])}."
            )
        else:
            answer = " ".join(result["brief"][:2])
        if intent != "audit" and compare:
            facts = []
            for r in sorted(
                (x for x in result["segments"] if x["field"] == dim), key=lambda x: -x["exposure"]
            ):
                sub = self.engine.analyze(dict(s, **{dim: r["name"]}))["stats"]
                metric = {
                    "overview": money(sub["exposure"]) + " at risk, " + pct(sub["mean"]) + " mean risk",
                    "value": money(sub["clv"]) + " CLV",
                    "churn": pct(sub["mean"]) + f" mean risk, {sub['actual']} observed churners",
                    "reliability": f"{sub['brier']:.4f} Brier",
                    "return": money(sub["net"]) + " projected net",
                    "contacts": str(sub["contacts"]) + " contacts",
                }.get(intent, money(sub["exposure"]) + " at risk")
                facts.append(f"{r['name']} · {r['n']} subscribers · {metric}")
            if intent in ("contacts", "return"):
                answer += " Each group below has its own contact limit for comparison."
        return dict(
            supported=True, answer=answer, facts=facts, scenario=s, intent=intent, id=result["id"], n=a["n"]
        )


def register(app, engine, live):
    engine.weekly(live)

    @app.get("/api/intelligence")
    def settings():
        with engine.store.db() as db:
            weeks = [
                r[0]
                for r in db.execute(
                    "SELECT period FROM business_reports WHERE release=? ORDER BY period DESC LIMIT 12",
                    (engine.release,),
                )
            ]
        return dict(
            options=engine.options, defaults=engine.defaults, days=engine.days, limits=LIMITS, archives=weeks
        )

    @app.post("/api/intelligence/analysis")
    def analysis():
        result = engine.analyze(request.get_json())
        with engine.store.db() as db:
            result["review"] = engine.review(db, result["id"])
        return result

    @app.post("/api/intelligence/ask")
    def ask():
        body = request.get_json()
        if not isinstance(body, dict) or set(body) != {"question", "scenario"}:
            raise InvalidInput("Expected a question and a scenario.")
        return engine.assistant.ask(body["question"], body["scenario"])

    @app.post("/api/intelligence/review")
    def review():
        return engine.decide(request.get_json(), g.user["name"]), 201

    @app.get("/api/intelligence/weekly/<period>")
    def weekly(period):
        result = engine.archive(period)
        return render_template("brief.html", r=result, money=money, pct=pct)

    @app.post("/api/intelligence/export")
    def export():
        body = request.get_json()
        if (
            not isinstance(body, dict)
            or set(body) != {"scenario", "format"}
            or body["format"] not in ("csv", "html")
        ):
            raise InvalidInput("Choose an HTML brief or a CSV.")
        result = engine.analyze(body["scenario"])
        name = "pennant-" + result["scenario"]["day"] + "-" + result["id"][:8] + "." + body["format"]
        if body["format"] == "csv":
            buffer = io.StringIO()
            fields = ["id", "plan", "risk", "exposure", "clv", "selected", "action", "increment", "reason"]
            writer = csv.writer(buffer)
            writer.writerow(["snapshot", "scenario", "version", *fields])
            for row in result["rows"]:
                writer.writerow(
                    [result["scenario"]["day"], result["id"], result["version"], *[row[k] for k in fields]]
                )
            response = Response(buffer.getvalue(), mimetype="text/csv")
        else:
            result["created"] = utc(engine.store.clock())
            response = Response(
                render_template("brief.html", r=result, money=money, pct=pct), mimetype="text/html"
            )
        response.headers["Content-Disposition"] = f'attachment; filename="{name}"'
        return response
