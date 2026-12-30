"""Render release controller and read-only production monitor. Standard library only."""

import argparse
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPRedirectHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url, key=None, payload=None, expected=(200,)):
    headers = {"Accept": "application/json"}
    body = None
    if key:
        headers["Authorization"] = "Bearer " + key
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    try:
        # The first probe may wake a suspended free instance. Bound subsequent requests tightly.
        timeout = 90 if url.endswith("/livez") and payload is None else 12
        with build_opener(NoRedirect).open(Request(url, body, headers), timeout=timeout) as response:
            code, data = response.status, response.read(2_000_000)
    except HTTPError as exc:
        with exc:
            code, data = exc.code, exc.read(4096)
    if code not in expected:
        raise RuntimeError(f"Unexpected HTTP {code} from {url.split('?')[0]}")
    return json.loads(data) if data else {}


def probe(origin, revision=None, attempts=3):
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+|http://127\.0\.0\.1:\d+", origin):
        raise ValueError("Use a public HTTPS origin or a local test port, without a trailing slash.")
    if type(attempts) is not int or attempts < 1:
        raise ValueError("At least one health check attempt is required.")
    while True:
        try:
            live = request(origin + "/livez")
            check = request(origin + "/readyz")
            denied = request(origin + "/api/weeks", expected=(401,))
            if (live.get("live") is not True or check.get("ready") is not True or
                    not check.get("revision") or revision and revision != check["revision"] or
                    denied.get("error") != "Sign in required."):
                raise RuntimeError("Health, version or authentication check failed.")
            print("Readiness, revision and anonymous access checks passed.")
            return
        except (RuntimeError, OSError, URLError, ValueError, AttributeError):
            attempts -= 1
            if not attempts:
                raise
            time.sleep(5)


def deploy_id(value):
    if not re.fullmatch("dep-[a-zA-Z0-9]+", value):
        raise ValueError("Invalid deployment ID.")
    return value


def commit(value):
    if not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("Expected a full Git commit.")
    return value


class Render:
    def __init__(self, service, key, origin):
        if (not re.fullmatch("srv-[a-zA-Z0-9]+", service) or not key or
                not re.fullmatch("https://[a-zA-Z0-9.-]+", origin)):
            raise ValueError("Configure service ID, Render API key and HTTPS origin.")
        self.base = "https://api.render.com/v1/services/" + service
        self.key, self.origin = key, origin

    def api(self, route, payload=None):
        return request(self.base + route, self.key, payload, (200,) if payload is None else (201, 202))

    def recent(self):
        return [item["deploy"] for item in self.api("/deploys?limit=100")]

    def wait(self, release, revision):
        end = time.monotonic() + 1200
        while time.monotonic() < end:
            detail = self.api("/deploys/" + deploy_id(release))
            status = detail["status"]
            if status == "live":
                if detail["commit"]["id"] != revision:
                    raise RuntimeError("Render reported an unexpected commit. Inspect before retrying.")
                return
            if status not in ("created", "queued", "build_in_progress", "update_in_progress",
                              "pre_deploy_in_progress"):
                raise RuntimeError("Render deployment ended with " + status)
            time.sleep(10)
        raise TimeoutError("Deploy still pending. Inspect the service before retrying.")

    def rollback(self, target):
        target = deploy_id(target)
        saved = self.api("/deploys/" + target)
        if saved["status"] != "deactivated":
            raise RuntimeError("Select a previously live, inactive deployment for this service.")
        revision = commit(saved["commit"]["id"])
        result = self.api("/rollback", {"deployId": target})
        if not result.get("id"):
            raise RuntimeError("Rollback accepted without a deployment ID. Check Render before retrying.")
        self.wait(result["id"], revision)
        probe(self.origin, revision)
        print("Verified rollback to", revision)

    def release(self, revision):
        revision = commit(revision)
        recent = self.recent()
        if any(item["status"] in ("created", "queued", "build_in_progress", "update_in_progress",
                                  "pre_deploy_in_progress") for item in recent):
            raise RuntimeError("A deployment is already in progress.")
        previous = next((d for d in recent if d["status"] == "live"), None)
        if previous:
            probe(self.origin, commit(previous["commit"]["id"]))
            print("Previous deployment", deploy_id(previous["id"]))
        submitted = self.api("/deploys", {"commitId": revision})
        release = submitted.get("id")
        if not release:
            # HTTP 202 can omit the response body. Do not retry a mutating request.
            seen = {item["id"] for item in recent}
            for _ in range(12):
                time.sleep(5)
                fresh = [d for d in self.recent() if d["id"] not in seen and
                         (d.get("commit") or {}).get("id") == revision]
                if len(fresh) == 1:
                    release = fresh[0]["id"]
                    break
            if not release:
                raise RuntimeError("Queued release could not be identified. Check Render.")
        self.wait(release, revision)
        try:
            probe(self.origin, revision)
        except (RuntimeError, OSError, ValueError, AttributeError):
            if previous and self.api("/deploys/" + release)["status"] == "live":
                print("New deployment failed its smoke checks. Restoring the previous deployment.")
                self.rollback(previous["id"])
            raise
        print("Verified deployment", release, revision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("monitor", "release", "rollback"))
    args = parser.parse_args()
    origin = os.environ["PENNANT_URL"]
    if args.action == "monitor":
        probe(origin, os.getenv("EXPECTED_REVISION"))
    else:
        render = Render(os.environ["RENDER_SERVICE_ID"], os.environ["RENDER_API_KEY"], origin)
        if args.action == "rollback":
            render.rollback(os.environ["ROLLBACK_ID"])
        else:
            render.release(os.environ["GITHUB_SHA"])
