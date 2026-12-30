"""Authenticated Pennant gateway. 'preview' is strictly loopback-only."""

import argparse
import getpass
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, Response, g, redirect, render_template, request
from waitress import serve
from werkzeug.exceptions import HTTPException

import automation
import dashboard
import database
import delivery
import intelligence
import live_api
import mlops
import orchestration
import stream

PREDICT = "/api/v1/predict"
SIMULATE = "/api/ops/simulate"
OUTCOMES = "/api/v1/outcomes"
PUBLIC = {"/login", "/delivery.css", "/inter.woff2", "/livez", "/readyz"}
CONSOLE_PAGES = {"/deployment", "/live", "/intelligence", "/automation", "/command"}
WRITES = {
    "/api/command/change": "Campaign command",
    "/api/automation/rehearsal": "Policy rehearsal",
    "/api/automation/transition": "Policy decision",
    "/api/intelligence/review": "Scenario review",
    "/api/v1/events": "Event",
    "/api/live/control": "Live control",
    "/api/live/rehearsal": "Rehearsal",
    PREDICT: "Prediction",
    SIMULATE: "Simulation",
    OUTCOMES: "Outcome",
    "/api/ops/retrain": "Shadow fit",
    "/api/ops/review": "Alert review",
}
ASSETS = {
    "command.css": "text/css",
    "command.js": "text/javascript",
    "automation.css": "text/css",
    "automation.js": "text/javascript",
    "intelligence.css": "text/css",
    "intelligence.js": "text/javascript",
    **dashboard.FILES,
    "live.js": "text/javascript",
    "live.css": "text/css",
    "delivery.css": "text/css",
    "deployment.js": "text/javascript",
    "session.js": "text/javascript",
    "session.css": "text/css",
}


