"""Local operations for the frozen Pennant release and chronological shadow fits."""

import csv
import hashlib
import io
import json
import threading
import time
from collections import deque
from datetime import date, datetime, timezone
from pathlib import Path

import joblib
import numpy as np

import build_experiments as experiment
import build_strategy as strategy
import database
import optimize_models as ml
from data_pipeline import ROOT
from train_models import Snapshot

OUTPUT = ROOT / "data/phase14"
POLICY_SEED = 14001
LIMITS = dict(watch=0.10, drift=0.25, brier=0.02, recall=0.15)
DAYS = tuple(map(str, ml.TEST))


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_table(path):
    with path.open(newline="", encoding="utf8") as stream:
        return list(csv.DictReader(stream))


def psi(a, b):
    # Half-count smoothing keeps the log ratio finite in empty cells.
    p = (a + 0.5) / (a.sum() + 0.5 * len(a))
    q = (b + 0.5) / (b.sum() + 0.5 * len(b))
    return float(((q - p) * np.log(q / p)).sum())


def distribution(reference, sample):
    """Use the same five reference-based bins for both populations, merging ties."""
    ref, cur = map(np.asarray, (reference, sample))
    if not ref.size or not cur.size or not np.isfinite(ref).all() or not np.isfinite(cur).all():
        raise ValueError("Invalid distribution")
    cuts = np.unique(np.quantile(ref, [0.2, 0.4, 0.6, 0.8]))
    if ref.min() == ref.max():
        # Detect moves to either side of a constant training value.
        center = float(ref.min())
        cuts = np.array([np.nextafter(center, -np.inf), center])
    else:
        cuts = cuts[cuts < ref.max()]

    def counts(values):
        return np.bincount(np.searchsorted(cuts, values), minlength=len(cuts) + 1)

    a, b = counts(ref), counts(cur)
    return dict(
        psi=psi(a, b),
        cuts=cuts.tolist(),
        reference=a.tolist(),
        sample=b.tolist(),
        before=float(ref.mean()),
        after=float(cur.mean()),
    )


def metrics(rows, scores):
    order = ml.ranks(rows, scores)
    labels = [r.label for r in rows]
    hits = sum(r.label for r in rows if order[r.subscriber] <= 25)
    positives = sum(labels)
    return dict(
        **ml.quality(labels, scores),
        positives=positives,
        hits=hits,
        recall=hits / positives if positives else None,
        rows=len(rows),
    )


def alarms(week, baseline):
    alerts = []
    for name, signal in week["signals"].items():
        psi = signal["psi"]
        if psi >= LIMITS["watch"]:
            alerts.append(
                dict(
                    key=name,
                    level="High" if psi >= LIMITS["drift"] else "Watch",
                    type="Prediction drift" if name == "risk" else "Feature drift",
                    value=psi,
                )
            )
    for key, sign in (("brier", 1), ("recall", -1)):
        current = week["metrics"][key]
        if current is not None and baseline[key] is not None:
            diff = current - baseline[key]
            if sign * diff >= LIMITS[key]:
                alerts.append(dict(key=key, level="High", type="Performance", value=diff))
    return sorted(alerts, key=lambda a: (a["level"], -abs(a["value"])))


def decisions(x, p, cap=1500, value=120, costs=(0, 3, 1.5)):
    """Phase 13 default policies. This function never receives assignments or outcomes."""
    margins = (p - p[:, :1]) * value - costs
    best = margins.argmax(axis=1)
    order = np.argsort(-margins.max(axis=1), kind="stable")
    best[order[cap:]] = 0
    risk = np.zeros(len(x), dtype=int)
    risk[np.argsort(-x[:, 0], kind="stable")[:cap]] = 1
    return {"Control": np.zeros_like(risk), "Risk first": risk, "Optimized": best}


