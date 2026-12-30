# Pennant deployment guide

For Phase 16 event ingestion, operator controls and the PostgreSQL scale profile, see [Live AI](LIVE_AI.md). This guide covers the original single-instance profile.

## Choose a runtime

| Runtime | Purpose | Where state lives |
| --- | --- | --- |
| `python -B dashboard.py` on 8501 | Original loopback interview demo, open access | `data/phase14` |
| `python -B production.py preview` on 8515 | Private local console, first visit creates the operator | `%LOCALAPPDATA%\Pennant\preview` on Windows |
| Docker Compose on loopback | Production settings with supplied accounts | Named volume mounted at `/var/lib/pennant` |
| Render Free web service | Single-instance HTTPS demo | Temporary SQLite databases inside `/tmp/pennant/state` |

The application bundles a frozen model and fictional replay data. It starts only when the model, supporting reports, and database are usable. The production process uses Waitress, runs as UID 10001 in Docker and reads account hashes from a secret. Keep the development server and preview off public networks. On a shared computer, use provisioned accounts instead of first-visit setup.

## Run locally

From the project folder, use Python 3.15.2 and the pinned dependencies. On the original Windows installation the Python environment already exists.

```powershell
$pythonExe = Join-Path $env:LOCALAPPDATA 'venvs\pennant-churn\Scripts\python.exe'
& $pythonExe -m pip install -r requirements-production.txt
& $pythonExe -B production.py preview
```