def create_app(
    state,
    accounts,
    origin,
    revision="local",
    token_hash="",
    clock=time.time,
    *,
    dsn=None,
    event_hash="",
    metrics_hash="",
):
    url = urlsplit(origin)
    local = url.scheme == "http" and url.hostname == "127.0.0.1"
    if (
        not url.hostname
        or url.username is not None
        or not (local or url.scheme == "https")
        or origin != f"{url.scheme}://{url.netloc}"
        or (accounts is None and not local)
    ):
        raise ValueError("Specify a canonical HTTPS origin or use http://127.0.0.1:PORT locally.")
    if metrics_hash and (
        metrics_hash in (token_hash, event_hash) or not re.fullmatch("[a-f0-9]{64}", metrics_hash)
    ):
        raise ValueError("Use a separate SHA-256 digest for metrics.")
    if event_hash and (event_hash == token_hash or not re.fullmatch("[a-f0-9]{64}", event_hash)):
        raise ValueError("Use a separate SHA-256 digest for the event token.")
    if token_hash and not re.fullmatch("[a-f0-9]{64}", token_hash):
        raise ValueError("PENNANT_TOKEN_SHA256 must be a lowercase SHA-256 digest.")
    if not re.fullmatch("[a-zA-Z0-9._-]{1,80}", revision):
        raise ValueError("Invalid revision.")
    cookie = "pennant" if local else "__Host-pennant"
    app = Flask(__name__, static_folder=None, template_folder=str(dashboard.ASSETS))
    app.config.update(MAX_CONTENT_LENGTH=4096, MAX_FORM_PARTS=4)
    backend = database.Database(dsn)
    ops = mlops.Operations(Path(state), backend)
    store = delivery.Store(state, accounts, revision, ops.version, clock, backend)
    live = stream.Stream(store, ops)
    live_api.register(app, live)
    app.extensions.update(live=live, backend=backend)
    app.extensions.update(operations=ops, delivery=store)
    weeks, outcomes = dashboard.load_replay()
    dashboard.load_profiles(weeks)
    replay = {"/api/weeks": weeks, **{f"/api/outcomes/{d}": v for d, v in outcomes.items()}}
    for path in dashboard.REPORTS:
        dashboard.read_report(path)

    strategy = json.loads(dashboard.read_report("/api/strategy")[0])
    business = intelligence.Intelligence(ops, weeks, outcomes, strategy, store)
    app.extensions["intelligence"] = business
    intelligence.register(app, business, live)
    app.extensions["automation"] = automation.Automation(business, live)
    automation.register(app, app.extensions["automation"])
    app.extensions["command"] = orchestration.CommandCenter(app.extensions["automation"])
    orchestration.register(app, app.extensions["command"])

    @app.before_request
    def authorize():
        g.start, g.nonce, g.user = time.monotonic(), secrets.token_urlsafe(18), None
        g.rid = secrets.token_hex(10)
        path = request.path
        if path in {"/livez", "/readyz"}:
            return
        if request.host.lower() != url.netloc.lower():
            return {"error": "Use the configured hostname."}, 400
        if request.headers.get("Authorization"):
            scheme, _, key = request.headers["Authorization"].partition(" ")
            if (
                metrics_hash
                and scheme.lower() == "bearer"
                and key
                and secrets.compare_digest(delivery.digest(key), metrics_hash)
            ):
                g.user = {"name": "monitor", "role": "monitor"}
                if request.method == "GET" and path == "/api/live/metrics":
                    return
                return {"error": "Metrics-only token."}, 403
            if (
                event_hash
                and scheme.lower() == "bearer"
                and key
                and secrets.compare_digest(delivery.digest(key), event_hash)
            ):
                g.user = {"name": "feed", "role": "integration"}
                if request.method == "POST" and path == "/api/v1/events":
                    return
                return {"error": "Event-only token."}, 403
            if (
                not token_hash
                or scheme.lower() != "bearer"
                or not key
                or not secrets.compare_digest(delivery.digest(key), token_hash)
            ):
                return {"error": "Invalid access token."}, 401
            g.user = {"name": "api", "role": "analyst"}
            if request.method != "POST" or path != PREDICT:
                return {"error": "Prediction-only token."}, 403
            return
        if request.method == "POST" and request.headers.get("Origin") != origin:
            return {"error": "A same-origin request is required."}, 403
        if path in PUBLIC:
            return
        g.user = store.identity(
            request.cookies.get(cookie),
            touch=path
            not in (
                "/api/automation",
                "/api/live",
                "/api/deployment",
                "/api/v1/health",
                "/api/session",
                "/api/ops",
            ),
        )
        if not g.user:
            if path.startswith("/api/") or request.method == "POST":
                return {"error": "Sign in required."}, 401
            if path in CONSOLE_PAGES and path != "/deployment":
                return redirect("/login?view=" + path[1:], 303)
            return redirect("/login", 303)
        if path in WRITES and request.method == "POST":
            allowed = (
                ("analyst", "operator")
                if path in (PREDICT, SIMULATE, "/api/automation/transition")
                else ("operator",)
            )
            if g.user["role"] not in allowed:
                return {"error": "Insufficient access."}, 403

    @app.after_request
    def finish(response):
        path = request.path
        status = response.status_code
        actor = (g.user or {}).get("name", "anonymous")
        elapsed = round(1000 * (time.monotonic() - g.start), 2)
        if (
            path in WRITES
            or path == "/login"
            or path == "/logout"
            or (
                path.startswith("/api/")
                and path
                not in {
                    "/api/automation",
                    "/api/live",
                    "/api/live/metrics",
                    "/api/deployment",
                    "/api/session",
                }
            )
        ):
            event = WRITES.get(path) if request.method == "POST" else None
            try:
                store.track(actor, event, status, elapsed)
            except Exception:
                print(json.dumps(dict(event="audit_unavailable", request_id=g.rid)), flush=True)
        if not app.testing and (
            path not in {"/livez", "/readyz", "/api/session", "/api/automation"} or status >= 400
        ):
            # Never log form fields, cookies, raw URLs, query strings or Authorization.
            route = (
                path
                if path
                in PUBLIC
                | WRITES.keys()
                | {"/api/ops", "/api/v1/health", "/api/deployment", "/logout", "/deployment"}
                else request.endpoint
            )
            print(
                json.dumps(
                    dict(
                        at=delivery.utc(clock()),
                        revision=revision,
                        request_id=g.rid,
                        route=route,
                        method=request.method,
                        status=status,
                        ms=elapsed,
                        role=(g.user or {}).get("role"),
                    )
                ),
                flush=True,
            )
        response.headers.update(
            {
                "X-Request-ID": g.rid,
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "same-origin",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                "Content-Security-Policy": "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
                "object-src 'none'; form-action 'self'; img-src 'self' data: blob:; "
                f"style-src 'self' 'unsafe-inline'; script-src 'self' 'nonce-{g.nonce}'",
            }
        )
        if not local:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.errorhandler(Exception)
    def failed(exc):
        if isinstance(exc, HTTPException):
            return {"error": exc.name}, exc.code
        if isinstance(exc, stream.Conflict):
            return {"error": str(exc)}, 409
        if isinstance(exc, mlops.InvalidInput):
            return {"error": str(exc)}, 422
        print(json.dumps(dict(event="failure", kind=type(exc).__name__, request_id=g.rid)), flush=True)
        return {"error": "Service unavailable.", "request_id": g.rid}, 503

    def health():
        result = ops.snapshot(True)
        with store.db() as con:
            database.lock(con, "readiness")
            con.execute("UPDATE traffic SET ms=ms WHERE 1=0")
            result["checks"]["Deployment database"] = database.healthy(con)
            current = live.state(con)
            for version in (current["champion"], current["challenger"]):
                if version and version != live.base:
                    live.model(con, version)
            result["serving_version"] = current["champion"]
            result["worker_last_check"] = current["heartbeat"]
        result["ready"] = all(result["checks"].values())
        return result

    @app.get("/livez")
    def liveness():
        return {"live": True}

    @app.get("/readyz")
    def ready():
        ok = health()["ready"]
        return {"ready": ok, "revision": revision}, 200 if ok else 503

    @app.route("/login", methods=["GET", "POST"])
    def login():
        status, error = 200, None
        view = "/" + request.args.get("view", "")
        destination = view if view in CONSOLE_PAGES else "/deployment"

        def form(message):
            return render_template("login.html", setup=not store.users, error=message,
                                   view=destination[1:], nonce=g.nonce)

        if request.method == "POST":
            name, password = request.form.get("username", ""), request.form.get("password", "")
            if request.form.get("setup"):
                try:
                    store.setup(name, password)
                except ValueError as exc:
                    return form(str(exc)), 422
            token, status = store.login(name, password)
            if token:
                resp = redirect(destination, 303)
                resp.set_cookie(
                    cookie,
                    token,
                    httponly=True,
                    secure=not local,
                    samesite="Strict",
                    max_age=delivery.LIFETIME,
                    path="/",
                )
                return resp
            error = "Try again in five minutes." if status == 429 else "Check your username and password."
        return form(error), status

    @app.post("/logout")
    def logout():
        store.logout(request.cookies[cookie], g.user["name"])
        resp = redirect("/login", 303)
        resp.delete_cookie(cookie, secure=not local, httponly=True, samesite="Strict")
        return resp

    @app.get("/api/session")
    def session():
        return g.user

    @app.get("/api/deployment")
    def summary():
        checks = health()
        return dict(
            store.summary(g.user["role"] == "operator", checks["serving_version"]),
            health=checks,
            environment="Local preview" if store.preview else "Docker" if local else "Production",
            user=g.user,
        )

    @app.get("/api/v1/health")
    def diagnostics():
        result = health()
        return result, 200 if result["ready"] else 503

    @app.get("/api/v1/openapi.json")
    def schema():
        return live_api.describe(delivery.openapi(cookie))

    @app.get("/api/ops")
    def operations():
        result = ops.snapshot()
        with store.db() as db:
            result["health"]["serving_version"] = live.state(db)["champion"]
        return result

    @app.post(PREDICT)
    @app.post(SIMULATE)
    @app.post(OUTCOMES)
    @app.post("/api/ops/retrain")
    @app.post("/api/ops/review")
    def write():
        data = request.get_json()
        if not isinstance(data, dict):
            return {"error": "Expected a JSON object."}, 400
        if request.path == PREDICT:
            return store.record(live.active(ops.predict(data)))
        if request.path == SIMULATE:
            return live.active(ops.simulate(data))
        if request.path == OUTCOMES and set(data) == {"prediction_id", "churn"}:
            if isinstance(data["prediction_id"], str):
                with store.db() as db:
                    if db.execute(
                        "SELECT 1 FROM live_scores WHERE id=?", (data["prediction_id"],)
                    ).fetchone():
                        raise stream.Conflict("Use the subscriber evidence feed for streamed scores.")
            return store.outcome(data["prediction_id"], data["churn"])
        key, action = ("day", ops.retrain) if request.path.endswith("retrain") else ("alert", ops.review)
        if request.path != OUTCOMES and set(data) == {key} and isinstance(data[key], str):
            action(data[key])
            return operations()
        return {"error": "Invalid request fields."}, 422

    @app.get("/")
    @app.get("/<path:name>")
    def content(name="index.html"):
        path = request.path
        if path in replay:
            return replay[path]
        if path in CONSOLE_PAGES:
            page = render_template(path[1:] + ".html", user=g.user)
        elif path in dashboard.REPORTS:
            payload, mime = dashboard.read_report(path)
            if path != "/model-lab":
                return Response(payload, content_type=mime)
            page = payload.decode().replace("<script>", f'<script nonce="{g.nonce}">')
        else:
            if path in ("/strategy", "/experiments", "/ops"):
                name += ".html"
            if name not in ASSETS:
                return {"error": "Unknown endpoint."}, 404
            payload = (dashboard.ASSETS / name).read_bytes()
            if not name.endswith(".html"):
                return Response(payload, mimetype=ASSETS[name])
            page = payload.decode()
        # Insert only validated account names and fixed role names into existing verified HTML.
        identity = f'data-account="{g.user["name"]}" data-role="{g.user["role"]}"'
        page = page.replace("<body>", f"<body {identity}>", 1)
        page = page.replace(
            f"<body {identity}>", f"<body {identity}>" + render_template("account.html", user=g.user), 1
        )
        return dashboard.workspace_page(page).replace(
            "<head>",
            '<head><link rel="stylesheet" href="/session.css"><script src="/session.js"></script>',
            1,
        )

    return app


