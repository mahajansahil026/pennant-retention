# Pennant · Decision studio

[Open Decisions](http://127.0.0.1:8515/automation) in the authenticated preview. Follow the [deployment guide](DEPLOYMENT.md) for startup and account setup. This module uses the synthetic randomized trial published in Phase 13. Approval prepares a simulation CSV. It never sends messages, updates subscriber profiles or promotes a model.

## Interview walkthrough

1. Start in **Overview**. The default limit is 1,500 contacts with £80 contribution per incremental retention, £3 per guided restart and £2 per progress check-in. All monetary assumptions are illustrative.
2. Compare the forecast with the holdout estimate. Select a point on the capacity chart or use the slider and **Apply limit**. Set the limit to zero to see the no-contact reference. Use **Adjust policy** to restrict available actions, change costs or increase the uncertainty penalty. **Save summary** downloads a plain-text executive brief generated locally from the displayed model results.
3. Reset and open **Next best action**. Search for E00825. Inspect the control probability, predicted gain, uncertainty penalty and adjusted net value. Compare the action assigned at each training size. The member is fictional. The log-odds explanation describes the largest absolute contribution to the difference between two linear predictors, centered on mean training features. It does not establish a customer's individual causal response.
4. Open **Trial evidence**. Compare personalized targeting with risk-first selection. Check evidence for each proposed action and compare policy estimates with the observed randomized arm averages. Members chosen by the policy can differ from the trial population.
5. In **Approvals**, choose **Run rehearsal** as an operator. Two simulated accounts run through submit, approve, pause, resume and retire in a private temporary database. The test verifies whether the CSV is available at each step. Closing the rehearsal discards its records automatically. No additional account is needed.
6. **Monitoring** reads the live subscription model separately. It displays training gates, heartbeat, incidents, shadow performance and eligibility. Follow the live model link to review a challenger.

## Default simulation

| Measure | Evaluation result |
| --- | ---: |
| Evaluation members | 6,000 |
| Guided restart | 1,049 |
| Progress check-in | 451 |
| No contact | 4,500 |
| Simulated spend | £4,049 |
| Forecast incremental net | £14,228 |
| Estimated incremental net versus no contact | £9,870 |
| Approximate fixed-policy 95% interval | £4,251 to £15,489 |
| Estimated extra 30-day retentions | 174.0 |
| Assignments changed by the last training batch | 176 |

The progress check-in component has an estimated net of −£1,014 with an interval from −£4,101 to £2,073. Test this action separately. The paired net interval against risk-first includes zero. There is no clear winner in this comparison. No measured business return can be inferred for real subscribers. These synthetic holdout results were previously available for exploration, so a new independent randomized test is needed to validate any selected policy.

## Training and policy evaluation

The service checks the trial CSV against the release manifest, validates arm balance and cohort separation, and rebuilds standardized logistic regression models for each arm at startup. It requires all final arm probabilities to agree with the published predictions within 0.0000001. The successive batches take the first 2,000, 3,000 and 4,000 training rows per arm in stored order. They simulate accumulating randomized evidence. No calendar order is implied. The same independent 6,000-member cohort is used throughout. Evaluation assignments and outcomes are excluded from fitting and ranking.

For action a, define uplift as predicted retention under a minus predicted retention under control. Its approximate standard error uses the delta method with the inverse logistic information at the fitted arm coefficients, treating the disjoint arms as independent. The uncertainty penalty is a sensitivity setting. It is not a calibrated bound for individual effects.

Adjusted value equals retained contribution multiplied by uplift after the uncertainty penalty, less action cost. Retain the highest-value permitted action for each member. Break action ties in favor of the first available action. Sort by descending adjusted value, descending risk and ascending synthetic ID. Stop at capacity or when adjusted value no longer exceeds zero. There is no shared monetary constraint. With one action per person and a count limit this ordering maximizes the stated additive objective.

Forecast net uses unpenalized predicted uplift on the selected list, less costs. The evaluation estimates incremental net against no contact using the known one-third probability for each randomized assignment. For each selected member, start with predicted uplift. Add three times the retention residual when assigned the recommended action. Subtract three times the control residual when assigned control. Unselected members contribute zero. Multiply by retained contribution and subtract cost. Arm-level evidence shows each action's contribution to the total. The risk-first reference takes the same number of highest-risk members and uses each one's highest-scoring permitted action, even for a negative score.

The reported policy interval uses the sum of member-level estimates plus or minus 1.96 times their sample standard deviation times the square root of the cohort size. The comparison uses paired contributions from the same members. These are approximate intervals for a fixed policy. They do not correct for repeated scenario exploration, training variability, model misspecification or differences between simulated and deployed populations. The separate randomized arm comparisons use Bonferroni-adjusted normal intervals for the two comparisons with control.

## Approval and persistence

All signed-in roles can inspect simulations and save the aggregate summary. Analysts and operators can submit. One pending or active policy is allowed per release. Only the submitter can withdraw. A different operator may reject or approve. The local preview has one account. Use the isolated rehearsal there, or configure separate authenticated accounts via the [deployment guide](DEPLOYMENT.md) for persistent dual approval.

Simulation eligibility requires a positive lower net estimate versus no contact, 50 or more matched assignments and controls in aggregate, and at least 30 of each for every proposed action. These are demonstration thresholds chosen for this project. They do not authorize a real campaign.

An approved simulation stores a ranked queue in the delivery database. Only operators may download the active CSV or pause, resume and retire the queue. Pausing blocks new downloads and assignments while preserving access to outstanding feedback. Retirement removes the queue and requires all assigned outcomes and campaign investigations to be complete. Previously downloaded files remain outside application control. Each transition checks the release, policy, ranked queue identity and the latest revision under a transaction lock. Notes are visible to other signed-in users. Keep personal information out of notes. The app retains the event history and displays the most recent 30 entries.

The protected API under `/api/automation` supports GET for configuration, history and monitoring, POST to `/report` for settings, `/choices` for paginated recommendations, `/transition` for decisions, `/rehearsal` for an isolated simulation and GET `/queue/<policy>` for the active CSV. Use the authenticated same-origin session. The existing SQLite backup and PostgreSQL migration include policy_log and policy_queue. Back up before upgrading.

## Automated model monitoring

The [live service](LIVE_AI.md) checks every 15 seconds for mature verified outcomes and drift. A shadow fit needs 80 distinct mature subscribers, 40 fresh labels, at least ten retained and ten churned, and no outstanding candidate. Review uses 40 independent prospective outcomes. Promotion remains an explicit operator action. Synthetic trial records never enter this training stream. Uplift models are refitted on the published training batches when the service starts. A new real treatment learner requires an independent assignment and outcome feed.

## Verification and Phase 19 handoff

Run the following commands in the configured Windows development environment.

```powershell
python -B -W error -m unittest test_automation
node --test --test-name-pattern=Decision test_delivery.cjs
python -B -W error verify_project.py --repeat 2
```

On a Linux Docker host run `python3 -B container_checks.py` and `python3 -B scale_checks.py`. The scaled test migrates an approved queue, exercises both replicas and verifies queue availability across restarts.

The next phase should establish a consent-aware campaign event contract with stable assignment IDs, randomization probabilities, eligibility exclusions, observed costs, response deadlines and measured renewal contribution. Preserve a fresh randomized control before assessing deployment. The current synthetic queue cannot address real customers.