Open [the console](http://127.0.0.1:8515/deployment). Use a lowercase username starting with a letter, 3–40 characters, and a password of 14–256 characters. Preview registration closes after the first account. To change ports add `--port 8517`. The first account remains in the same preview directory.

### Compose

Use a Linux Docker engine and Docker Compose v2 or newer. Provision an account once with the password prompt. The command refuses to overwrite an existing file. Store the file in a private directory and grant the container user read access.

```powershell
& $pythonExe -B production.py account owner operator --file .secrets/users.json
$env:PENNANT_PORT = "8516"
docker compose config --quiet
docker compose up -d --build --wait
$env:PENNANT_URL = "http://127.0.0.1:8516"
& $pythonExe -B deploy.py monitor
docker compose logs --tail 20
```

Open [the container console](http://127.0.0.1:8516/deployment). Use `docker compose down` to stop it and preserve its data. The Compose configuration uses a read-only root filesystem, temporary scratch space, dropped capabilities, bounded log files and a persistent volume. Set `PENNANT_REVISION` to a distinct tag per release. To restore an earlier image, set the earlier tag and run `docker compose up -d --no-build --wait`. The production image can also be imported with `docker load -i pennant-phase21-tested.tar.gz` and selected with `$env:PENNANT_REVISION = "phase21-tested"`.

## Access and data boundaries

| Role | Inspect dashboards and diagnostics | Test or record predictions | Review alerts, refit shadows, record outcomes and inspect access history |
| --- | --- | --- | --- |
| Viewer | Yes | No | No |
| Analyst | Yes | Yes | No |
| Operator | Yes | Yes | Yes |
| Integration token | No | Record predictions only | No |

All signed-in roles can inspect the fictional subscriber histories and historical outcomes. The replay's reveal control is an interview aid. Grant access accordingly. The experiment planner keeps account-specific drafts in browser storage. Use separate browser profiles on shared machines. The cloud service does not synchronize drafts.

Generate each account with `python production.py account NAME ROLE` and combine its top-level entry into a single JSON object for `PENNANT_USERS`. The CLI outputs an Argon2id verifier. Keep this object private. Use either this variable or `PENNANT_USERS_FILE`. Restart the service after rotation. Role or password changes invalidate old sessions on the next request. Production has no public registration. Sessions expire after 30 idle minutes or eight hours total. Diagnostic polling does not extend them. Six failed password checks in five minutes temporarily block further checks for that account.

Serve HTTPS behind a trusted TLS terminator. Render supplies the service hostname. For a custom domain set `PENNANT_ORIGIN` to its exact HTTPS origin without a trailing slash and set the workflow URL accordingly. Keep the backend inaccessible directly. The service checks Host and Origin for browser writes. The HTTPS cookie is Secure, HttpOnly and SameSite Strict. The HTTP exception is for loopback testing. Restrict access to the upstream at the provider and set external traffic limits before wider use.

## Render and GitHub Actions

1. Use a trusted private GitHub repository with branch protection for `main`. Preserve the supplied `.gitattributes` because the release manifests check exact bytes, including report line endings. Never check in secrets, local audit data, or untrusted model binaries. Review the [source usage terms](https://theworkgym.com/datasets/customer-churn/) before redistributing data.
2. Run `python -B -W error verify_project.py --repeat 2` before release. The [Blueprint](render.yaml) uses [Render Free](https://render.com/docs/free) with no disk or external database. Sleep, restart or redeploy clears the SQLite state, including sessions, feedback, approvals and audit history. The frozen model and historical data load from the image. Use only synthetic inputs for this demo.
3. Create a Docker web service from the private repository or use [Render Blueprints](https://render.com/docs/blueprint-spec). Set `PENNANT_USERS` as a protected environment value or use a Render secret file and point `PENNANT_USERS_FILE` to it. Configure exactly one account source. Keep automatic deployments off. Allow for a cold start, then verify that `/readyz` returns 200 and the expected Git revision. Keep scheduled monitoring disabled for the free demo so the instance can sleep. Steps 4–6 cover optional CI for an always-on service.
4. In GitHub set repository variables `PENNANT_URL` to the exact public HTTPS origin and `RENDER_SERVICE_ID` to the service ID. Configure a protected `production` environment restricted to main, with required reviewers where available. Add `RENDER_API_KEY` as an environment secret with the minimum service read, deploy and rollback permissions. Keep application passwords and scoring tokens out of CI.
5. Run **Verify and release** on main with **release**. The Windows job rebuilds and runs the full suite twice. The Linux job builds and exercises two Docker revisions. Both must pass. The controller submits the specific tested commit to [Render's deployment API](https://api-docs.render.com/reference/create-deploy), polls its status and matches the live revision. Render rebuilds the image from that commit. Image digest promotion across registries is outside this workflow.
6. Leave `PENNANT_AUTO_DEPLOY` unset for manual release. Set the repository variable to `true` only to release successful pushes to main after the environment gate. Stale push builds are rejected. The scheduled [monitor](.github/workflows/monitor.yml) starts when the URL variable is set. It checks liveness, readiness and denial of anonymous data access approximately every 15 minutes. Subscribe the on-call maintainer to GitHub Actions failure notifications and exercise the workflow manually. There is no external paging destination configured.

### Release recovery

* If a build fails before becoming live, check Render's build and startup logs. A queued or timed-out release can still be running. Verify its actual status before resubmitting.
* On a failed post-release smoke check, the controller rechecks the failed revision's deployment status. If it is still live and a healthy previous release was identified, it attempts [rollback](https://api-docs.render.com/reference/rollback-deploy), verifies recovery, and leaves CI red for investigation.
* For operator recovery, choose **rollback** and the previously live, inactive `dep-...` ID in **Verify and release** on main. This bypasses a new build and still uses the protected environment. Check the console and logs after recovery. The initial rollout has no automatic fallback. The public probe checks availability and access, so also sign in and verify a test score.
* Rollback preserves database contents. Use backward-compatible schema changes and back up both databases before migrating. If the current service is already failing preflight, use the explicit rollback path to an available known-good revision.

## Scoring and outcomes

The [OpenAPI document](http://127.0.0.1:8515/api/v1/openapi.json) is available after login. The production host serves the same path. Requests must be JSON objects up to 4,096 bytes.

- `GET /livez` answers if the process is up. `GET /readyz` checks the release, serving and uplift bundles, saved shadows, reports, scoring probe and both databases. Detailed health is restricted to `GET /api/v1/health`.
- In **ML operations → Prediction API**, run the example with the follow-up box clear. This uses the real model and leaves the live prediction ledger and drift sample untouched. Select follow-up only for a record you can reconcile later.
- `POST /api/v1/predict` records a live prediction. Supply 27–75 days of tenure and one whole count of 0–5 per completed membership week, oldest first. For example, send `{"tenure_days":41,"workouts":[3,4,3,2,1,0]}`. Save the returned `prediction_id`, `scored_at` and `followup_due` in the calling system. Each accepted request creates a distinct record.
- For server-to-server prediction use a random 32-byte or longer token from your secret manager. Configure only its lowercase SHA-256 hex digest in `PENNANT_TOKEN_SHA256`. The client sends the original value in the HTTPS Authorization header using the Bearer scheme. Omit the variable to disable integration access.
- At or after 30 × 24 hours, submit the observed result through the console or `POST /api/v1/outcomes` with an operator session and matching Origin. Send `{"prediction_id":"<32 lowercase hex characters>","churn":1}` for churn or 0 for remaining subscribed through the window. Repeating a matching label is safe. Early or conflicting labels return 409. Calendar completion cannot verify the external truth of the label.
- Outcome coverage and Brier score are scoped to the serving model version. Missing labels are excluded from the score. Review coverage before interpreting performance. Unknown outcomes must stay unknown. The fictional replay never supplies live labels.

## Logging and recovery

The gateway emits structured request logs to stdout with revision, request ID, role, route, response status and latency. Inspect them in the hosting service's log viewer. The response's `X-Request-ID` links failures to log entries. No body, credential, query string, raw workout history or prediction ID is emitted by the gateway. The operator view shows the last 40 audit events. The traffic chart covers the current revision's most recent 12 five-minute buckets. It excludes readiness and background console polls. Traffic buckets are retained for seven days. Set retention for audit and outcome data with the data owner before real use.

The state directory contains `operations.sqlite` and `delivery.sqlite`. Quiesce writes and stop the service for a consistent pair. With the pinned interpreter and a mounted state directory, use fresh destination directories.

```text
python state_admin.py backup STATE_DIRECTORY PRIVATE_BACKUP_DIRECTORY
python state_admin.py restore PRIVATE_BACKUP_DIRECTORY NEW_STATE_DIRECTORY
```

The tool verifies SQLite integrity, clears sessions from copies and checks backup hashes before restoring. It refuses to overwrite a destination. Store the backup and its manifest in access-controlled, encrypted storage off the service disk. The manifest detects accidental corruption. Authenticate the backup source separately. Point a test instance at the restored directory, supply the matching credentials and verify health, a test score and expected counts before switching over. Use the hosting provider's disk recovery process if direct offline access is unavailable.

## Release verification

Run the [full regression suite](README.md#verify-the-release) on Windows. For a separate Docker test run `python3 -B container_checks.py` from a Linux host with Compose. The test creates unique temporary credentials and a disposable project, checks refusal to boot without users, scores a request, checks bearer scope and redacted logs, replaces the image, restores the prior tag and verifies the prediction survived. It removes only that test project's containers, volume and generated tags.

The local rehearsals exercise real Windows browsers, Linux containers, SQLite and the saved model. Render API behavior is covered by simulated response tests. Live cloud identity, TLS, commit delivery, hosted notifications, disk permissions and provider rollback still need verification on the chosen service.

## Phase 16 handoff

Connect a trusted outcome feed with an external prediction-to-customer mapping, reconcile retries, and measure label completeness. Keep tracking opt-in during demonstrations. Before production scale, set an availability objective, validate alert delivery, schedule protected off-host backups, and test restoration against that objective. Migrate the two local databases and session coordination before adding multiple instances. Promote models only after a new chronological evaluation.