def from_env():
    env = os.environ
    raw = env.get("PENNANT_USERS")
    if env.get("PENNANT_USERS_FILE"):
        if raw:
            raise ValueError("Configure just one account source.")
        raw = Path(env["PENNANT_USERS_FILE"]).read_text(encoding="utf-8-sig")
    if not raw or not env.get("PENNANT_STATE_DIR"):
        raise ValueError("Configure PENNANT_USERS or PENNANT_USERS_FILE and PENNANT_STATE_DIR.")
    origin = env.get("PENNANT_ORIGIN") or ("https://" + env.get("RENDER_EXTERNAL_HOSTNAME", ""))
    dsn = env.get("PENNANT_DATABASE_URL")
    if env.get("PENNANT_DATABASE_FILE"):
        if dsn:
            raise ValueError("Choose one database source.")
        dsn = Path(env["PENNANT_DATABASE_FILE"]).read_text().strip()
    if not dsn and ("PENNANT_DATABASE_URL" in env or "PENNANT_DATABASE_FILE" in env):
        raise ValueError("Configured PostgreSQL URL cannot be empty.")
    return create_app(
        env["PENNANT_STATE_DIR"],
        delivery.validate_accounts(raw),
        origin,
        env.get("RENDER_GIT_COMMIT") or env.get("PENNANT_REVISION", "local"),
        env.get("PENNANT_TOKEN_SHA256", ""),
        dsn=dsn,
        event_hash=env.get("PENNANT_EVENT_SHA256", ""),
        metrics_hash=env.get("PENNANT_METRICS_SHA256", ""),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("preview").add_argument("--port", default=8515, type=int)
    new = sub.add_parser("account")
    new.add_argument("name")
    new.add_argument("role", choices=delivery.ROLES)
    new.add_argument("--file", type=Path)
    args = parser.parse_args()
    if args.command == "account":
        password = getpass.getpass("Password (14+ characters): ")
        if getpass.getpass("Confirm password: ") != password:
            parser.error("The passwords did not match.")
        raw = json.dumps(delivery.account(args.name, args.role, password))
        if args.file:
            args.file.parent.mkdir(exist_ok=True, parents=True)
            with args.file.open("x", encoding="utf8") as out:
                out.write(raw)
        else:
            print(raw)
        return
    if args.command == "preview":
        state = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local/share") / "Pennant/preview"
        host, port = "127.0.0.1", args.port
        origin = f"http://{host}:{port}"
        app = create_app(state, None, origin)
        print(f"Pennant preview at {origin}/deployment", flush=True)
    else:
        host, port = "0.0.0.0", int(os.getenv("PORT", 8515))
        app = from_env()
    stop = threading.Event()
    threading.Thread(target=app.extensions["live"].worker, args=(stop,), daemon=True).start()
    threading.Thread(
        target=app.extensions["intelligence"].worker, args=(app.extensions["live"], stop), daemon=True
    ).start()
    serve(
        app,
        host=host,
        port=port,
        threads=6,
        channel_timeout=45,
        connection_limit=100,
        max_request_body_size=8192,
        max_request_header_size=16384,
        expose_tracebacks=False,
    )


if __name__ == "__main__":
    main()
