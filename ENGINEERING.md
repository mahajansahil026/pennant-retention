# Pennant engineering notes

**Phase 20** brings the dashboards into a single workspace with seven main sections. Start with the [executive overview](http://127.0.0.1:8501/) or open the [private console](http://127.0.0.1:8515/deployment). The [workspace guide](WORKSPACE.md) covers search, keyboard shortcuts, display settings, testing and release preparation.

<details>
<summary>Enterprise tools and phase guides</summary>

**Phase 19** adds [Campaign command](http://127.0.0.1:8515/command). Rehearse a contextual bandit, investigate a simulated disruption and manage approved campaigns with explicit permission, feedback and audit controls. The [command guide](COMMAND.md) covers the demonstration, statistical assumptions, recovery and Phase 20 handoff.

**Phase 18** adds [Decision studio](http://127.0.0.1:8515/automation). Compare personalized actions with risk-first selection, inspect uncertainty and trial evidence, rehearse dual approval and monitor automatic shadow retraining. The [decision guide](DECISIONS.md) covers the simulation, safeguards, methods and Phase 19 handoff.

**Phase 17** adds [Enterprise intelligence](http://127.0.0.1:8515/intelligence). Explore modeled customer value and revenue at risk, ask questions about the replay, compare outreach scenarios and review weekly executive reports. The [intelligence guide](INTELLIGENCE.md) includes the walkthrough, assumptions, audit workflow and Phase 18 handoff.

**Phase 16** adds [Live AI operations](http://127.0.0.1:8515/live). Sign in, select **Live AI** and run the operator rehearsal for an isolated demonstration. The [live operations guide](LIVE_AI.md) covers the event API, automatic outcomes, retraining, approval, monitoring, PostgreSQL migration and replica testing.

</details>

**Phase 15** adds an [authenticated deployment console](http://127.0.0.1:8515/deployment). The [deployment guide](DEPLOYMENT.md) covers local setup, Docker, Render, GitHub Actions, access roles, monitoring, API integrations and recovery. Run the preview on Windows with the existing project environment.

```powershell
$pythonExe = Join-Path $env:LOCALAPPDATA 'venvs\pennant-churn\Scripts\python.exe'
& $pythonExe -m pip install -r requirements-production.txt
& $pythonExe -B production.py preview
```

Create your local operator account on first use. This preview has separate state from the original interview demo below. Keep the unauthenticated demo on loopback.

Run `python -B dashboard.py` from this folder and open [Executive overview](http://127.0.0.1:8501/). Choose **Start walkthrough** for the seven-step interview demo. The [Phase 10 notes](#phase-10--executive-overview-and-interview-mode) include the example decision, keyboard controls and verification commands.

For the optimization experiments open [Model lab](http://127.0.0.1:8501/model-lab) or the [standalone report](data/phase11/report.html). Both show September outcomes. The dashboard asks before opening this report during a blind replay.

Open [Retention strategy](http://127.0.0.1:8501/strategy) for the four optimized models, local and global explanations, workout scenarios, risk segments and an outreach budget simulation. The **Strategy** link from a replay profile carries its date, subscriber and budget into a separate tab.

Open [Experiment lab](http://127.0.0.1:8501/experiments) for a randomized campaign simulation, uplift modeling, contact allocation and a separate local A/B planner.

Open [ML operations](http://127.0.0.1:8501/ops) for historical performance, feature and prediction drift, versioned retraining, simulated policy validation and a running local prediction service. The replay link asks before revealing September outcomes.

## Verification workflow

See the [verification record](VERIFICATION.md) for coverage and [release verification](DEPLOYMENT.md#release-verification) for deployment checks. Install `requirements-production.txt` before running the full suite.

The full verification command uses the pinned Python environment described in [Phase 5](#run-phase-5-on-windows), Node.js, Microsoft Edge, Playwright Core and axe-core. On this Windows setup the browser dependencies live outside the project. Install them once if missing.

```powershell
$qaDir = Join-Path $env:TEMP 'pennant-qa'
npm.cmd install --prefix $qaDir playwright-core@1.66.1 axe-core@4.14.1 --no-audit --no-fund
```

From the project folder, run the following to check the bundled release twice. An existing dashboard can stay open.

```powershell
$pythonExe = Join-Path $env:LOCALAPPDATA 'venvs\pennant-churn\Scripts\python.exe'
& $pythonExe -B -W error verify_project.py --repeat 2
```

Each pass starts from the two source CSVs in a new temporary directory. It builds the data, models, explanations, trials and shadow registry, verifies published checksums, and compares 30 generated artifacts against the project copy. The comparison ignores the HTML build timestamp and the corresponding report checksum after verifying that checksum separately. The operations database has a separate integrity check because its event history changes with use.

Python tests run with warnings treated as errors. Browser tests use a temporary server on an available loopback port and fresh browser storage. They include replay controls, explanations, exports, retry paths, assignment imports, the scoring API, responsive layouts and automated accessibility checks. The gateway suite tests access roles, live scoring, scenario reviews, independent approval and campaign feedback. The campaign grid runs 648 combinations of wave size, budget, exploration and disruption. Your active contact plans and audit records stay separate. Use the same Python and package versions as the bundled release for the byte comparisons.

## Phase 1 | Who churned in the next 30 days?

Open [the first cohort](data/cohort_2026-07-31.csv) to see one row per member who was subscribed at the close of July 31, 2026. Of 116 eligible members, 13 cancelled between August 1 and August 30 inclusive. The other 103 completed the window without a recorded cancellation.

## Source and scope

The Work Gym publishes fictional subscriber histories for Pennant, a fitness app. The 260 subscriber records include exact signup and cancellation dates. A second table contains 1,416 weekly workout records. Together they let us reconstruct what was known on a particular day and verify what happened afterward. These few hundred simulated subscribers are suitable for building and checking the workflow. Future model results will describe this sample. [Dataset description and usage terms](https://theworkgym.com/datasets/customer-churn/)

The original [subscriber records](data/raw/subscribers.csv) and [weekly workouts](data/raw/workouts.csv) are included unchanged. The published data covers April through October 2026, with an October 31 cancellation visible in the file. We use October 31 as the last observed date.

## How to read a row

| Column | Meaning |
|---|---|
| `subscriber_id` | Join key for inspecting the same member in the source files. |
| `snapshot_date` | End of the day when we check membership. Include signups through this date and exclude cancellations through this date. |
| `signup_date`, `tenure_days` | Membership start and elapsed calendar days at the snapshot. |
| `workouts_in_completed_weeks` | Total logged workouts across all weeks ending by the snapshot. Each source week covers seven days starting on `week_start`. A zero can also mean a new member has yet to complete a week. |
| `window_end` | Last day in the 30-day window, inclusive. |
| `cancelled_in_window_on` | Cancellation evidence for positive labels. Blank for everyone else. |
| `churn_next_30d`, `outcome` | 1 for an observed cancellation in the window, 0 after the full window passes without one, blank for an unresolved window (`pending`). |

For future modeling, use tenure and historical workouts as candidate inputs. The cancellation evidence, numeric label, and outcome text belong to evaluation.

## Verify it yourself

1. Open the subscriber file. Keep signups on or before July 31. Exclude anyone who cancelled on or before July 31. From the 260 source members, this excludes 123 future signups and 21 earlier cancellations, leaving 116.
2. Within those 116, count cancellations dated August 1 through August 30. The result is 13, or 11.2% of the cohort.
3. Check member 10034. Their August 16 cancellation gives them a 1. Member 10028 cancelled September 13, so their July 31 row gets a 0. Member 10258 cancelled August 1 and counts on the first day of the window.
4. To verify activity, filter the workouts file to one member and sum records with `week_start` on or before July 25. July 25 is the last week start whose seven days were complete at the snapshot.

## Rebuild locally

Run from this folder with Python 3.8 or newer. The script uses only the standard library and the included CSV files.

```powershell
python build_cohort.py
```

To try another snapshot, run `python build_cohort.py --snapshot 2026-10-15`. This produces a separate dated CSV. The source stops on October 31, so members still under observation have a pending outcome unless their cancellation was already recorded.

## Phase 2 | Rebuild and audit the data

Run the pipeline from the project directory.

```powershell
python data_pipeline.py
python -m unittest -v test_data_pipeline
```

The first command prints the audit and writes [the clean database](data/clean.sqlite). The cohort command above also refreshes this database before it reads the two clean tables. The second command builds the database twice from the bundled CSVs, compares the resulting files byte for byte, and tests duplicate and missing-value handling with a small fixture.

| Source | Input rows | Duplicate rows | Missing required values | Excluded rows | Clean rows |
|---|---:|---:|---:|---:|---:|
| Subscribers | 260 | 0 | 0 | 0 | 260 |
| Weekly workouts | 1,416 | 0 | 0 | 78 | 1,338 |

Subscriber IDs identify members. Each subscriber ID and week start together identify a workout record. The pipeline trims whitespace, validates ISO dates and integer fields, and collapses identical records after normalization. Conflicting values for the same key, missing required fields, or an unknown subscriber stop the build. A successful run replaces the previous database in one step.

The 192 blank cancellation dates mean no recorded cancellation through October 31. They are stored as SQL NULL. Five subscribers have no workout records and remain in the subscriber table.

Across 33 members, 78 weekly records start after the recorded cancellation date. Their 154 workouts are stored in `excluded_workouts`, with the week, cancellation date and reason available for inspection. Weeks spanning a cancellation remain eligible because the individual workout dates are unknown. The clean activity total is 2,959 workouts, reconciling to 3,113 in the source.

Open `clean.sqlite` in a SQLite viewer and run these queries to inspect the results.

```sql
SELECT * FROM quality_audit ORDER BY source_table, metric;
SELECT * FROM excluded_workouts ORDER BY subscriber_id, week_start;
```

## Phase 3 | Weekly customer snapshots

[Open the weekly snapshots](data/weekly_snapshots.csv). Each row represents one subscribed member at the close of a Friday. The export has 3,058 rows for 260 members across 31 Fridays, from April 3 through October 30, 2026. It uses the clean SQLite tables. After updating the raw files, run the Phase 2 pipeline first.

```powershell
python build_weekly_snapshots.py
python -m unittest discover -v
```

### Reading the activity columns

Workout weeks start on each member's signup weekday. We assume a weekly total becomes available at the end of its seventh day. The source has no ingestion timestamps to verify reporting delays. A Friday snapshot can therefore use different last completed week ends for different members.

| Column | Meaning at the close of the snapshot date |
|---|---|
| `tenure_days` | Calendar days since signup. Signup day is day zero. |
| `last_completed_week_end` | End of the most recent completed membership week. Blank before the first such week. |
| `recent_2w_workouts` | Logged workouts in the last two completed membership weeks. |
| `previous_2w_workouts` | Logged workouts in the two completed weeks immediately before the recent pair. |
| `activity_change_2w` | Recent total minus previous total. A change of −2 means two fewer logged workouts. |
| `activity_status` | `comparable` when both pairs are available, `insufficient_history` before four weeks have closed, or `outside_workout_coverage` after the tenth completed week. |

Across the source, the latest logged week starts 63 days after signup (week ten). We use that as the coverage limit for this release. Within that range, a missing record contributes zero **logged** workouts. A two-week pair extending beyond the range, or before signup, is blank. This keeps established customers in the cohort without giving them an artificial decline.

### Hand check for subscriber 10024 on July 31

The member signed up June 15, giving 46 days of tenure. Here are the workout records surrounding the cutoff. [Original weekly records](data/raw/workouts.csv)

| Membership week | Workouts | July 31 calculation |
|---|---:|---|
| June 29–July 5 | 4 | Previous pair |
| July 6–12 | 3 | Previous pair |
| July 13–19 | 3 | Recent pair |
| July 20–26 | 2 | Recent pair |
| July 27–August 2 | 1 | Still open on July 31 |

The July 31 row gives a previous total of 7, a recent total of 5 and a change of −2. On August 7, the recent pair includes the week ending August 2, so its total becomes 2 + 1 = 3. The regression test changes that last week's count in a private copy and confirms that every feature through July 31 stays identical.

### Phase 4 baseline inputs

Group by `snapshot_date` to score each Friday separately. Sort comparable members by `activity_change_2w` ascending to find the largest declines. Keep track of the full eligible population and report how many can be ranked by this rule. On July 31, 50 of the 116 members have comparable activity. When a budget exceeds the number with a score, report the actual number ranked.

For retrospective performance, select `window_complete = 1`. This yields 2,140 customer-week rows over 26 Fridays through September 25. Of those, 873 have a comparable change. Some October members cancelled before observation ended, while other October outcomes are unresolved. Using complete dates keeps both groups on equal footing. Use `churn_next_30d` to evaluate the ranking after it has been produced. The window and outcome columns are evaluation metadata. Successive Fridays can include the same customer and the same eventual cancellation.

## Phase 4 | Weekly workout-decline baseline

[Weekly scorecard for all 31 Fridays](data/weekly_baseline_scorecard.csv) · [Ranked subscribers](data/weekly_workout_rankings.csv) · [SQLite benchmark for Phase 5](data/workout_baseline.sqlite)

Each Friday, sort members with comparable history by recent minus previous workouts, lowest first. A change of −5 ranks ahead of −2, followed by members with flat or increasing activity as the budget permits. Equal changes are ordered by ascending numeric subscriber ID. Rankings use the snapshot features only. Cancellations are joined afterward for evaluation.

The scorecard has three rows per Friday, one for each budget. Read `rankable` alongside `eligible` for coverage, `declined` for the number with a strictly negative change, and `selected` for the actual list size. Precision is churners found divided by the actual number selected. An empty list on a mature date finds zero churners and has blank precision. On the five October Fridays the rankings and coverage are available, and outcome metrics are blank because the 30-day windows are incomplete.

| Weekly budget | Selections over 26 mature Fridays | Churner selections | Distinct churners found | Pooled precision |
|---:|---:|---:|---:|---:|
| 25 | 490 | 59 | 31 | 12.0% |
| 50 | 826 | 126 | 41 | 15.3% |
| 100 | 873 | 139 | 41 | 15.9% |

A subscriber can appear on successive lists before the same cancellation. Pooled precision therefore describes weekly selections. The top-50 and top-100 lists identified the same 41 distinct cancelling subscribers across these dates. The larger budget found some of them on additional Fridays.

**July 31 hand check.** Of 116 eligible subscribers, 50 were rankable and 20 recorded a decline. Subscriber 10159 ranked 17th and cancelled August 11. The other four rankable churners placed 33rd, 37th, 42nd, and 43rd. That gives one churner among 25 selections and five among 50, including when the budget was 100. Thirteen subscribers in the full July 31 cohort churned.

### Rebuild and verify

```powershell
python build_baseline.py
python -m unittest discover -v
```

The baseline reads the Phase 3 CSV. After a source change, rebuild the clean database and weekly snapshots first. The independent baseline test reconstructs memberships, activity changes, ranks and 30-day outcomes directly from the two original CSV files. It checks every ranked ID and all three budgets for every date.

### Phase 5 comparison

Use `(snapshot_date, subscriber_id)` to align model scores and baseline ranks. For the direct comparison, score the same comparable subscribers on the same Fridays, use the same budgets and ID tie-break, and compute precision using actual selections. If the model can also score subscribers with unavailable activity, report that full-population result separately so its extra reach is visible.

Reserve the four September Fridays (September 4–25) for the final model comparison. The baseline finds 12 churner selections in 100 top-25 slots, 30 in 200 top-50 slots, and 39 in 234 available top-100 slots across those dates. Choose model settings on earlier Fridays. At each historical fit, include only training snapshots whose 30-day windows have already ended before the scoring date. Use tenure and past workout features as inputs, and reserve IDs for joins and tie-breaking. The label, outcome, window fields and scorecard counts are evaluation data.

## Phase 5 | September model comparison

[Weekly and pooled results](data/phase5/scorecard.csv) · [Subscriber scores and ranks](data/phase5/rankings.csv) · [July validation runs](data/phase5/validation.csv)

The same 58, 61, 58 and 57 members appear in each method's ranking on September 4, 11, 18 and 25 respectively. That gives 234 subscriber-week rows from 79 people. A hit means a selected member cancelled within the following 30 days. Each cell below shows hits divided by actual selections. Precision uses those actual list sizes.

| Weekly budget | Workout decline | Logistic regression | Gradient-boosted trees |
|---|---:|---:|---:|
| 25 | 12/100 (12%) | 20/100 (20%) | **25/100 (25%)** |
| 50 | 30/200 (15%) | **39/200 (19.5%)** | 36/200 (18%) |
| 100 | 39/234 (16.7%) | 39/234 (16.7%) | 39/234 (16.7%) |

At 25 contacts per week, the three methods found 7, 12 and 15 distinct churners respectively. At 50, both models found all 17 distinct churners in the comparable population. On September 25 the tree model found 7 churners in the top 50, behind the baseline's 9. All three methods exhaust the list before reaching 100. These four weeks have overlapping outcomes and come from a small simulated sample.

### Training and leakage checks

- The only predictors are tenure, previous and recent completed two-week workout totals, and their signed difference. Numeric subscriber ID breaks score ties in ascending order. Scores are used for ranking and have no separate calibration assessment.
- For each July Friday, train only on snapshots whose 30-day outcomes ended strictly before that Friday. Choose each model's setting by total hits across five top-25 lists. Logistic regression selected alpha 100 with 27 hits out of 125. Trees of depth one and two tied at 19, so the shallower setting won. The ensemble has 60 trees, learning rate 0.05, minimum leaf size 10 and seed 42.
- Freeze on September 1. Both final fits use 430 comparable rows from 90 people through July 31, including 69 positive rows. The latest training outcome ends August 30. The logistic scaler fits inside each training pipeline. Twelve subscribers recur in September, which reflects scoring returning members.
- Tests reverse the labels for all loaded August and September snapshots, retrain and check for identical settings, scores and ranks. They also replay the saved models, check the baseline subscriber list, and recompute the scorecard from raw cancellation dates. The baseline rejects false completion flags and premature negative labels.

### Run Phase 5 on Windows

The original data builders use the standard library. Phase 5 and the full test suite use the environment below, tested with Python 3.15. Run the setup block once on a fresh machine.

```powershell
python -m venv "$env:LOCALAPPDATA\venvs\pennant-churn"
& "$env:LOCALAPPDATA\venvs\pennant-churn\Scripts\python.exe" -m pip install -r requirements.txt
```

From the project directory, use the current Phase 3 and 4 exports to rerun the comparison.

```powershell
$pythonExe = "$env:LOCALAPPDATA\venvs\pennant-churn\Scripts\python.exe"
& $pythonExe train_models.py
& $pythonExe -m unittest discover -v
```

The saved [model bundle](data/phase5/models.joblib) contains both fitted estimators, the feature order, selected settings and training cutoff metadata. For a September replay, use the stored ranks and display the outcome only after the viewer requests it.

## Phase 6 | Historical replay dashboard

From the project folder, start the local Python server and open [Pennant](http://127.0.0.1:8501/). The replay uses the standard library and bundled assets. The ML operations service also needs the pinned Python packages. Restart the server after regenerating the Phase 3 and Phase 5 exports.

```powershell
python dashboard.py
```

1. Pick September 18, boosted trees and a contact budget of 25. The chart highlights the selected ranks. Search or filter the table to inspect individual scores and workout changes.
2. Open **Model comparison** to see how many subscribers each method shares with your selection. **Reveal next 30 days** loads cancellation outcomes for that Friday only. The replay marks actual cancellations with red dots. September 18 yields 8 hits for each trained model and 2 for workout drop.
3. Compare the additional hits from up to 25 extra contacts. At 50 contacts the boosted model identifies all 10 churners that week. Budgets above 58 select all 58 ranked subscribers. Precision uses the actual number selected. Recall uses all churners among ranked subscribers.
4. Download the filtered table with the export button. The export includes every matching page and adds actual outcomes only after reveal. Change weeks or choose **Reset replay** to hide outcomes again.

Run `python -m unittest -v test_dashboard` to check the dashboard data against all 36 weekly Phase 5 results. The dashboard reads saved model scores as ranking estimates. The baseline shows previous minus recent workouts, so a negative drop represents an increase.

## Phase 7 | Contact budget explorer

With `python dashboard.py` running, open the [Budget explorer](http://127.0.0.1:8501/#budget-explorer). Use the slider, click the chart, or choose a budget card. Changing tabs keeps the current date, model and budget. Switching Fridays hides outcomes again.

- **Before reveal**, each curve counts how many subscribers a method shares with the focus model at the same budget. The next group compares only the newly added ranks.
- **After reveal**, switch between churners found, precision and recall. The curve ends at the number of ranked subscribers. A larger budget selects everyone available. Precision divides by contacts selected and recall divides by all churners among ranked subscribers.
- **Next contacts** compares adding 5, 10 or 25 people. Each bar shows the extra churners as a share of the actual group added. Choose **View subscribers** to inspect the added ranks before increasing the budget. Filtered CSV downloads include the `next_group` flag, with `snapshot_date` and `subscriber_id` as the keys for customer history.
- **Minimum contacts for recall** finds the first rank that reaches the selected target. This uses observed outcomes and describes the chosen week retrospectively. Select a result to apply its model and budget.

For example, on September 18, 2026, ten ranked subscribers cancelled in the next 30 days. At 80% recall, boosted trees reached the eighth churner at rank 19, logistic regression at rank 21 and workout drop at rank 54. Expanding the boosted list from 25 to 50 added two churners. Their ranks were 34 and 41.

### Browser regression check

The dashboard itself runs with Python. The optional browser test uses Node.js, Microsoft Edge and Playwright Core. From the project folder with the dashboard running on port 8501, run the following in PowerShell.

```powershell
$qaDir = Join-Path $env:TEMP 'pennant-qa'
npm.cmd install --prefix $qaDir playwright-core@1.66.1 --no-audit --no-fund
$env:NODE_PATH = Join-Path $qaDir 'node_modules'
node --test test_budget.cjs
```

## Phase 8 | Customer intelligence

Open [subscriber 10033 on September 25](http://127.0.0.1:8501/#subscribers/2026-09-25/10033) with the dashboard running. Any subscriber ID in a ranking links to a dated profile. The arrows move through that model's ranking. The subscriber selector, date and ID in the link identify the profile. The model and budget follow the current dashboard settings.

- **Risk history** plots saved September scores through the selected Friday. Each point opens that snapshot and resets the outcome reveal. Some subscribers have a single score. When someone has no ranking that week, the profile offers a different subscriber or date.
- **Workout timeline** shows completed seven-day periods starting at signup. Select a bar to see its dates and logged workouts. The last four bars supply the two model totals. A zero means no workouts were logged for that completed week.
- **What shaped the score?** shows the average model score on the 430 earlier training rows and the subscriber's contributions in percentage points. The three contributions add to the difference before rounding. They describe model behavior. For the baseline, the panel shows the workout subtraction and tie-break rule.
- **Ranking by model** lets you switch methods while holding the subscriber and budget fixed. Reveal outcomes to compare the decisions. A false alarm is a selected member who stayed for 30 days. A missed churner is a member outside the list who cancelled in the same window. Changing the budget changes the contact decision, while the model score stays fixed.

At a budget of 25 on September 25, subscriber 10033 ranks 4th for boosted trees, 24th for logistic regression and 44th for workout drop. The subscriber cancelled within 30 days. Select the baseline and raise the budget to 44 to see the missed churner enter the list.

### Explanation method and checks

The training command generates [explanations.json](data/phase5/explanations.json) beside the fitted models. For each subscriber, the calculation averages model predictions over the training population with different subsets of observed inputs held fixed. It averages each input's incremental effect over all six orders of tenure, previous workouts and recent workouts. These are exact Shapley values for that reference population. The derived workout change is recalculated for each combination. The explanation uses only model inputs and the training background.

After changing source data or training, regenerate the pipeline outputs in phase order and restart the dashboard. The server verifies every displayed activity total and checks that the contributions reconstruct the saved scores. To run the full checks with the previously configured environment and the dashboard on port 8501, use

```powershell
& "$env:LOCALAPPDATA\venvs\pennant-churn\Scripts\python.exe" -B -m unittest discover -v
$env:NODE_PATH = Join-Path $env:TEMP 'pennant-qa\node_modules'
node --test test_budget.cjs test_profiles.cjs
```

## Phase 9 | Model reliability and error analysis

Run `python -B dashboard.py` and open [Reliability](http://127.0.0.1:8501/#reliability). Select a Friday, ranking method and contact budget. Check the cutoff and choose **Reveal next 30 days**. Reset or change Friday to hide outcomes. The dashboard evaluates the same frozen September rankings used in the replay, without retraining.

- **Contact decisions** treat everyone on the list as predicted to churn. Accuracy divides correct decisions by all ranked subscribers. Precision divides hits by selected contacts. Recall divides hits by ranked churners. F1 equals twice the hits divided by the sum of selected contacts and ranked churners. The matrix opens each group in the subscriber table.
- **Ranking quality** compares all three methods. Choose ROC for area under the curve or precision–recall for average precision. Hover for the nearest threshold of the highlighted model. Equal scores enter together. The fixed dot uses the actual contact list, where subscriber ID breaks ties. This can put the dot off the curve. The dashed reference is the diagonal on ROC and the week's churn rate on precision–recall.
- **Probability calibration** compares predictions with observed churn. The fixed bands start at 0%, 10%, 15%, 20% and 25%, including each lower bound. The last covers scores through 100%. Brier score averages squared probability errors. Expected calibration error (ECE) averages absolute band gaps, weighted by group size and shown in percentage points. Workout drop has no probability scale.
- **Segments** use the full weekly cutoff. The default tenure split at seven weeks (49 days) separates newer and more established subscribers within this short-history sample. Activity compares the two most recent completed weeks with the previous two. Plan, channel and region come from the subscriber file. Small groups are descriptive and a dash means an undefined rate.
- **Error analysis** opens the lowest-ranked missed churner and highest-ranked false alarm in their dated profiles. Choose **View all**, a matrix cell, a segment or a risk band to inspect the records. Filters and search narrow the CSV export. Revealed reliability exports include the requested budget and decision result. Use snapshot date and subscriber ID together when joining records.

### Phase 10 demo checkpoint

On September 18 with boosted trees and 25 contacts, 8 of 10 churners were found among 58 ranked subscribers. There were 17 false alarms, 2 misses and 31 correct stays. Open **Missed** to see ranks 34 and 41. Compare the 25%+ band with its actual outcomes. The 11 predictions averaged 27.3% risk and 6 people churned (54.5%). Switch to September 4 and reveal again to see how ranking quality varies. The four Fridays contain overlapping subscribers and outcome windows. These simulated weekly results cannot establish production performance or the effect of contacting someone.

With the browser test setup from Phase 7 and the server running, repeat the checks in PowerShell.

```powershell
& "$env:LOCALAPPDATA\venvs\pennant-churn\Scripts\python.exe" -B -W error -m unittest discover -v
$env:NODE_PATH = Join-Path $env:TEMP 'pennant-qa\node_modules'
node --test test_budget.cjs test_profiles.cjs test_reliability.cjs
```

The reliability checks independently compare positive and negative score pairs, recompute precision at each churner's score, and rebuild all 1,200 lists from scores and ID tie breaks. They also cover single-class inputs, band edges, profile links, filters, downloads and resets.

## Phase 10 | Executive overview and interview mode

The [overview](http://127.0.0.1:8501/#overview) opens with hidden outcomes. Use the ranking chart to choose the last contact. The curves compare the same rank in each method's own list. The subscribers at that rank can differ. Workout drop uses counts. After revealing, **Found** compares cumulative hits. The workout chart groups people by the direction of change in their two-week totals. Select a group to filter the table and export matching rows. **All** includes everyone ranked that Friday.

### Interview walkthrough

1. Start with the business decision. On September 18, only 58 active subscribers had comparable workout histories. We have room for 25 contacts.
2. Review the ranked list. Scores use completed workout periods available by the snapshot. Choose **Reveal & compare** to load the 30-day outcomes.
3. Compare the same 25-slot budget. Boosted trees and logistic regression each found eight of ten churners. Workout drop found two.
4. Inspect recall by budget. For boosted trees the extra 25 slots captured both remaining churners, at ranks 34 and 41.
5. Return to the original 25 contacts. Investigate 17 false alarms and two misses. Compare risk bands with actual rates and check their sample sizes.
6. Open the lowest-ranked miss, subscriber 10150. Workout drop put this person at rank 14. Explain which inputs affected the boosted score. These are model contributions, not reasons for cancelling.
7. Close with the limits of the evidence. The simulation covers four overlapping Fridays. Finding churners does not measure how many cancellations outreach could prevent.

Use **Resume** after exploring another setting. Resetting outcomes or changing dates requires another explicit reveal before results can return. Finish or exit to restore the original dashboard, date, ranking method, budget, outcome visibility and subscriber filters. Walkthrough progress lasts only in the current page.

### Keyboard and verification

Press **Ctrl K** or **Cmd K** to find a ranked subscriber on the current Friday. Arrow keys move through matches and Enter opens a profile. Escape closes a dialog or exits the walkthrough. Focus the overview chart to adjust the budget with arrow keys, Home or End. The dashboard respects reduced-motion preferences.

With the server running and the optional Phase 7 test dependencies installed, run the following in PowerShell.

```powershell
& "$env:LOCALAPPDATA\venvs\pennant-churn\Scripts\python.exe" -B -W error -m unittest discover
$env:NODE_PATH = Join-Path $env:TEMP 'pennant-qa\node_modules'
node --test test_budget.cjs test_profiles.cjs test_reliability.cjs test_workspace.cjs
```

The new tests check the overview before and after reveal for each week, model and four budgets, exercise the walkthrough and retries, and check keyboard and mobile interactions. Phase 11 can use these checks to catch changes to the demo. Keep September data separate from training and model selection. If the dataset changes, recheck the example date and walkthrough results.

## Phase 11 | Model optimization and monitoring

### Reproduce the experiment

Use the existing clean database, weekly snapshots and Phase 5 rankings. Rebuild those inputs first if source records changed. From the project folder, run the commands below with the previously configured Python environment. The browser tests use the optional Phase 7 setup and a running dashboard.

```powershell
$pythonExe = Join-Path $env:LOCALAPPDATA 'venvs\pennant-churn\Scripts\python.exe'
& $pythonExe -m pip install -r requirements.txt
& $pythonExe -B -W error optimize_models.py
& $pythonExe -B -W error -m unittest discover
$env:NODE_PATH = Join-Path $env:TEMP 'pennant-qa\node_modules'
node --test test_budget.cjs test_profiles.cjs test_reliability.cjs test_workspace.cjs test_lab.cjs
```

The optimizer writes a [run ID](data/phase11/latest.txt) and a [self-contained report](data/phase11/report.html). A run folder under `data/phase11` holds the following artifacts.

| File | What to inspect |
|---|---|
| `manifest.json` | Model and report versions, training and evaluation fingerprints, freeze, input columns, settings, seed, dependencies and artifact checksums |
| `search.csv`, `folds.csv` | All 24 configurations and their 120 dated evaluations |
| `out_of_time.csv` | Individual July predictions made from earlier, mature labels |
| `models.joblib` | Four fitted pipelines or estimators, input schemas and the separate sigmoid coefficients |
| `predictions.csv`, `scorecard.csv` | September scores, deterministic weekly ranks, decisions at 25, 50 and 100, and results for unseen subscribers |
| `calibration.csv`, `drift.csv` | Risk bands and weekly distribution checks |
| `summary.md`, `report.html` | Short results table and interactive report |

The model version depends on training history, code, settings and library versions. The run ID also includes evaluation data, output tables and report sources. Repeating the same run verifies existing files and compares regenerated CSVs. A different run gets its own directory. The model lab displays a static HTML report verified against the current release. The separate ML operations service loads the fitted estimators and prepares training rows on the local server.

### Feature and label boundaries

- The four core inputs are tenure, previous and recent two-week totals and their difference. Nine additional inputs summarize the last completed week, change since the preceding week, active-week share, consecutive idle weeks, peak activity, population standard deviation, linear trend, recent weekly average minus the earlier average, and four-week total.
- Membership weeks start at signup. A week contributes only when its final day is on or before the snapshot. As in Phase 3, missing logs inside the covered first ten weeks count as zero. The model receives no IDs, dates, cancellations or outcome fields. ID breaks ties only after scoring.
- The optimizer reconciles snapshots with the clean database before fitting. It trains on 430 subscriber-weeks from 90 people whose 30-day windows ended strictly before September 1. The last eligible label matured August 30. August snapshots are excluded even when an early cancellation was already known.
- Each July Friday uses an expanding history of fully matured training labels. The five training sizes are 67, 98, 130, 169 and 209. Earlier Fridays have no mature positive training examples. Scaling is fit within each logistic pipeline. The same person can return once an earlier window matures. Twelve training subscribers also appear in September. The unseen analysis keeps each original budget decision and filters out those returning people.

### Selection and calibration

Every family tests both input schemas. Logistic regression searches alpha 100, 10 and 1. Boosted trees search depths 1, 2 and 3. Random forests and extra trees each search minimum leaf sizes 12, 6 and 3. The objective is total hits at 25 per Friday across five July folds. Lower pooled Brier error breaks ties, followed by fixed grid order. The winner of each family is then refit on the eligible history.

The July choice was logistic regression with 13 inputs and alpha 10, finding 33 churn cases in 125 contacts. A separate sigmoid fits on its 221 forward July predictions. Positive slope preserves order. The penalty anchors the slope at one and intercept at zero. July is shared between tuning and calibration, so it cannot provide an independent estimate of the calibrated model's performance.

### September evidence and Phase 12 handoff

At 25 contacts per Friday, the July choice found 29 of 39 positive subscriber-weeks versus 25 for the prior boosted model. Both lists reached 15 of 17 distinct churners. The new boosted model found 30 but was evaluated after selection. The sigmoid raised the chosen model's September Brier error from 0.1254 to 0.1280. Neither the post-hoc leader nor the adjusted scores replace the existing replay. Monthly AUC and average precision pool scores across Fridays. Contact cutoffs always apply separately per Friday.

The drift monitor compares each weekly feature with the training distribution and raw scores with forward July predictions. A maximum empirical cumulative distribution gap of at least 0.20 flags review. Five of 56 checks triggered, including the September 25 raw score distribution. These descriptive flags can reflect small samples and differences in training size. They do not establish that model quality degraded.

For Phase 12, preserve this run and collect a new, fully observed period before promotion. September was already explored in previous phases. Compare the frozen models on both weekly hits and distinct people reached, and track calibration separately. A controlled intervention study would be needed to measure retention gains.

## Phase 12 | Explainable AI and retention planning

### Demonstration

1. Open [subscriber 10049 on September 4](http://127.0.0.1:8501/strategy?date=2026-09-04&id=10049&model=logistic&budget=25#explain). The optimized logistic model scored this subscriber at 42.4%. Toggle **Global** for importance across all 58 ranked subscribers that Friday. Select any feature for its definition or compare the four model scores.
2. Open **What-if lab**. The dot marks the recorded workout totals. Select a different square or use the two selectors to change the last two completed weeks. The simulator recalculates all dependent features, the score for each estimator and a hypothetical rank against the other unchanged subscribers. Reset restores the recorded history. Contact lists and exports always use the recorded history.
3. **Risk segments** groups the weekly cohort by score. Low is below 10%, medium is 10% to under 25%, and high starts at 25%. These illustrative thresholds have no effect on the contact cutoff. Select a group and open an ID to review a rule-based suggestion and draft message. The system sends nothing.
4. **Retention ROI** starts with illustrative assumptions of £3 per contact, £120 contribution per retained subscriber and a 15% save rate. On September 4 the optimized logistic model's first 25 scores sum to 5.38 expected cancellations. The assumed effect yields about 0.81 expected saves, £21.83 net value and 29.1% ROI. The middle 80% of refit net estimates spans a loss of £6.24 to a gain of £45.71. This is a scenario, not measured retention lift.
5. **Export contact plan** downloads the entire selected list, model version, budget, scores, refit intervals, selection stability, risk tiers, action suggestions and business assumptions. The URL preserves the active view, model, subscriber, date, budget and active scenario settings for a repeat demonstration.

### What the explanations measure

The Phase 12 builder checks the Phase 11 model release and verifies all 936 saved risk scores. The four models use the Phase 11 feature definitions before optional calibration. They are separate from the original replay models. The builder uses observed outcomes for release consistency checks and mature training rows for refits. September outcomes are excluded from explanation inputs and from the published strategy data.

Local permutation SHAP estimates each feature's average marginal contribution to the predicted churn probability. Each of the 430 training rows serves once as the background for a seeded permutation and its reverse. These 860 paths per prediction start at training predictions and end at the subscriber prediction. The mean background plus all local contributions reconstructs that prediction. Individual contributions are estimates. Correlated and derived workout inputs can form implausible combinations during attribution. Global bars average absolute local values across the selected Friday. Neither view identifies causes.

The scenario grid instead rebuilds consistent features from completed workout histories. The two editable counts range from zero to five, the observed training maximum. All 36 combinations are scored for all four estimators and 234 subscriber-weeks. Scenario changes describe model responses and cannot predict the effect of contacting someone.

Each model has 80 bootstrap refits. The builder samples whole training subscribers with replacement, preserving their histories and holding hyperparameters fixed. The displayed range is the 10th through 90th percentile of refit predictions. Selection stability is the share of refits ranking the person within the budget. The economics range uses the same fixed contact list for every refit and keeps each refit's predictions together. This captures training-sample sensitivity only. Future outcomes, model misspecification, selection uncertainty and unknown outreach effectiveness are separate risks.

### Calculations and Phase 13 handoff

Expected saves equal summed selected risk times the assumed share of cancellations prevented. Net value subtracts total outreach cost from saves times contribution per save. ROI divides net value by cost and is undefined at zero cost. Break-even divides cost by summed risk times contribution. No positive return is possible with zero contribution and positive costs.

To regenerate after Phase 11, use the configured environment. Run the browser checks with the dashboard running on port 8501 and the Phase 7 browser dependencies installed.

```powershell
$pythonExe = Join-Path $env:LOCALAPPDATA 'venvs\pennant-churn\Scripts\python.exe'
& $pythonExe -B -W error build_strategy.py
& $pythonExe -B -W error -m unittest discover
$env:NODE_PATH = Join-Path $env:TEMP 'pennant-qa\node_modules'
node --test test_budget.cjs test_profiles.cjs test_reliability.cjs test_workspace.cjs test_lab.cjs test_strategy.cjs
```

The local server reads `data/phase12/strategy.json` without loading an estimator. It verifies the paired `strategy.sha256` checksum and rejects a mismatched Phase 11 run ID. Regenerate the pair together with `python build_strategy.py`. For Phase 13, preserve the frozen models and test proposed outreach in a separate controlled experiment. Keep assignment, intervention, cost and observed retention distinct from simulated fields. The source data has no treatment assignments or experimentally measured effects.

## Phase 13 · Retention experiments and decision intelligence

The historical Pennant files contain no randomized outreach. **All campaign effects below come from a synthetic trial.** The simulator draws new histories, scores pre-contact risk with the frozen Phase 11 champion and randomly allocates equal numbers to three groups. It assumes guided restarts help inactive or declining members and progress check-ins tend to help newer members. The assumptions and cancellation process are explicit in `build_experiments.py`. Only the assigned outcome is recorded for each person.

### Interview walkthrough

1. In [Campaign performance](http://127.0.0.1:8501/experiments), scrub the chart back to day 14, then finish follow-up. The two-sided tests only appear at the day-30 endpoint. Switch campaigns and edit the unit costs. The default assumptions are £120 per extra retained subscriber, £3 per restart and £1.50 per check-in.
2. In [Uplift analysis](http://127.0.0.1:8501/experiments#uplift), compare predicted and observed retention differences by fifths or tenths. Three separate logistic models use a 12,000-person randomized training cohort. Each predicted lift subtracts control retention probability from campaign retention probability. The evaluation cohort has 6,000 different participants. The subgroup estimates are exploratory.
3. In [Strategy optimizer](http://127.0.0.1:8501/experiments#optimize), compare no contact, random selection, churn risk, predicted uplift and the best positive predicted net value. The final rule picks at most one campaign per person and can leave slots unused. Change revenue to zero to see it stop recommending contact. Export the proposed allocation for all 6,000 participants.
4. In [Design a test](http://127.0.0.1:8501/experiments#design), pick a replay date, campaign, control share and seed. Check the sample size calculator before locking. Going from 80% to 85% retention at 80% power with a two-sided 5% test and equal allocation requires about 906 participants per group by normal approximation. The replay groups are small enough to demonstrate the workflow but underpowered for this example.

### Day 30 in the simulated evaluation cohort

| Assignment | Retained | Lift vs control | Adjusted interval | Estimated extra retained | Net value |
|---|---:|---:|---:|---:|---:|
| Control | 1,602 / 2,000 | — | — | — | — |
| Guided restart | 1,695 / 2,000 | +4.65 pp | +1.95 to +7.34 pp | 93 | £5,160 |
| Progress check-in | 1,672 / 2,000 | +3.50 pp | +0.77 to +6.23 pp | 70 | £5,400 |

The higher lift and higher net value belong to different campaigns at these illustrative costs. Each comparison uses the original assigned groups, a pooled two-proportion z-test and a Newcombe interval constructed from Wilson bounds. Bonferroni adjustment doubles each p-value (capped at one) and uses 97.5% intervals for approximately 95% family coverage. Neither test directly compares the two treatments. Net value deducts outreach spend from estimated additional retained subscribers times revenue per save.

The optimizer ranks on pre-contact predictions and costs only. Its separate doubly robust evaluation starts with each chosen campaign's predicted lift and adds the observed retention residual for matching assignments divided by their probability (one third), subtracting the corresponding control correction. People assigned a different treatment contribute only their predicted lift. Estimates can be noisy, especially at low contact limits. Exploring the same evaluation outcomes to select a policy requires fresh validation.

### Planner and Phase 14 handoff

The planner sends no messages and keeps one active test in browser local storage. Export the CSV before clearing it. Keep the original header, plan ID, date, subscriber IDs and assignments. Enter `1` for retained at day 30, `0` for cancelled or leave blank for pending. Import complete or partial rows. Duplicate IDs, conflicting outcomes or changed assignments reject the whole import. After every assignment has an outcome, the single comparison shows an unadjusted 95% interval. Small expected cell counts suppress the p-value. Never reuse the historical churn labels as experimental outcomes.

For Phase 14, freeze the proposed policy and endpoint before evaluation. A prospective pilot needs a sufficiently large independent cohort, recorded delivery and actual costs linked to the original assignments, and completed 30-day outcomes. The local lock is a planning aid. It does not provide a shared audit log or verify how uploaded outcomes were collected.

### Rebuild and verify

Use the pinned Python environment and the existing local Edge and Playwright test setup. Keep `python -B dashboard.py` running for the browser tests.

```powershell
$pythonExe = Join-Path $env:LOCALAPPDATA 'venvs\pennant-churn\Scripts\python.exe'
& $pythonExe -B -W error build_experiments.py
& $pythonExe -B -W error -m unittest discover
$env:NODE_PATH = Join-Path $env:TEMP 'pennant-qa\node_modules'
node --test test_budget.cjs test_profiles.cjs test_reliability.cjs test_workspace.cjs test_lab.cjs test_strategy.cjs test_experiments.cjs
```

The builder writes both cohorts to `data/phase13/trial.csv`, fitted pipelines to `uplift.joblib`, evaluation rows to `experiment.json`, and seeds, features, dependency versions and checksums to `manifest.json` in the same folder. The server only serves the evaluation JSON for the current Phase 11 run. Tests refit from the training CSV, reproduce the evaluation cohort, verify estimates and randomization, and change every evaluation assignment and outcome to check that targeting is unchanged.

## Phase 14 · ML operations

Run `python -B dashboard.py` and open [ML operations](http://127.0.0.1:8501/ops). The launcher uses the installed Pennant environment on this Windows machine when invoked from the base interpreter. Elsewhere, run from a compatible environment with the pinned packages in `requirements.txt`. Startup requires the clean data and matching Phase 11 and 13 artifacts for ML operations. If those checks fail, the replay remains available. Only load locally trusted model artifacts.

### Interview walkthrough

1. In [Overview](http://127.0.0.1:8501/ops#monitor), select September 4 on the chart. Recall at 25 was 7 of 10 against the July time-forward reference of 33 of 36. Filter to **High**. Reviewing an alert writes an event and preserves the measured value. Switch the graph to Brier loss, ROC AUC or mean risk.
2. Open [Drift analysis](http://127.0.0.1:8501/ops#drift) and select **Latest workouts** on September 4. Inspect the replay counts against 430 training snapshots. The matrix covers 13 features and the frozen model score. The population stability index sums the difference in bin shares times their log ratio. Bins use training quintiles with repeated cuts merged and half a count of smoothing per bin. PSI of 0.10 triggers watch and 0.25 triggers high priority. The operational alerts also flag a Brier increase of 0.02 or a recall decrease of 15 percentage points. These thresholds are illustrative. The July selection results can be optimistic and September cohorts overlap.
3. In [Model registry](http://127.0.0.1:8501/ops#registry), inspect all 24 July configurations, compare the four frozen family winners and refit the weekly shadow model. Each refit uses the same winning configuration and only rows with outcome windows ending strictly before its snapshot. The September 4, 11, 18 and 25 runs use 430, 476, 530 and 582 training snapshots. Each saved artifact must reproduce its scores after reloading. The shadow fits found 26 of 39 churn-positive snapshots at 25 contacts per week. The serving model found 29. These counts include repeat subscribers. Promotion remains a separate decision.
4. In [Prediction API](http://127.0.0.1:8501/ops#service), score the example and change the weekly counts. Inspect the response and open [Audit log](http://127.0.0.1:8501/ops#audit) to find the event. The dashboard checks service health every 30 seconds while visible. P95 timing includes release and input checks for the latest 100 successful calls. Rejected inputs count requests that reached model schema validation. Transport errors such as malformed JSON are rejected earlier.
5. Open [Policy validation](http://127.0.0.1:8501/ops#policy) for a new simulated randomized cohort of 6,000 with seed 14001. The fixed Phase 13 rule allocates 1,500 contacts with £120 per save and costs of £3 and £1.50. The estimated net gain over no contact was £21,720 with an approximate 95% interval of £12,739 to £30,701. The paired estimates use differences of doubly robust contributions and sum within-arm sample variances weighted by arm size for the variance of the total. Intervals are unadjusted and conditional on the fitted models and simulator assumptions. Real retention impact remains unknown.

### Service contract and persistence

| Endpoint | Behavior |
|---|---|
| `GET /api/v1/health` | Release, artifact, audit and probe checks plus aggregate request metrics. Returns 503 when unhealthy. |
| `POST /api/v1/predict` | One JSON object with integer `tenure_days` from 27 to 75 and chronological `workouts` from 0 to 5 per complete membership week. Exactly `floor((tenure_days + 1) / 7)` counts are required. Returns the raw 30-day score, version, model, computed inputs and latency. |
| `GET /api/ops` | Historical monitoring, registry, current health, validation estimates and up to 200 recent audit events. |
| `POST /api/ops/retrain` | A JSON object containing a replay `day` refits only that shadow version. |
| `POST /api/ops/review` | A JSON object containing an `alert` ID from the weekly report records one review per release. |

```powershell
$request = @{ tenure_days = 41; workouts = @(3,4,3,2,1,0) } | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8501/api/v1/predict -Method Post -ContentType application/json -Body $request
```

The service binds to loopback. It accepts local JSON requests up to 4 KiB. The serving release stays frozen. On startup, missing or damaged weekly shadow artifacts are automatically refitted and written transactionally to `data/phase14/operations.sqlite`. This local database also stores reviews and event history. The request monitor retains only bin indices for the latest 100 successful calls in process memory. It starts reporting PSI after 30 calls, logs drift level changes and resets on restart. Health probes are excluded. Test traffic can move these metrics. There is no incoming outcome feed for scoring live accuracy.

### Verification and Phase 15 handoff

For the direct commands below, keep the local dashboard running and use the browser dependencies listed in [Verify Phases 1–20](#verification-workflow). The Phase 14 browser tests launch a separate temporary database. On other installations set `PENNANT_PYTHON` to the pinned Python executable.

```powershell
$pythonExe = Join-Path $env:LOCALAPPDATA 'venvs\pennant-churn\Scripts\python.exe'
& $pythonExe -B -W error -m unittest discover
$env:NODE_PATH = Join-Path $env:TEMP 'pennant-qa\node_modules'
node --test --test-concurrency=4 test_budget.cjs test_profiles.cjs test_reliability.cjs test_workspace.cjs test_lab.cjs test_strategy.cjs test_experiments.cjs test_mlops.cjs test_navigation.cjs
```

## Phase 15 | Production engineering

The [production gateway](production.py) serves the existing dashboards and verifies the same model release while protecting private data and writes. The [deployment guide](DEPLOYMENT.md) includes the release checklist and recovery drills. The outcome endpoint accepts a verified observation after 30 days. Connecting an independent source of completed outcomes and evaluating a fresh chronological cohort remain Phase 16 priorities. Use an authorized prospective randomized pilot to measure outreach effects.
