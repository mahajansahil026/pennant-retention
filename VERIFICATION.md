# Pennant verification record

## Render demo

The [hosted application](https://pennant-retention.onrender.com/) was checked against [revision c12502e](https://github.com/mahajansahil026/pennant-retention/commit/c12502e) on December 31, 2026. Two rounds covered viewer and operator sessions at 390 and 1,360 pixels, swapping widths on the second round. Each session opened ten pages and matched the 234 saved replay rows and 36 budget checkpoints. The four sessions passed 142 API checks in total.

The first deployment exposed a mismatch between the visible permission message and the accessible name of a disabled Operations button. The corrected build passed the accessibility checks for the live viewer account and local viewer and analyst tests. One strategy recovery test timed out after a simulated error. It passed on a full rerun and two isolated retries at the same six-second limit. The cause of that delay remains unknown.

This was a single free instance with synthetic scoring and temporary state. Database failover, rollback and multiple approvers were tested separately from the hosted demo. These checks do not measure production capacity.

## Release 1.0.2 regression tests

The Python tests exercise the CLI, artifact writers, local replay, private console, worker recovery, migration, backup, deployment controller and model checks. Install coverage.py 7.18.1 in a development environment with the project dependencies. From the project root, run these commands.

```powershell
python -B -W error -m coverage run --branch --source=. --omit="test_*.py,portfolio/*,scale_checks.py,container_checks.py" -m unittest discover
python -B -m coverage report -m --precision=2
python -B -W error verify_project.py --repeat 2
```

The first two commands measure Python statements and branches on the same files as the 1.0.1 audit. Omit `--branch` to reproduce the original statement-only measurement. The scope excludes tests, the portfolio and the two Docker test drivers. Coverage measures execution and cannot establish correctness for every input. The last command independently rebuilds all artifacts, runs the evidence check and exercises the application in a browser. For container rollback and two-replica PostgreSQL checks, run `python container_checks.py` and `python scale_checks.py` with Docker Compose available. The Render tests simulate HTTP responses and never publish a deployment.

A retrained model loaded in the test process is checked against the release for matching metadata and exact probabilities on every snapshot. The separate clean rebuild checks the model file bytes. Runtime state is disposable in these tests. Keep the published inputs unchanged and use temporary folders for corrupted fixtures.

## Release 1.0.1 review

Each clean build now compares 30 files. The additional file is the checksum for the retention strategy data. The report reader rejects a changed payload even if the model version, dates and row counts still match. Readiness also checks the published model report, strategy data, checksum and experiment JSON. If a report fails validation, rebuild the corresponding artifacts from verified inputs and restart the service.

The snapshot validator checks completed-week boundaries, activity changes and the agreement between text and numeric outcomes before publishing the baseline. Regression tests cover inconsistent rows, damaged strategy reports and readiness. The scorecard tests cover every combination of evaluation period, subscriber segment, method and contact budget. They independently calculate tied ranks for area under the ROC curve, average precision and calibration error.

## Phase 21 portfolio checks

The [release guide](RELEASE.md) covers the source, presentation and local Docker package. The full verifier runs [the evidence check](portfolio/check.py) against each new build. It reconstructs 30-day labels from the supplied cancellation dates, matches the evaluation pools, validates per-Friday rank sequences, compares distinct people and checks the three portfolio budgets. It also verifies local document links. A changed release selection or a changed September 18 example requires a review of the presentation.

The [offline browser test](test_portfolio.cjs) uses Edge without a network connection. It checks five viewport widths, keyboard selection, chart arithmetic, automated accessibility at two sizes, the transcript, video duration and seeking, and text bounds in the two SVG diagrams. Video frames and the printed PDF also require visual review after editing.

The demo starts with the original models and moves to the optimized comparison at 00:59. The two sets of scores are different. On September 18 the original boosted model found eight of ten at 25 and the optimized boosted model found nine. The [interview notes](INTERVIEW.md) walk through this distinction.

## Phase 20 workspace checks

Use the [full verification steps](README.md#verify-the-release) to reproduce the checks. The suite covers all earlier release checks plus navigation between modules, keyboard focus after a menu closes, light and dark themes, protected outcome reports, successful and failed subscriber searches, late responses, console landing pages, mobile access and wave selection by keyboard and chart.

See [the workspace guide](WORKSPACE.md) for the manual walkthrough and limits. The standalone Phase 11 model report remains a verified artifact. The local servers add the navigation and theme after reading it.

## Phase 19 review across Phases 1–19

Run the [full Windows suite](README.md#verify-the-release) twice from a clean checkout. Each pass rebuilds the data and models, compares 29 published artifacts, checks SQLite integrity and runs Python and browser tests. The verifier rejects incomplete exports, manifest omissions and an experiment attached to a different model version. Local checks use isolated state. The interview database, deployment credentials and operational history stay outside the release.

The raw-data check independently reconstructs membership, closed workout weeks, two-week activity changes and the next 30 days of cancellation evidence across 3,058 snapshots. The score checks cover 24 candidate configurations, five time-forward validation folds per configuration and the common September ranking pool. The final training outcome was available on August 30, before the September 1 freeze.

| Method | Top 25 hits | Top 50 hits | Top 100 hits | Distinct churners found at 25 |
| --- | ---: | ---: | ---: | ---: |
| Workout drop | 12 | 30 | 39 | 7 |
| Phase 5 logistic | 20 | 39 | 39 | 12 |
| Phase 5 boosted | 25 | 36 | 39 | 15 |
| Phase 11 logistic | 29 | 39 | 39 | 15 |
| Phase 11 boosted | 30 | 39 | 39 | 15 |

Budgets apply per Friday. There were 39 positive subscriber-weeks among 234 eligible records, covering 17 distinct churners among 79 people. The 100-contact budget includes every eligible record because the weekly pools contain only 57–61 people.

The July selection rule favored logistic regression with 33 hits versus 28 for boosted trees across 125 slots. The September boosted challenger had one more hit and a lower Brier score (0.1205 versus 0.1254). Both found the same 15 people. Keep the July selection fixed and evaluate both on a fresh period before promotion.

| Phase | Additional coverage |
| --- | --- |
| 16 · Live scoring | Duplicate events, delayed outcomes, concurrent work, drift, recovery and approval of model changes |
| 17 · Enterprise intelligence | Scenario limits, exports, report history, independent calculation checks and persisted reviews |
| 18 · Decision studio | Evaluation isolation, evidence thresholds, independent approval, queue access, pause and retirement |
| 19 · Campaign command | Grant expiry, withdrawal, budget enforcement, feedback maturity, retries, audit history, investigation and rollback |

The rehearsal grid covers 648 configurations, including zero budget and the 29/30/31 observation boundary. In this release it produced 74,554 assignments in 1,507 waves. All 56 flagged runs stopped at the first unresolved investigation. With default settings the normal simulation completed eight waves. The disruption simulation stopped after wave three at 39.3% observed retention versus 84.4% forecast. These figures test behavior under generated responses. They cannot establish real customer benefit.

For Linux deployment checks use `python3 -B container_checks.py` and `python3 -B scale_checks.py` with Docker Compose. The second test checks that pending campaign feedback still blocks retirement before and after failover between two app replicas sharing one PostgreSQL database. Hosted workflows, cloud rollout and external alerts require separate verification in the connected environment.

## Phase 15

The extended Windows run matched all 29 artifacts and passed 58 Python tests and 35 JavaScript and browser tests, including scoring isolation, permissions, password throttling, session expiry, delayed labels, degraded health, redaction and recovery. The first pass contained 57 Python tests. The added test confirms that demonstration scores leave live outcomes and drift untouched.

Two Linux Docker Compose rehearsals booted a read-only non-root service, scored a prediction, moved to another revision and rolled back to the first while retaining the same prediction ID. The container checks also required missing credentials to block startup. The final rehearsal checked the scoring container's structured logs before replacement.

Both GitHub workflows passed actionlint 1.7.12 and the Blueprint passed Render's published JSON Schema. The controller tests simulate Render responses. A live Render deployment, hosted workflow execution and alert delivery require a connected service and repository. See the [deployment guide](DEPLOYMENT.md) for those checks.

## Phases 1–14

**Two independent rebuilds passed.** Each matched 29 published artifacts and passed 44 Python tests plus 32 JavaScript and browser tests. No tests were skipped. All seven local service checks passed after restart.

This record covers Phases 1–14 on Windows with Python 3.15.2, the pinned ML packages, Node.js 26.13.0, Microsoft Edge, Playwright Core 1.66.1 and axe-core 4.14.1. The serving model is `49537c2c4d9a47e0` from run `2a99bd35e644b496`.

Use [the full verification command](README.md#verify-the-release) to rebuild and retest from the two raw CSVs. Each pass runs in its own temporary project and starts an isolated server. The generated HTML includes a build time, so the checker verifies the report checksum against its own manifest before comparing report content with that timestamp removed. Operational event history is stored separately and can change between runs.

## What was checked

| Phase | Evidence |
|---|---|
| 1 · Cohort | The raw dates and completed workout totals reconcile for all 116 eligible subscribers on July 31. There are 13 observed cancellations in the next 30 days. |
| 2 · Data pipeline | 260 subscribers and 1,416 workout records yielded 1,338 usable workout rows and 78 excluded rows. Duplicate, missing-value, empty-batch and failed-publication tests protect the prior database. |
| 3 · Weekly snapshots | 3,058 rows cover 31 Fridays. 1,158 have comparable activity. The as-of checks include signup, cancellation, incomplete follow-up and future workout changes. |
| 4 · Workout baseline | All 1,158 ranks and 93 weekly budget rows reconcile with the source data and exported tables. |
| 5 · Prediction models | The three rankings use the same 234 September subscriber-weeks. At 25 slots per Friday the baseline, logistic model and boosted trees identified 12, 20 and 25 churn-positive records respectively. |
| 6–7 · Replay and budgets | Late responses cannot reveal another week's outcomes. The budget explorer caps lists at the available subscriber count and keeps blind exports free of labels. |
| 8–10 · Profiles, reliability and walkthrough | Tests cover activity histories, score explanations, threshold ties, single-class samples, error drill-downs, navigation, reveal failures and restoring the previous session after the walkthrough. |
| 11 · Optimization | All 24 candidate settings are evaluated with time-forward validation. The verification covers the training cutoff, calibration, feature availability, saved probabilities, scorecards and artifact integrity. |
| 12 · Explanations and strategy | All 33,696 workout scenarios across the four models are compared with independent feature calculations. Checks also cover contribution sums, subscriber-level resampling and break-even limits. |
| 13 · Experimentation | Retraining uses 12,000 synthetic participants and reproduces scores for 6,000 separate evaluation participants. Altered outcomes cannot change contact selections. Delayed imports cannot overwrite an unrelated tab or CSV. |
| 14 · Operations | The API scoring function reproduces all 234 frozen scores to 12 decimal places. Tests cover malformed requests, review persistence, drift windows, failure recovery and damaged shadow models or summaries. |

## Additional checks during this review

- The running dashboard was exercised across 720 combinations of view, week, model, budget and outcome visibility. The budget calculations matched direct counting in 3,600 comparisons.
- The JavaScript optimizer and Python policy evaluator made the same 240,000 decisions across two rules, 6,000 synthetic participants and 20 combinations of capacity and costs. Estimated policy values also agreed.
- The layout suite visited 24 views at eight widths from 320 to 1,440 pixels. Automated accessibility scans ran at the smallest and largest sizes. The scans do not establish full accessibility conformance.
- The live service restarted with the same saved metrics, fitted model bytes, prior events and review records. Its four weekly shadow versions were regenerated to include report metadata in their integrity checks.

## Interpretation

The frozen Phase 11 model found 29 of 39 churn-positive weekly records at the top-25 cutoff. The weekly refits found 26. September includes overlapping observations, so these counts describe weekly decisions and cannot be read as distinct customers. The campaign cohorts are simulated. A prospective randomized pilot would still be needed to measure real retention impact. The service was tested locally on loopback.