def validate_policy(bundle):
    """Evaluate the fixed rules on an independent draw from the Phase 13 simulator."""
    manifest = json.loads((experiment.OUTPUT / "manifest.json").read_text())
    path = experiment.OUTPUT / "uplift.joblib"
    if (
        checksum(path) != manifest["artifacts"]["uplift.joblib"]
        or manifest["version"] != bundle["version"]
        or manifest["packages"] != ml.VERSIONS
        or manifest["features"] != list(experiment.FEATURES)
        or POLICY_SEED in (manifest["train_seed"], manifest["test_seed"])
    ):
        raise ValueError("Rebuild Phase 13 for this release")
    fitted = joblib.load(path)
    meta = json.loads(json.dumps(fitted["metadata"]))
    if meta != {k: v for k, v in manifest.items() if k != "artifacts"}:
        raise ValueError("Uplift model metadata mismatch")
    trial = experiment.synthesize(6000, POLICY_SEED, "V", bundle)
    experiment.validate(trial)
    p = experiment.predict(fitted["models"], trial.x)
    costs = np.array([0, 3, 1.5])
    plans = decisions(trial.x, p, costs=costs)
    index = np.arange(len(p))
    adjusted = p.copy()
    adjusted[index, trial.arm] += 3 * (trial.retained - p[index, trial.arm])
    results, nets = [], {}
    for name, choices in plans.items():
        gain = adjusted[index, choices] - adjusted[:, 0]
        nets[name] = 120 * gain - costs[choices]
        results.append(
            dict(
                name=name,
                mix=np.bincount(choices, minlength=3).tolist(),
                predicted=float((p[index, choices] - p[:, 0]).sum()),
                saves=float(gain.sum()),
                spend=float(costs[choices].sum()),
                net=float(nets[name].sum()),
            )
        )
    # Use paired contributions, preserving the fixed randomized arm sizes.
    comparisons = []
    for other in ("Control", "Risk first"):
        delta = nets["Optimized"] - nets[other]
        groups = [delta[trial.arm == a] for a in range(3)]
        se = np.sqrt(sum(len(g) * np.var(g, ddof=1) for g in groups))
        comparisons.append(
            dict(
                against=other,
                net=float(delta.sum()),
                low=float(delta.sum() - 1.96 * se),
                high=float(delta.sum() + 1.96 * se),
            )
        )
    return dict(
        seed=POLICY_SEED,
        n=len(index),
        rows=results,
        comparisons=comparisons,
        model=manifest["artifacts"]["uplift.joblib"][:16],
    )


def monitor(rows, history, bundle, folder, saved):
    name = bundle["champion"]
    spec = ml.Candidate(**bundle["settings"][name])
    reference = bundle["models"][name].predict_proba(spec.inputs(history))[:, 1]
    grid = read_table(folder / "search.csv")
    folds = [f for f in read_table(folder / "folds.csv") if f["candidate"] == spec.name]
    positives = sum(int(f["positives"]) for f in folds)
    base = dict(
        brier=float(next(r for r in grid if r["candidate"] == spec.name)["brier"]),
        recall=sum(int(f["hits"]) for f in folds) / positives if positives else None,
    )
    features = list(ml.SCHEMAS["extended"])
    ref = np.array([r.features for r in history]).T
    weeks = []
    for day in ml.TEST:
        current = [r for r in rows if r.day == day]
        scores = ml.predict(bundle, current)
        models = {}
        for key in bundle["models"]:
            if not np.allclose(
                scores[key], [saved[str(day), r.subscriber, key] for r in current], rtol=0, atol=1e-12
            ):
                raise ValueError("Serving predictions differ from the frozen release")
            models[key] = metrics(current, scores[key])
        signals = {"risk": distribution(reference, scores[name])}
        for field, past, now in zip(features, ref, np.array([r.features for r in current]).T, strict=True):
            signals[field] = distribution(past, now)
        week = dict(
            day=str(day),
            matured=str(current[0].window_end),
            metrics=models[name],
            models=models,
            signals=signals,
        )
        week["alerts"] = alarms(week, base)
        weeks.append(week)
    return dict(weeks=weeks, baseline=base, limits=LIMITS, search=grid)


def shadow(rows, spec, day, version):
    train = ml.training_rows(rows, day)
    test = [r for r in rows if r.day == day]
    last = max(r.window_end for r in train)
    if last >= day or len({(r.day, r.subscriber) for r in train}) != len(train):
        raise ValueError("Invalid training window")
    key = ml.digest([version, vars(spec), ml.VERSIONS, [vars(r) for r in train]])[:16]
    fitted = spec.fit(train)
    inputs = spec.inputs(test)
    probabilities = fitted.predict_proba(inputs)[:, 1]
    buffer = io.BytesIO()
    joblib.dump(fitted, buffer, compress=3)
    buffer.seek(0)
    if not np.array_equal(joblib.load(buffer).predict_proba(inputs)[:, 1], probabilities):
        raise ValueError("Shadow artifact reload failed")
    return dict(
        version=key,
        day=str(day),
        rows=len(train),
        last=str(last),
        spec=spec.name,
        metrics=metrics(test, probabilities),
    ), buffer.getvalue()


