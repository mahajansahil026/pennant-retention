"""Disposable two-replica migration, concurrency, failover and restart check."""

import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

import deploy


def provision(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    password = secrets.token_hex(32)
    for filename, value in [("password", password), ("dsn", f"postgresql://pennant:{password}@db/pennant")]:
        with (folder / filename).open("x", encoding="utf8") as file:
            file.write(value)
        (folder / filename).chmod(0o644)  # Private parent, mapped read-only to non-root containers.


def check():
    tag = "scale" + secrets.token_hex(5)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = "http://127.0.0.1:" + str(port)
    token, password = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        provision(root)
        users = root / "users.json"
        users.touch()
        env = dict(
            os.environ,
            PENNANT_PORT=str(port),
            PENNANT_SECRETS=str(root),
            PENNANT_REVISION=tag,
            PENNANT_EVENT_SHA256=hashlib.sha256(token.encode()).hexdigest(),
        )

        def compose(*args, capture=False, data=None):
            return subprocess.run(
                ["docker", "compose", "-f", "compose.scale.yaml", "-p", tag, *args],
                check=True,
                stdout=subprocess.PIPE if capture else None,
                env=env,
                input=data,
                text=True,
            ).stdout

        def check_value(ok, msg):
            if not ok:
                raise RuntimeError(msg)

        try:
            compose("config", "--quiet")
            compose("build", "app")
            generated = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-i",
                    "pennant:" + tag,
                    "python",
                    "-c",
                    "import delivery,sys,json;print(json.dumps(delivery.account('operator','operator',sys.stdin.read())))",
                ],
                input=password,
                text=True,
                capture_output=True,
                check=True,
            )
            users.write_text(generated.stdout)
            users.chmod(0o644)
            compose("up", "-d", "--wait", "db")
            migration = """import tempfile,production,migrate,database,os,pathlib
with tempfile.TemporaryDirectory() as folder:
    app=production.create_app(folder,None,'http://127.0.0.1:8515')
    engine=app.extensions['intelligence']
    engine.decide(dict(scenario={},id=engine.analyze({})['id'],disposition='Reviewed',rationale='Migration exercise'),'operator')
    policy=app.extensions['automation']
    for seq,action in enumerate(('submit','approve')):
        body=dict(settings={},id=policy.report({})['id'],seq=seq,note='Migration workflow',action=action)
        _,status=policy.transition(body,dict(name=['planner','operator'][seq],role=['analyst','operator'][seq]))
        if status!=201: raise ValueError('Could not create simulation queue')
    center=app.extensions['command']
    for seq,(op,data) in enumerate([('create',{}),('consent',dict(member='E00825',days=90,allowed=True,reference='study19')),('advance',{})]):
        req=dict(token='migration_cmd_'+str(seq),revision=seq,approval=2,policy=body['id'],operation=op,data=data)
        center.command(req,'operator')
    service=app.extensions['live']
    service.ingest(dict(type='snapshot',event_id='migration',subject='source',observed_at=service.now(),tenure_days=27,workouts=[1,2,3,4]))
    backend=database.Database(pathlib.Path(os.environ['PENNANT_DATABASE_FILE']).read_text())
    try:
        with backend.connect(None) as db: db.execute("CREATE TABLE migration_probe(id INTEGER)")
        try: migrate.migrate(folder,backend)
        except ValueError as exc:
            if 'empty database' not in str(exc): raise
        else: raise ValueError('Accepted nonempty destination without predictions')
        with backend.connect(None) as db: db.execute("DROP TABLE migration_probe")
        result=migrate.migrate(folder,backend)
        if result['campaigns']!=1 or result['campaign_events']!=3 or result['policy_queue']!=1 or result['policy_log']!=2 or result['business_reviews']!=1 or result['business_reports']!=1 or result['live_scores']!=1 or result['fits']!=4: raise ValueError('Incomplete migration')
        try: migrate.migrate(folder,backend)
        except ValueError: pass
        else: raise ValueError('Overwrote database')
    finally: backend.close()
"""
            compose("run", "--rm", "-T", "--no-deps", "app", "python", "-c", migration)
            compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "100")
            ids = compose("ps", "-q", "app", capture=True).splitlines()
            check_value(len(ids) == 2, "Expected two replicas.")
            deploy.probe(origin, tag)
            browser = build_opener(HTTPCookieProcessor(CookieJar()))
            with browser.open(
                Request(
                    origin + "/login",
                    urlencode(dict(username="operator", password=password)).encode(),
                    headers={"Origin": origin},
                ),
                timeout=10,
            ) as response:
                check_value(response.url.endswith("/deployment"), "Login failed")

            def summary():
                with browser.open(origin + "/api/live", timeout=15) as response:
                    return json.load(response)

            check_value(summary()["stats"]["scores"] == 1, "Migration failed.")

            def check_policy():
                with browser.open(origin + "/api/command", timeout=15) as response:
                    saved = json.load(response)
                    check_value(saved["revision"] == 3 and saved["summary"]["assigned"] == 1, "Lost campaign")
                with browser.open(origin + "/api/command/audit/2", timeout=15) as response:
                    check_value(len(json.load(response)["events"]) == 3, "Lost campaign history")
                with browser.open(origin + "/api/automation", timeout=15) as response:
                    latest = json.load(response)["history"][0]
                check_value(latest["action"] == "approve", "Lost approval")
                retirement = dict(action="retire", seq=latest["seq"], id=latest["policy"],
                                  settings=latest["settings"], note="Pending feedback check")
                req = Request(origin + "/api/automation/transition", json.dumps(retirement).encode(),
                              headers={"Origin": origin, "Content-Type": "application/json"})
                try:
                    with browser.open(req, timeout=15):
                        raise RuntimeError("Retired a policy with outstanding feedback.")
                except HTTPError as error:
                    with error:
                        check_value(error.code == 409 and b"feedback" in error.read(),
                                    "Unexpected retirement response.")
                with browser.open(
                    origin + "/api/automation/queue/" + latest["policy"], timeout=15
                ) as response:
                    check_value(len(response.read().splitlines()) == 1501, "Wrong simulation queue size")

            check_policy()

            def business(path, data):
                req = Request(
                    origin + "/api/intelligence/" + path,
                    json.dumps(data).encode(),
                    headers={"Origin": origin, "Content-Type": "application/json"},
                )
                with browser.open(req, timeout=15) as response:
                    return json.load(response)

            check_value(
                business("analysis", {})["review"]["rationale"] == "Migration exercise", "Missing review"
            )
            with browser.open(origin + "/api/intelligence", timeout=15) as response:
                periods = json.load(response)["archives"]
            with browser.open(origin + "/api/intelligence/weekly/" + periods[-1], timeout=15) as response:
                check_value(b"0 event scores" in response.read(), "Missing original report")
            case = business("analysis", {"capacity": 10})
            business(
                "review",
                dict(
                    scenario=case["scenario"],
                    id=case["id"],
                    disposition="Reviewed",
                    rationale="Replica exercise",
                ),
            )
            now = int(time.time())

            def send(i):
                event = dict(
                    type="snapshot",
                    event_id="evt-" + str(i),
                    subject="sub-" + str(i),
                    observed_at=now,
                    tenure_days=41,
                    workouts=[2, 3, 4, 3, 2, 0],
                )
                return deploy.request(origin + "/api/v1/events", token, event, expected=(200, 201))

            with ThreadPoolExecutor(8) as pool:
                results = list(pool.map(send, list(range(40)) + [0] * 16))
            check_value(
                len({r["prediction_id"] for r in results}) == 40
                and sum(r["duplicate"] for r in results) == 16,
                "Duplicate or missing predictions.",
            )
            for _ in range(4):
                view = summary()
                check_value(view["stats"]["scores"] == 41 and view["retries"] == 16, "Replica disagreement.")
            for replica in ids:
                subprocess.run(["docker", "stop", "-t", "3", replica], check=True)
                check_policy()
                for _ in range(4):
                    check_value(summary()["engine"] == "PostgreSQL", "Session lost after failover.")
                compose("up", "--no-build", "-d", "--wait", "--wait-timeout", "100")
                check_value(summary()["stats"]["scores"] == 41, "State lost on restart.")
                # Allow the resolver to discover the restored peer before stopping the other.
                time.sleep(6)
                check_value(business("analysis", {"capacity": 10})["id"] == case["id"], "Scenario mismatch")
            for _ in range(3):
                review = business("analysis", {"capacity": 10})["review"]
                check_value(review["rationale"] == "Replica exercise", "Lost review after restart")
            print("Weekly report, migrated review and shared scenario review verified.")
            check_policy()
            print("Migrated campaign, retirement guard, audit and queue verified across replica restarts.")
            logs = compose("logs", "--no-color", "app", capture=True)
            check_value(
                not any(
                    value in logs
                    for value in [password, token, "sub-0", "evt-0", "postgresql://", "Replica exercise"]
                ),
                "Log leak.",
            )
            print(
                "Migration, two replicas, shared login, 56 requests, 40 unique scores, 16 retries and failover OK."
            )
        finally:
            compose("down", "--volumes", "--remove-orphans")
            subprocess.run(["docker", "image", "rm", "pennant:" + tag], check=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init", type=Path, help="Create database credentials only, in a private directory.")
    args = parser.parse_args()
    if args.init:
        provision(args.init)
    else:
        check()
