# Pennant · Campaign command

[Open the command center](http://127.0.0.1:8515/command) in the authenticated preview. On your first visit, create the operator account and select **Command**. See the [deployment guide](DEPLOYMENT.md) for startup and [Decision studio](DECISIONS.md) for the policy that supplies recommendations.

## Interview walkthrough

1. Start in **Rehearsal**. Use the numbered buttons to inspect forecast and observed retention by wave. Change the metric to spend or estimated incremental net. Save the brief for the current run.
2. Open **Experiment** to compare contact probabilities and observed outcomes across contexts. Choose **Configure run** to change the wave size, exploration rate or spending limit. Identical inputs reproduce the same rehearsal.
3. In **Consent & feedback**, filter the ranked ledger or search for a synthetic ID. Inspect permission, assignment, probability and maturity. Permissions can expire after assignment.
4. Return to 150 members, 20% exploration and £3,500. Choose **Simulate disruption**. This reduces synthetic retention probability by 55 percentage points for inactive members in wave three, floored at zero. Open **Investigations** to see the shortfall and its largest contributors. The detector receives no flag telling it where the disruption occurs. Restore the normal response to rerun. Live model signals come from the separate subscription service.
5. Choose **Approved campaign** to see saved work. A single preview account can demonstrate the rehearsal. Saved campaigns use the existing dual approval process.

## Interpretation

Rehearsal uses the default synthetic Phase 18 policy, generated permissions, a virtual clock and reproducible random draws for allocation and response. It samples from the fitted model and never uses historical trial outcomes as new feedback. This illustrates software behavior and cannot validate the model that generated the responses. No external messages are sent. These controls do not certify legal compliance.

| Default run | Result |
| --- | ---: |
| Proposed members | 1,500 |
| Assigned across eight waves | 1,089 |
| Simulated contacts | 985 |
| No-contact controls | 104 |
| Retained at 30 days | 930 |
| Simulated spend | £2,673 |
| Estimated incremental net | £10,576 |
| Permissions expiring after assignment | 25 |

## Saved workflow

- An analyst or operator submits a proposal in Decision studio. A different operator approves it. A campaign belongs to one release, policy and approval number. Reapproving identical settings generates a separate approval.
- An operator creates one campaign per approval with fixed wave size, exploration rate and budget. Permissions start unknown. Record a grant, validity in days and an opaque evidence reference in **Consent & feedback**. Grants cover this approval and the retention study only. They are operator attestations. Verify source evidence independently. Never enter real identifiers.
- Choose **Assign next wave**. Only members with a current grant can be randomized. Each proposed action must fit the available budget. Only simulated contacts consume spend. Each member can be assigned once per approval. Withdrawal preserves past evidence.
- At 30 days on the service clock, record retention or churn for each assignment including controls. Partial results remain pending until the whole wave has outcomes. Missing feedback never implies retention.
- In **Governance** you can enable automatic progression. The command completing the last outcome checks approval, pause state, incidents, permission and budget. It assigns the next eligible wave within the same transaction. Manual advance is the default. After resolving a block, use manual advance to restart progression.
- Pause or close the campaign to stop new assignments. A closed campaign can still receive mature feedback and withdrawals while its approval exists. Decision studio blocks retirement until you finish outstanding feedback and review any open investigation. Pause the policy while you wait. If feedback is unavailable, leave it pending. Retirement ends access to its active queue. Past approvals remain auditable.
- Governance shows the latest 30 changes. Operators can download JSON with complete event history, economics, permissions, assignments, probabilities, reviews and outcomes by approval number. Keep these files private. Automatic retention and deletion policies are outside this simulation.

## Adaptive policy and investigation

Each member can receive their approved action or no contact. Zero recent workouts defines inactivity. Other members with tenure under 49 days belong to early tenure. The remainder are established. Outcomes are pooled separately by context and proposed action.

For contact and control separately, combine each member's forecast with completed outcomes using (12 × forecast + retained) / (12 + observations). Favor contact when the difference in posterior means times assumed contribution exceeds cost. With exploration fraction e, contact probability is 1 − e/2 for a favored action and e/2 otherwise. Exploration ranges from 10% to 80%. Store probabilities before receiving outcomes.

For retention Y, control forecast q and contact probability p, estimate no-contact retention using q for contacts and q + (Y − q)/(1 − p) for controls. Subtract this estimate from Y, multiply by assumed value and subtract spend. Sum only completed waves. This augmented inverse-probability estimate can be noisy with small control groups. Unadjusted group rates are descriptive. All money figures are illustrative.

The detector divides the total forecast shortfall by the square root of the sum of q × (1 − q) using each assigned-arm forecast. Three modeled standard deviations with at least 30 observations triggers review and blocks progression. Context contributions rank possible explanations. Check data completeness, control behavior and source changes before recording a review. This heuristic cannot establish causal attribution.

## Operations and Phase 20

Use authenticated GET /api/command, POST /api/command/rehearsal, operator POST /api/command/change and operator GET /api/command/audit/{approval}. Member filters support ID substrings, offsets in multiples of 15 and all, assigned, pending, ready or unknown groups. Ready means granted and unassigned. The budget is checked before assignment.

Changes carry token, approval, policy, revision, operation and data. Operations are create, consent, advance, feedback, schedule, pause, resume, review and close. Feedback data contains a results object mapping IDs to 0 for churn or 1 for retention. Split large batches to respect the gateway's 4 KiB limit. After a lost response, retry the identical command with the same token. Refresh after conflicts. Writes share the policy lock across replicas. State, command receipt and audit event commit together. Existing backups and PostgreSQL migration include campaigns and campaign_events.

Run the project verifier twice and the Linux container and scale checks in the configured environments. Focused tests are in test_orchestration.py and test_delivery.cjs.

Phase 20 should connect a verified permission registry and a sandbox provider, check eligibility at delivery, define a process for permanently missing feedback and late corrections and establish retention and deletion rules. Validate incremental value on an independent randomized cohort before operational use.