def fit_digest(run, day, version, summary, artifact):
    """Bind the stored report and its registry identity to the fitted bytes."""
    digest = hashlib.sha256(json.dumps([run, day, version, summary]).encode())
    digest.update(artifact)
    return digest.hexdigest()


def intact_fit(record):
    return (
        record["day"] in DAYS
        and isinstance(record["artifact"], bytes)
        and record["digest"]
        == fit_digest(record["run"], record["day"], record["version"], record["summary"], record["artifact"])
    )


class InvalidInput(ValueError):
    pass


def score(bundle, payload):
    if not isinstance(payload, dict) or set(payload) != {"tenure_days", "workouts"}:
        raise InvalidInput("Supply only tenure_days and workouts.")
    tenure, weeks = payload["tenure_days"], payload["workouts"]
    if type(tenure) is not int or not 27 <= tenure <= 75:
        raise InvalidInput("Tenure must be a whole number from 27 to 75 days.")
    if (
        not isinstance(weeks, list)
        or len(weeks) != (tenure + 1) // 7
        or any(type(w) is not int or not 0 <= w <= strategy.MAX_WORKOUTS for w in weeks)
    ):
        raise InvalidInput("Supply one integer from 0 to 5 per completed membership week, oldest first.")
    # Date and ID are placeholders excluded by Candidate.inputs.
    row = strategy.scenario(Snapshot(ml.FREEZE, 0, (tenure,), None), weeks, *weeks[-2:])
    name = bundle["champion"]
    spec = ml.Candidate(**bundle["settings"][name])
    inputs = spec.inputs([row])
    probability = float(bundle["models"][name].predict_proba(inputs)[0, 1])
    if not 0 <= probability <= 1:
        raise ValueError("Nonfinite score")
    return dict(
        version=bundle["version"],
        model=spec.name,
        risk_30d=probability,
        features=dict(zip(bundle["features"][name], inputs[0], strict=True)),
    )


class RequestMonitor:
    """Keep only reference-bin indices in memory. No request bodies are persisted."""

    def __init__(self, reference):
        self.reference = reference
        self.window = deque(maxlen=100)
        self.minimum = 30
        self.signals = {}
        self.level = "Collecting"

    def record(self, result):
        values = dict(result["features"], risk=result["risk_30d"])
        self.window.append({k: int(np.searchsorted(self.reference[k]["cuts"], v)) for k, v in values.items()})
        if len(self.window) < self.minimum:
            return False
        for key in values:
            a = np.asarray(self.reference[key]["reference"])
            b = np.bincount([row[key] for row in self.window], minlength=len(a))
            self.signals[key] = psi(a, b)
        peak = max(self.signals.values())
        level = "High" if peak >= LIMITS["drift"] else "Watch" if peak >= LIMITS["watch"] else "Stable"
        changed = level != self.level
        self.level = level
        return changed

    def summary(self):
        return dict(samples=len(self.window), minimum=self.minimum, level=self.level, psi=dict(self.signals))


SCHEMA = """
              CREATE TABLE IF NOT EXISTS fits(
                run TEXT, day TEXT, version TEXT, summary TEXT, artifact BLOB, digest TEXT,
                PRIMARY KEY(run,day));
              CREATE TABLE IF NOT EXISTS events(
                id INTEGER PRIMARY KEY, run TEXT, created TEXT, kind TEXT, detail TEXT, ms REAL);
              CREATE TABLE IF NOT EXISTS reviews(
                run TEXT, alert TEXT, created TEXT, PRIMARY KEY(run,alert));
            """


