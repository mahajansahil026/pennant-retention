"""Authenticated live console endpoints and an isolated synthetic lifecycle exercise."""

import tempfile
import threading

from flask import Response, g, request

from delivery import FOLLOW_UP, Store
from mlops import InvalidInput
from stream import Conflict, Stream


def exercise(ops):
    """Use a disposable database and advance only its synthetic clock."""
    now = [1800000000]
    with tempfile.TemporaryDirectory() as folder:
        store = Store(folder, {}, "exercise", ops.version, lambda: now[0])
        live = Stream(store, ops)
        for cohort, size in enumerate([80, 40]):
            for i in range(size):
                if cohort:
                    now[0] += 75
                subject = f"demo-{cohort}-{i}"
                churn = (i % 4 == 0) != (i in (7, 28, 51))
                live.ingest(
                    dict(
                        subject=subject,
                        type="snapshot",
                        event_id=subject + "-score",
                        observed_at=now[0],
                        tenure_days=41,
                        workouts=[4, 3, 4, 3, 0, 0] if churn else [2, 3, 2, 4, 3, 4],
                    )
                )
            if cohort:
                score_hour = live.summary(True)
            now[0] += FOLLOW_UP
            for i in range(size):
                subject = f"demo-{cohort}-{i}"
                live.ingest(
                    dict(
                        subject=subject,
                        type="cancelled" if i % 4 == 0 else "active",
                        observed_at=now[0] - ((size - i - 1) * 75 if cohort and i % 4 == 0 else 0),
                        event_id=subject + "-label",
                    )
                )
            live.control("tick")
            now[0] += 1
        # Show the scoring hour separately from the later follow-up timestamps.
        result = live.summary(True)
        result.update(trend=score_hour["trend"], chart_at=score_hour["at"], recent=score_hour["recent"])
        review = result["comparison"]
        if review and review["eligible"]:
            live.control("approve", review["version"], "demo")
            live.control("rollback", review["version"], "demo")
        end = live.summary(True)
        return dict(
            synthetic=True,
            snapshot=result,
            review=review,
            history=end["history"],
            restored=end["champion"] == ops.version,
        )


def register(app, live):
    demo_lock = threading.Lock()

    @app.get("/api/live")
    def intelligence():
        return live.summary(g.user["role"] == "operator")

    @app.get("/api/live/metrics")
    def metrics():
        if g.user["role"] not in ("operator", "monitor"):
            return {"error": "Operator access required."}, 403
        data = live.summary(False)
        values = dict(
            events=data["events"],
            retries=data["retries"],
            scores=data["stats"]["scores"],
            labels=data["stats"]["labeled"],
            open_incidents=sum(not r["closed"] for r in data["incidents"]),
            worker_age_seconds=data["at"] - data["heartbeat"] if data["heartbeat"] else -1,
            latency_p95_ms=data["p95"],
            max_psi=data["signals"][0]["psi"] if data["samples"] >= 30 else None,
        )
        return Response(
            "".join(
                f"# TYPE pennant_{k} gauge\npennant_{k} {v}\n" for k, v in values.items() if v is not None
            ),
            mimetype="text/plain",
        )

    @app.post("/api/v1/events")
    def ingest():
        body = request.get_json()
        if not isinstance(body, dict):
            raise InvalidInput("Expected one event.")
        result = live.ingest(body)
        return result, 200 if result["duplicate"] else 201

    @app.post("/api/live/control")
    def control():
        body = request.get_json()
        if (
            not isinstance(body, dict)
            or set(body) != {"action", "target"}
            or not isinstance(body["target"], str)
            or len(body["target"]) > 32
            or body["action"] not in ("approve", "reject", "rollback", "refresh", "train", "ack")
        ):
            raise InvalidInput("Invalid control request.")
        live.control(body["action"], body["target"], g.user["name"])
        return live.summary(True)

    @app.post("/api/live/rehearsal")
    def rehearsal():
        if request.get_json() != {}:
            raise InvalidInput("Rehearsal uses generated inputs only.")
        if not demo_lock.acquire(False):
            raise Conflict("A rehearsal is already running.")
        try:
            return exercise(live.ops)
        finally:
            demo_lock.release()


def describe(schema):
    schema["components"]["securitySchemes"]["eventToken"] = dict(type="http", scheme="bearer")
    common = dict(
        event_id=dict(type="string", minLength=3, maxLength=96),
        subject=dict(type="string", minLength=3, maxLength=96),
        observed_at=dict(type="integer", description="UTC Unix seconds, never in the future."),
    )
    variants = []
    for kind in ("snapshot", "active", "cancelled"):
        fields = dict(common, type={"const": kind})
        if kind == "snapshot":
            fields.update(
                tenure_days=dict(type="integer", minimum=27, maximum=75),
                workouts=dict(type="array", items=dict(type="integer", minimum=0, maximum=5)),
            )
        variants.append(
            dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
        )
    schema["paths"]["/api/v1/events"] = {
        "post": dict(
            summary="Ingest a subscription event",
            description="Snapshot age up to 300 seconds. Active confirms continuous coverage through observed_at.",
            security=[{"eventToken": []}, {"session": []}],
            requestBody=dict(required=True, content={"application/json": {"schema": {"oneOf": variants}}}),
            responses={
                code: dict(description=msg)
                for code, msg in [
                    ("201", "Accepted"),
                    ("200", "Identical retry"),
                    ("409", "Conflict"),
                    ("422", "Invalid event"),
                    ("401", "Sign in required"),
                    ("403", "Use an event token or operator session"),
                ]
            },
        )
    }
    return schema
