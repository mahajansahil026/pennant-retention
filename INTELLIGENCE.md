# Pennant · Enterprise intelligence

Open [Retention outlook](http://127.0.0.1:8515/intelligence) in the authenticated app. Use [the deployment guide](DEPLOYMENT.md) to start the production preview. After sign-in choose **Intelligence**. On a fresh preview create the first operator account first. No third-party AI key is needed.

## Five-minute interview walkthrough

1. Start on 25 September 2026 with the default assumptions. Of 57 eligible subscribers, the model expects 10.90 cancellations in the next 30 days. Nine were later observed. Never add these counts across dates because subscribers can recur.
2. Switch the forecast to **Revenue gain** and move the slider. The modeled gain declines over time as the cohort shrinks. Click a region to narrow the analysis. Reset to clear the filter.
3. Ask **Compare CLV by plan** and **What if we contact 10?**. Check the date, filters and limit on the answer. Apply the second answer and compare against the pinned 25-contact case. Try zero effect. The optimizer proposes no contacts. Restore the pinned case or pin a new one. Changing the cohort resets the comparison.
4. Open **Customer value**, select **Selected**, and inspect a subscriber. The explanation link opens that person's original frozen model prediction, independent of any scenario adjustment. CSV export covers the entire filtered cohort. Filter on the selected column for proposed contacts. No outreach is sent.
5. Open **Governance**. Review the different selection rates and sample sizes before deciding what to test. Only an operator can add a permanent note. Use **Download brief** for the current scenario or open an archived weekly report. Print the HTML to PDF if needed.

## What the numbers mean

The only prediction used is the verified Phase 11 champion for the selected September snapshot. Scores, subscriber IDs, labels and 80 aligned Phase 12 refits must agree at startup. The service keeps outcomes out of candidate features, economic ranking and forecasting. Observed results are used to evaluate the already chosen list. The live serving version can change independently.

There are no invoices or measured individual treatment effects in this fictional dataset. Revenue and CLV are scenario estimates. Annual members have a normalized 30-day price. The replay assumes identical renewal opportunities for both plans, a closed cohort, constant risk, no new arrivals and no later reactivation. The CLV calculation is a finite discounted projection, with no terminal value or current payment.

| Assumption | Default |
| --- | --- |
| Monthly and annual plan prices per 30 days | £30 and £24 |
| Contribution margin | 70% |
| Annual discount | 8% |
| Renewal periods | 12 |
| Maximum contacts | 25 |
| Cost per contact | £2 |
| Relative risk reduction on the first renewal | 15% |
| Relative risk adjustment before outreach | 0% |

For price F, margin fraction m, adjusted churn risk p, renewal horizon H, annual discount d, effect e and cost C, use these formulas. Percentages enter as fractions. The monthly discount factor is D = (1 + d)^(1/12). Adjusted risk is the original 30-day probability multiplied by 1 plus the relative adjustment and capped at 1.

- First renewal revenue at risk is the sum of F × p. The range uses the 5th and 95th percentiles of cohort totals across aligned subscriber refits. It describes model variation only.
- Baseline gross revenue at renewal t is the sum of F × (1 − p)^t. Outreach adds F × e × p × (1 − p)^(t−1) for each selected subscriber.
- Define G as the sum of F × m × (1 − p)^(t−1) / D^t from t = 1 through H. CLV equals (1 − p) × G.
- Expected net value per contact is e × p × G − C. The break-even reduction is C / (p × G) when recoverable value is positive. The optimizer takes positive values in descending order until capacity is reached. Ties use higher risk and then smaller subscriber ID. ROI is projected net value divided by spend and is undefined at zero spend.
- Proposed actions use recent inactivity, activity decline and tenure. They are hypotheses for a controlled experiment. Hitting a historical churner does not prove a contact would have saved them.

At the defaults the last snapshot has £312.88 modeled exposure and £97.93 average projected CLV. The 25 selected subscribers include seven of the nine historical churners. Modeled net value is £21.85 after £50 spend. The annual group has only 13 members. Investigate selection differences before testing a policy.

## Assistant and governance

Ask Pennant uses local TF–IDF retrieval, explicit intent rules and validated parameters. It calculates answers against a single replay snapshot. Supported questions cover exposure, customer value, churn, contacts, projected return, selection gaps, model performance and summaries. Try **How many churned in London on September 18?** or **What if we contact 10 for a 20% reduction?**. For complex edits use **Edit assumptions**. Check the interpreted scope. Unrecognized wording may be declined or misunderstood. Questions are never executed as SQL or sent to an external provider.

Selection rate is selected count divided by group size. The dashboard shows Wilson 95% reference intervals and the largest absolute difference between group selection rates. Recall and false-positive rates measure the actual contact list. Brier scores use original probabilities. A dash indicates an undefined metric. Groups with fewer than 20 members, five churners or five non-churners receive a limited evidence flag. These comparisons describe plan, channel and region. They cannot establish demographic fairness or certify compliance.

All signed-in roles can run analyses and export reports. Handle the subscriber CSV as individual-level data. Operator reviews are visible to all signed-in users. Keep private information out of notes. A scenario ID binds the release, policy, filters and inputs. The server recomputes it before accepting one review and rejects stale or duplicate submissions. Reviews do not trigger campaigns or model promotion.

## Operations and handoff

The service generates one aggregate brief per release per ISO week in UTC on startup and checks every five minutes while running. It records the default replay and a separate snapshot of live service counters. It skips weeks spent offline. The dashboard links the latest 12 for the current release. A checksum is checked before reading each stored payload. Storage is append-only through the app. Database administrators retain direct access.

The authenticated API starts at `/api/intelligence`. GET returns filter choices, defaults, bounds and report periods. POST to `/analysis` with a scenario object, `/ask` with question and scenario, `/export` with format and scenario, or `/review` with scenario, id, disposition and rationale. GET `/weekly/<period>` returns printable HTML. Use the same-origin session. Event and prediction tokens are restricted to their original endpoints.

The existing backup and migration workflows include the two business tables in the delivery database. Previously deployed SQLite files gain the tables on startup. Back up before upgrading. The scaled check verifies report migration and review visibility on PostgreSQL across replicas and restarts.

Run these checks in the configured development environment.

```powershell
python -B -W error -m unittest test_intelligence
node --test --test-name-pattern=Intelligence test_delivery.cjs
python -B -W error verify_project.py --repeat 2
```

On a Docker host run `python3 -B container_checks.py` and `python3 -B scale_checks.py`. Before using real monetary outcomes in Phase 18, acquire verified billing events, renewal terms and randomized treatment assignments, define consent and exclusion rules, and evaluate incremental margin on a later holdout.