class Operations:
    """One verified, read-only champion per process. Operational state can be shared across replicas."""

    def __init__(self, output=OUTPUT, backend=None):
        self.backend = backend or database.Database()
        self.lock = threading.RLock()
        self.started = time.monotonic()
        self.rows = ml.prepare()
        history = ml.training_rows(self.rows, ml.FREEZE)
        self.run, self.bundle, saved = strategy.load_release(
            history, [r for r in self.rows if r.day in ml.TEST]
        )
        self.folder = ml.OUTPUT / self.run
        meta = json.loads((self.folder / "manifest.json").read_text())
        self.version = meta["version"]
        self.spec = ml.Candidate(**self.bundle["settings"][self.bundle["champion"]])
        self.files = {
            self.folder / key: meta["files"][key]
            for key in ("models.joblib", "search.csv", "predictions.csv", "folds.csv")
        }
        self.files.update({ROOT / key: digest for key, digest in meta["source"].items()})
        self.files[self.folder / "manifest.json"] = checksum(self.folder / "manifest.json")
        self.files[ml.OUTPUT / "report.html"] = meta["files"]["report.html"]
        stamp = strategy.OUTPUT.with_suffix(".sha256")
        self.files[strategy.OUTPUT] = stamp.read_text(encoding="ascii").strip()
        self.files[stamp] = checksum(stamp)
        trial = json.loads((experiment.OUTPUT / "manifest.json").read_bytes())
        self.files[experiment.OUTPUT / "experiment.json"] = trial["artifacts"]["experiment.json"]
        for key in ("manifest.json", "uplift.joblib"):
            path = experiment.OUTPUT / key
            self.files[path] = checksum(path)
        if not all(self.checks().values()):
            raise ValueError("Release check failed")
        self.report = monitor(self.rows, history, self.bundle, self.folder, saved)
        self.monitor = RequestMonitor(self.report["weeks"][0]["signals"])
        self.report["policy"] = validate_policy(self.bundle)
        self.report["release"] = {
            k: meta[k]
            for k in (
                "run_id",
                "version",
                "created",
                "champion",
                "chosen",
                "train_rows",
                "train_members",
                "last_label",
                "freeze",
                "features",
                "packages",
                "validation_rows",
                "test_members",
                "test_rows",
            )
        }
        Path(output).mkdir(parents=True, exist_ok=True)
        self.db = Path(output) / "operations.sqlite"
        with self.backend.connect(self.db) as con:
            con.executescript(SCHEMA)
            self.log(con, "Startup", "Verified " + self.version)
            for week in self.report["weeks"]:
                for alert in week["alerts"]:
                    alert["id"] = week["day"] + "/" + alert["key"]
            exists = con.execute(
                "SELECT 1 FROM events WHERE run=? AND kind='Validation'", (self.run,)
            ).fetchone()
            if not exists:
                self.log(
                    con, "Validation", f"Policy holdout · seed {POLICY_SEED} · 6,000 synthetic participants"
                )
                for week in self.report["weeks"]:
                    self.log(con, "Monitoring", f"{week['day']} · {len(week['alerts'])} alerts")
        self.retrain()

    def log(self, con, kind, detail, ms=None):
        con.execute(
            "INSERT INTO events(run,created,kind,detail,ms) VALUES(?,?,?,?,?)",
            (self.run, timestamp(), kind, detail, ms),
        )

    def checks(self):
        try:
            return {
                "Release pointer": (ml.OUTPUT / "latest.txt").read_text().strip() == self.run,
                "Serving bundle": checksum(self.folder / "models.joblib")
                == self.files[self.folder / "models.joblib"],
                "Source and reports": all(
                    checksum(p) == v for p, v in self.files.items() if p.suffix != ".joblib"
                ),
                "Uplift bundle": checksum(experiment.OUTPUT / "uplift.joblib")
                == self.files[experiment.OUTPUT / "uplift.joblib"],
            }
        except OSError:
            return {"Release files accessible": False}

    def require_ready(self):
        if not all(self.checks().values()):
            raise RuntimeError("Release changed. Verify the artifacts and restart the server.")

    def retrain(self, day=None):
        if day is not None and day not in DAYS:
            raise InvalidInput("Select a September replay date.")
        with self.lock, self.backend.connect(self.db) as con:
            self.require_ready()
            database.lock(con, "shadow")
            for key in [day] if day else DAYS:
                saved = con.execute("SELECT * FROM fits WHERE run=? AND day=?", (self.run, key)).fetchone()
                if not day and saved and intact_fit(saved):
                    continue
                start = time.monotonic()
                try:
                    row, blob = shadow(self.rows, self.spec, date.fromisoformat(key), self.version)
                    summary = json.dumps(row, allow_nan=False)
                    digest = fit_digest(self.run, key, row["version"], summary, blob)
                    with database.unit(con):
                        con.execute(
                            "INSERT INTO fits VALUES(?,?,?,?,?,?) ON CONFLICT(run,day) DO UPDATE SET "
                            "version=excluded.version,summary=excluded.summary,artifact=excluded.artifact,digest=excluded.digest",
                            (self.run, key, row["version"], summary, blob, digest),
                        )
                        self.log(
                            con,
                            "Refit" if day else "Automatic fit",
                            key + " · " + row["version"],
                            (time.monotonic() - start) * 1000,
                        )
                except Exception:
                    with database.unit(con):
                        self.log(con, "Fit failed", key)
                    raise

    def review(self, key):
        if key not in {a["id"] for w in self.report["weeks"] for a in w["alerts"]}:
            raise InvalidInput("Unknown alert.")
        with self.lock, self.backend.connect(self.db) as con:
            self.require_ready()
            inserted = con.execute(
                "INSERT INTO reviews VALUES(?,?,?) ON CONFLICT DO NOTHING", (self.run, key, timestamp())
            )
            if inserted.rowcount:
                self.log(con, "Reviewed", key)

    def simulate(self, data):
        """Exercise the real serving model without changing live score or drift metrics."""
        start = time.monotonic()
        with self.lock:
            self.require_ready()
            result = score(self.bundle, data)
        return dict(**result, latency_ms=(time.monotonic() - start) * 1000, run=self.run, simulation=True)

    def predict(self, data):
        start = time.monotonic()
        with self.lock, self.backend.connect(self.db) as con:
            try:
                self.require_ready()
                result = score(self.bundle, data)
            except Exception as error:
                with database.unit(con):
                    self.log(
                        con, "Rejected" if isinstance(error, InvalidInput) else "Score failed", self.version
                    )
                raise
            ms = (time.monotonic() - start) * 1000
            with database.unit(con):
                self.log(con, "Prediction", self.version, ms)
                if self.monitor.record(result):
                    self.log(
                        con, "Request drift", f"{self.monitor.level} · {len(self.monitor.window)} scores"
                    )
            return dict(**result, latency_ms=ms, run=self.run)

    def snapshot(self, health_only=False):
        with self.lock, self.backend.connect(self.db) as con:
            checks = self.checks()
            fits = con.execute("SELECT * FROM fits WHERE run=? ORDER BY day", (self.run,)).fetchall()
            verified = [r for r in fits if intact_fit(r)]
            checks["Shadow versions"] = len(fits) == len(verified) == len(DAYS)
            checks["Audit database"] = database.healthy(con)
            checks["Scoring probe"] = (
                0 <= score(self.bundle, {"tenure_days": 27, "workouts": [1, 2, 0, 1]})["risk_30d"] <= 1
            )
            times = [
                r[0]
                for r in con.execute(
                    "SELECT ms FROM events WHERE run=? AND kind='Prediction' ORDER BY id DESC LIMIT 100",
                    (self.run,),
                )
            ]
            counts = dict(
                con.execute("SELECT kind,count(*) FROM events WHERE run=? GROUP BY kind", (self.run,))
            )
            health = dict(
                checks=checks,
                ready=all(checks.values()),
                version=self.version,
                at=timestamp(),
                uptime=int(time.monotonic() - self.started),
                requests=counts.get("Prediction", 0),
                rejected=counts.get("Rejected", 0),
                failures=counts.get("Score failed", 0),
                p95=float(np.percentile(times, 95)) if times else None,
                times=times[::-1],
                drift=self.monitor.summary(),
            )
            if health_only:
                return health
            events = [
                dict(r)
                for r in con.execute(
                    "SELECT id,created,kind,detail,ms FROM events WHERE run=? ORDER BY id DESC LIMIT 200",
                    (self.run,),
                )
            ]
            reviewed = dict(con.execute("SELECT alert,created FROM reviews WHERE run=?", (self.run,)))
            return dict(
                **self.report,
                health=health,
                events=events,
                reviewed=reviewed,
                fits=[json.loads(r["summary"]) for r in verified],
            )


if __name__ == "__main__":
    ops = Operations()
    print(json.dumps(ops.snapshot(True), indent=2))
