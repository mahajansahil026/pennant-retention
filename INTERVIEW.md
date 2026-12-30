# Pennant · Interview preparation

[Open the offline case study](portfolio/index.html) · [Watch the demo](portfolio/demo.mp4) · [Check the evidence](VERIFICATION.md)

## A 30-second introduction

“I built a churn-ranking project for a fictional fitness app. The team can contact 25 subscribers each Friday, so I measured how many upcoming cancellations fit into those slots. I rebuilt each week from completed workouts, selected a model using July data and replayed September. Logistic regression found 29 of 39 positive subscriber-weeks versus 12 for a simple workout rule. People can appear more than once. That translates to 15 of 17 distinct churners. The next question is whether outreach actually helps.”

## Resume entry

**Pennant | Churn prediction and retention analytics**
Python, scikit-learn, SQL, Flask, JavaScript, Docker, PostgreSQL

- Built a time-aware churn pipeline from 260 fictional subscribers and 1,416 workout records, generating 3,058 weekly snapshots with 30-day cancellation labels.
- Evaluated 24 model configurations over five forward validation folds. At 25 contacts per Friday, the selected logistic model achieved 74.4% recall versus 30.8% for a workout-decline baseline across four September replays.
- Developed an interactive error-analysis dashboard and authenticated scoring API. Tested duplicate event handling, two-replica failover and rollback with persisted predictions in local Docker rehearsals.

For an ML role, lead with model selection and leakage prevention. For a software role, lead with the API, tests and recovery. Use the bullets that reflect your own contribution. Be ready to explain how you used coding assistance and which checks you ran or reviewed yourself.

**GitHub description**

A reproducible 30-day churn ranking project with weekly budget constraints, subscriber-level explanations, time-based validation and an authenticated scoring service.

**Suggested topics**

`churn-prediction` · `scikit-learn` · `model-evaluation` · `explainable-ai` · `flask` · `postgresql` · `mlops`

## Three-minute live demonstration

