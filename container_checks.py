"""Build and exercise two revisions against a disposable Docker Compose volume."""

import hashlib
import os
import secrets
import socket
import subprocess
import tempfile
from pathlib import Path

import deploy


def check():
    project = "pennantqa" + secrets.token_hex(5)
    token = secrets.token_urlsafe(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = "http://127.0.0.1:" + str(port)
    image = "pennant:" + project
    with tempfile.TemporaryDirectory() as temp:
        users = Path(temp) / "users.json"
        users.touch(mode=0o644)
        env = dict(os.environ, PENNANT_REVISION=project, PENNANT_PORT=str(port),
                   PENNANT_USERS_PATH=str(users), PENNANT_TOKEN_SHA256=hashlib.sha256(token.encode()).hexdigest())

        def compose(*args, capture=False):
            return subprocess.run(["docker", "compose", "-f", "compose.yaml", "-p", project, *args],
                                  check=True, env=env, stdout=subprocess.PIPE if capture else None, text=True).stdout

        def inside(script):
            return compose("exec", "-T", "pennant", "python", "-c", script, capture=True).strip()

        def boot(tag):
            env["PENNANT_REVISION"] = tag
            compose("up", "--no-build", "-d", "--wait", "--wait-timeout", "90", "--force-recreate")
            deploy.probe(url, tag)
            if inside("import os; print(os.getuid(),os.statvfs('/').f_flag & os.ST_RDONLY)") != "10001 1":
                raise RuntimeError("Expected a read-only non-root container.")

        try:
            compose("config", "--quiet")
            compose("build")
            result = subprocess.run(["docker", "run", "--rm", image], capture_output=True, text=True, timeout=45)
            if not result.returncode or "Configure PENNANT_USERS" not in result.stderr:
                raise RuntimeError("Server must refuse to boot without credentials.")
            script = """import delivery,json,secrets,pathlib
for name in ['data/phase14','data/phase15','.secrets','.git','.env']:
    if pathlib.Path(name).exists(): raise RuntimeError('Unexpected build input '+name)
print(json.dumps(delivery.account('operator','operator',secrets.token_urlsafe(32))))"""
            users.write_bytes(subprocess.check_output(["docker", "run", "--rm", image, "python", "-c", script]))
            users.chmod(0o644)  # Private temporary parent, readable inside the non-root container.
            boot(project)
            payload = {"tenure_days": 41, "workouts": [3, 4, 3, 2, 1, 0]}
            result = deploy.request(url + "/api/v1/predict", token, payload)
            deploy.request(url + "/api/v1/health", token, expected=(403,))
            if not 0 <= result["risk_30d"] <= 1:
                raise RuntimeError("Scoring failed.")
            logs = compose("logs", "--no-color", capture=True)
            if '"route": "/api/v1/predict"' not in logs:
                raise RuntimeError("Scoring request missing from structured logs.")
            if any(secret in logs for secret in (token, "argon2id", "tenure_days", result["prediction_id"])):
                raise RuntimeError("Sensitive log data.")
            saved = """import sqlite3
with sqlite3.connect('/var/lib/pennant/delivery.sqlite') as db:
    print(db.execute('select id from predictions').fetchone()[0])"""
            env["PENNANT_REVISION"] = project+"b"
            compose("build")
            for tag in (project+"b", project):
                boot(tag)
                if inside(saved) != result["prediction_id"]:
                    raise RuntimeError("Lost prediction on replacement or rollback.")
            print("Two revisions, scoring, state persistence and rollback verified.")
        finally:
            compose("down", "--volumes", "--remove-orphans")
            subprocess.run(["docker", "image", "rm", image, image+"b"], check=False)


if __name__ == "__main__":
    check()
