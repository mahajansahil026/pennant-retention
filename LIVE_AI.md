# Pennant Live AI · Phase 16

## Five-minute demo

Run `python -B production.py preview` from the pinned environment described in [Deployment](DEPLOYMENT.md). Open [Live AI](http://127.0.0.1:8515/live). After first-time setup or login, select **Live AI** in the top navigation.

1. **Overview** shows real recorded events. New installations should have zero submissions. Change the chart between five-minute score counts and mean risk. Select a bar to inspect its value.
2. As an operator select **Run rehearsal**. A private temporary database simulates 60 days, trains on 80 synthetic subscriptions and follows 40 new ones. Inspect the paired Brier scores and decision history. The simulated operator promotes an eligible version and rolls it back. The simplified synthetic patterns demonstrate the controls and provide no estimate of real-world performance.
3. In **Drift & incidents**, expand a signal to compare its training and recent means and cumulative distribution gap. Rehearsal activity shows the scoring hour. The labels show the later follow-up. Choose **Return to live** to leave the exercise.
4. **Model review** shows training eligibility, the review cohort and the operator decision. An actual promotion requires an authenticated operator. A viewer can inspect the results. The rehearsal has no live controls.

## Feed contract

The server processes an event synchronously. A successful response follows the database commit. The browser polls every three seconds and the maintenance worker checks every 15 seconds. This is HTTP ingestion with persistent deduplication. The application has no external message broker.

Send `POST /api/v1/events` with JSON and a dedicated bearer credential or an operator session with matching Origin. Configure `PENNANT_EVENT_SHA256` with the lowercase SHA-256 digest of a random secret of at least 32 bytes from a secret manager. Use separate tokens for direct scoring and monitoring. The server refuses equal configured token digests. Omit an optional digest to disable that integration. Use HTTPS outside the local test network.

| Field | Meaning |
| --- | --- |
| `event_id` | Globally unique ID that is stable across delivery attempts |
| `subject` | Opaque subscription key. Never reuse a canceled subscription key for a new membership. |
| `observed_at` | Integer UTC Unix seconds. Future events are rejected. |
| `type` | `snapshot`, `active` or `cancelled` |
| `tenure_days` | Snapshots only, integer 27–75 |
| `workouts` | Snapshots only, one count of 0–5 per complete membership week, oldest first |

For example, a subscriber with 41 tenure days needs six counts. The [authenticated contract](http://127.0.0.1:8515/api/v1/openapi.json) and **Connect a feed** panel show the payload. A producer should use a transactional outbox, preserve event order per subscription and retry an uncertain delivery with the identical object. A new event returns 201. An identical retry returns 200 with the original response and a duplicate flag. A changed payload with a reused ID returns 409. Reconcile conflicts with the source. Never add a fresh ID just to force a retry through.

A snapshot must be newer than the previous snapshot and no more than five minutes old. Its 30-day observation window begins at server scoring time. Use only completed workouts known at observation time. Cancellation in the interval after scoring through the exact due second counts as churn. A later cancellation establishes survival through the earlier deadline. An `active` event explicitly certifies uninterrupted coverage through its timestamp. Absence of a cancellation does not establish retention. The worker joins early evidence after maturity. Out-of-order evidence that contradicts an earlier observation is rejected. Investigate those records at the source.

Ingestion stores hashed event IDs, keyed pseudonyms, derived features, model scores, timestamps and evidence. Derived data still warrants restricted access. Raw subscription keys and workout arrays are excluded from the ledger. A database backup contains the linkage key. Encrypt backups and restrict access. Retention, deletion, identity mapping and consent depend on the upstream owner.

## Model lifecycle

- Only event-feed scores with verified, mature outcomes enter live fitting. The historical replay and direct scoring editor stay separate. The editor's recorded results use the active model and the manual operator outcome endpoint. The deployment console summarizes the current serving version. Live AI aggregates streamed scores for the frozen base release across model changes.
- Training uses the latest mature score per subscription, capped at 5,000 recent subscriptions. A fit requires 80 distinct subscribers, at least ten examples of each class, 40 labels newer than the last fit, and no outstanding review. The worker fits standardized logistic regression. It verifies predictions from the stored coefficients against the fitted model. A new version starts in shadow mode.
- The first 40 distinct, non-training subscribers scored after the fit form a fixed prospective cohort. Both models score each record before its outcome is known. The gate requires all 40 labels, five or more of each class and Brier improvement of at least 0.005. Lower Brier is better. These are configurable-in-code demonstration thresholds. Small cohorts do not establish statistical certainty.
- An operator may reject a candidate, or promote a passing one. Promotion updates the shared serving pointer. Future events and direct predictions use it. Earlier scores keep their original version. To restore the preceding version, resolve any outstanding candidate first and choose **Roll back**. Stale version requests fail. The frozen historical reports remain unchanged.
- A new offline base release starts its own registry. The deployment retains the linkage key for retries and outstanding evidence. Avoid running different base releases concurrently. Drain writers before the cutover.

## PostgreSQL and two local replicas

The Windows preview uses SQLite and a single process. The scale profile uses PostgreSQL 18, two non-root Waitress containers and Nginx. PostgreSQL stores sessions, activity, predictions, incidents, candidates, reviews and the model registry. Each process has a bounded connection pool. [Transaction-level advisory locks](https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS) coordinate event retries, subscription ordering, evaluation enrollment and maintenance. The bundled raw histories and historical model files stay read-only. Phase 14 request drift remains process-local. The Live AI window is shared.

Use a Linux Docker engine with Compose. From the project folder, generate the private credential files once. Skip the account command if the users file already exists.

```powershell
python scale_checks.py --init .secrets
python production.py account owner operator --file .secrets/users.json
docker compose -f compose.scale.yaml config --quiet
docker compose -f compose.scale.yaml up -d --build --wait
```

Open [the scaled console](http://127.0.0.1:8516/live). Run `docker compose -f compose.scale.yaml up -d --scale app=3 --wait` to add a replica. Use `docker compose -f compose.scale.yaml down` to stop the stack while preserving its volume. Keep the parent credential directory private. The service needs read access to its mounted secrets. The example database and proxy are single points of failure. For a cloud rollout use a managed PostgreSQL instance with verified TLS, a restricted application role, backups, a managed load balancer and a shared canonical HTTPS origin. Configure `PENNANT_DATABASE_URL` or `PENNANT_DATABASE_FILE` on each instance. Failure to connect blocks startup. The existing Render Blueprint remains a single-instance SQLite option.

### Move a previous SQLite installation

1. Stop writes. Retain the original state and make a verified copy with `python state_admin.py backup SOURCE PRIVATE_COPY`. Keep this outside the project and Docker build context.
2. Before starting any app replicas on a new database, provide the target URL to the pinned Python environment as `PENNANT_DATABASE_URL` and run `python migrate.py PRIVATE_COPY`. For the local Compose profile run the following instead, with an absolute path to the copy.

```powershell
docker compose -f compose.scale.yaml build app
docker compose -f compose.scale.yaml up -d --wait db
docker compose -f compose.scale.yaml run --rm --no-deps -v "ABSOLUTE_BACKUP_PATH:/import:ro" app python migrate.py /import
docker compose -f compose.scale.yaml up -d --wait
```

3. The importer checks SQLite integrity and schema, imports both stores in one PostgreSQL transaction, checks counts and advances ID sequences. Existing destination state blocks reimport. Local preview owner credentials and browser sessions are excluded. Supply accounts separately and sign in again. Verify counts, readiness, alert reviews and a test score before directing traffic.
4. Keep SQLite read-only until acceptance. Before accepting new writes you can revert to that original instance. After accepting new writes use PostgreSQL recovery and reconcile the feed before switching databases. The SQLite backup utility does not back up PostgreSQL.

## Incident response

Use an operator session or a dedicated bearer token with digest in `PENNANT_METRICS_SHA256` to scrape `GET /api/live/metrics`. Configure an external Prometheus job named `pennant` with this path and load [the alert rules](alerts.yml). Point Alertmanager at an authorized notification destination. No external notification channel is configured here.

| Signal | Operator response |
| --- | --- |
| Worker delay over 60 seconds | Inspect maintenance failures, locks and database availability. A heartbeat of −1 means no completed cycle. |
| PSI ≥ 0.25 | Inspect the largest changes across the last 200 events after at least 30 scores. Verify units, cohort and missing data before any refit. |
| Missing evidence | Reconcile records more than 24 hours past due with the subscription system. Leave unknowns unlabeled. |
| p95 over 500 ms | Review model checks, pool pressure, write contention and replica health. This measures time through feature scoring, excluding final commit and network. |

Acknowledge a signal to record ownership. It closes automatically when the condition clears. Use the access log and decision history to check the operator and version. Run `python3 -B scale_checks.py` on a Linux Docker host for a disposable migration, concurrent retry and failover test. Run the full suite with `python -B -W error verify_project.py --repeat 2` in the Windows project environment.

## Phase 17 handoff

Connect a permitted producer in staging. Backfill no synthetic observations into live training. Measure delayed-label coverage and model calibration on an independent cohort. Exercise database recovery, route a test alert to the on-call team and determine sustained throughput and promotion thresholds from actual traffic before expanding use.