Start at the [local dashboard](http://127.0.0.1:8501/). Keep the [video](portfolio/demo.mp4) ready if the server is unavailable. Use the walkthrough’s original rankings first. The **Model lab** is a separate, later experiment.

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:20 | Start walkthrough | “It’s September 18. We can rank 58 of 162 active members. We have 25 slots.” |
| 0:20–0:45 | Next, then Reveal & compare | “First I freeze the list. Then I reveal cancellations from September 19 through October 18. Both original models found eight of ten. The rule found two.” |
| 0:45–1:05 | Next to the budget chart | “Doubling capacity finds two additional churners with boosted trees. Would those 25 extra contacts be worth their cost?” |
| 1:05–1:35 | Next to reliability, then to subscriber 10150 | “There were 17 false alarms and two misses. This member ranked 41st for boosted trees but 14th for the rule.” Scroll to **What shaped the score?** |
| 1:35–1:55 | Next, then Finish | “These contributions explain a model prediction. We don’t know why the member actually cancelled.” |
| 1:55–2:35 | Model lab, or the [frozen scorecard](data/phase11/2a99bd35e644b496/summary.md) | “Across four Fridays the optimized logistic model caught 29 of 39 positive rows. The boosted challenger caught 30. Both found the same 15 people.” |
| 2:35–3:00 | Close on the [case study](portfolio/case-study.pdf) | “I’d validate on fresh weeks, then randomize eligible members into control and outreach groups. That would let us estimate incremental retention.” |

## A calculation to do on a whiteboard

For subscriber **10150**, open [workouts](data/raw/workouts.csv) and [the subscriber file](data/raw/subscribers.csv). The person joined July 19. By Friday September 18, the week beginning September 13 was still open. The previous two completed weeks began August 16 and 23, with 0 and 3 workouts. The most recent pair began August 30 and September 6, with 1 and 0. Missing weekly rows count as zero for these completed weeks. The change was **1 − 3 = −2**. Cancellation on September 26 falls within the next 30 days. Its date is evidence for the label and never a predictor.

## Questions to rehearse

### Why rank instead of using a 0.5 threshold?

Capacity is fixed. A fixed threshold can select too many people or none. I take the top 25 eligible members per Friday, cap the list at the pool size and compare all methods on the same pool. At 100, everyone eligible is included, so every method finds all 39 positive rows.

### How can recall be 74.4% when precision is only 29%?

Recall divides the 29 hits by 39 positive rows. Precision divides those hits by the 100 selections. There were 71 selected rows without an observed cancellation. The baseline found 12 in the same 100 slots. The gain in recall is 43.6 percentage points, with rounding.

### How did you prevent leakage?

Each feature uses information available on its Friday. I require fully closed workout periods and put scaling inside the training pipeline. A training row’s entire 30-day outcome window must end before its validation Friday. July contains five forward folds. For the September 1 freeze the last training window ended August 30. A randomly shuffled split would mix overlapping histories and future labels.

### Who is excluded? Is the model fair?

The comparison needs four completed membership weeks and usable history. The September 18 result covers 58 ranked members from 162 active members. A model can look strong while leaving new or poorly observed users unscored. I would report coverage and errors across tenure, plan and other meaningful groups, and test a separate cold-start approach. The small sample cannot establish fairness.

### Why keep logistic regression when boosted trees won September?

I ranked configurations by July hits and broke ties using Brier loss. The chosen extended logistic configuration scored 33 July hits versus 28 for the best boosted configuration. September favored boosted trees by one weekly hit and by Brier loss, 0.1205 versus 0.1254. Both found the same distinct churners. Retuning on those results would spend the evaluation period. I would collect another time period before switching.

### What does Brier loss measure?

Average squared error between a probability and the observed zero or one. Lower is better. It rewards usable probabilities even when the order of two contact lists is identical. The raw workout drop is a count, so it has no probability loss here. July-only sigmoid calibration preserved the selected ranking but increased September Brier loss from 0.1254 to 0.1280.

### How much confidence do you have in these results?

There are 234 eligible rows but only 79 people and 17 distinct churners. Repeated observations are dependent. For uncertainty I would resample whole subscribers, preserve their timelines and compare the methods on paired samples. September was explored earlier, so this is a retrospective benchmark. A new time period is the stronger check.

### What would prove the project saves money?

Risk alone cannot answer that. Randomize consenting eligible subscribers once, keep a holdout, register the 30-day outcome and costs in advance, and wait for complete follow-up. Compare retention by original assignment and report uncertainty. Subtract outreach and incentive costs from incremental retained value. The app’s trial data and revenue scenarios are synthetic.

### What happens when a client retries or a replica dies?

The event API persists an event identity with its result. Replaying the same event returns the stored result. In a local two-replica test 56 submissions produced 40 unique scores and 16 duplicates. Both workers shared PostgreSQL. Separate checks exercised a read timeout and rollback. A single database remains a failure point.

### Tell me about a bug you fixed.

“In a local failover test a read returned HTTP 504 just after a replica stopped. Proxy logs showed it still trying the old address. Shorter DNS caching alone didn’t solve it. I added a bounded read retry that reselects an upstream, then tested that submitted changes weren’t replayed. I verified shared sessions and saved campaign history through replica restarts.”

### Which part would you simplify for a real customer?

Start with a weekly batch, a ranked list, a way to record contact eligibility and a reliable outcomes feed. Add live scoring only if a decision must happen between batches. Confirm consent, data quality, monitoring and rollback before enabling any delivery integration.

## Last check before presenting

1. Start the local replay and use **Ctrl K** to find subscriber 10150. Press **Escape** to close search.
2. Rehearse the three-minute route without opening the model lab before the reveal.
3. Be able to draw the [architecture](portfolio/architecture.svg) and [training timeline](portfolio/pipeline.svg) without a screen.
4. Share only the portfolio files or clean release. Keep credentials, operational databases and audit exports private.
