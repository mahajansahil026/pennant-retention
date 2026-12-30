# Pennant model evaluation

Run `2a99bd35e644b496` · Model `49537c2c4d9a47e0` · Frozen 2026-09-01

July chose **logistic-extended-10** using 25 contacts per Friday.
The table counts subscriber-weeks on four September Fridays. People can recur.
The calibrated row applies a July-only sigmoid to the chosen model.

| Method | Hits | Contacts | Distinct churners found | Recall | Brier |
|---|---:|---:|---:|---:|---:|
| logistic | 29 | 100 | 15 | 74.4% | 0.1254 |
| extra_trees | 28 | 100 | 15 | 71.8% | 0.1245 |
| forest | 28 | 100 | 15 | 71.8% | 0.1239 |
| boosted | 30 | 100 | 15 | 76.9% | 0.1205 |
| calibrated | 29 | 100 | 15 | 74.4% | 0.1280 |
| phase5_logistic | 20 | 100 | 12 | 51.3% | 0.1358 |
| phase5_boosted | 25 | 100 | 15 | 64.1% | 0.1331 |
| workout_drop | 12 | 100 | 7 | 30.8% | — |

See report.html for weekly budgets, previously unseen subscribers, calibration and drift.
Historical simulation only. September was previously examined in earlier phases.
No existing replay model was replaced.
