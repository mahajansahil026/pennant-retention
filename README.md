# Pennant · Customer churn prediction

**If a fitness team can contact 25 people each Friday, who should make the list?**

Pennant ranks fitness subscribers by their risk of cancelling in the next 30 days. Across four Fridays, logistic regression identified **15 of 17 people who cancelled**. A rule based on declining workouts found **7 of 17** at the same contact limit. The data is fictional.

[Try the interactive demo](https://mahajansahil026.github.io/pennant-retention/) · [Watch 78 seconds](https://mahajansahil026.github.io/pennant-retention/demo.mp4) · [One-page PDF](https://mahajansahil026.github.io/pennant-retention/case-study.pdf) · [Full app on Render](https://pennant-retention.onrender.com/) · [Release notes](RELEASE.md)

**Try it without signing in.** [Compare the rankings](https://mahajansahil026.github.io/pennant-retention/#results) at 25 contacts a week, then switch to 50. The selected model catches all 39 positive weekly cases at 50, but precision falls from 29% to 19.5%. Would your team double the outreach for that gain?

[![September 18 replay with 58 ranked subscribers and 25 available contacts](portfolio/overview.png)](https://mahajansahil026.github.io/pennant-retention/)

The public demo includes the walkthrough, budget comparison and diagrams. The [Render application](https://pennant-retention.onrender.com/) requires a viewer or operator account. Its free instance can sleep and its session and activity history are temporary. To explore the full replay without credentials, [run it locally](#try-it-locally).

## What the model found

The July validation process selected logistic regression. Across four September Fridays, it found **29 of 39 churn-positive subscriber-weeks** in 100 ranking slots. The workout-drop rule found **12**. That is 74.4% versus 30.8% recall. Precision for the selected model was 29%.

| Method at 25 per Friday | Weekly hits | Unique churners found | Brier loss ↓ |
| --- | ---: | ---: | ---: |
| Workout drop | 12 / 39 | 7 / 17 | No probability |
| Logistic regression · selected | 29 / 39 | 15 / 17 | 0.1254 |
| Boosted trees · challenger | 30 / 39 | 15 / 17 | 0.1205 |

One cancellation can fall in several weekly windows. The boosted challenger gained one hit while finding the same 15 people. September had already been examined during development. I would keep the July choice fixed until a fresh evaluation period is available. Measuring prevented cancellations would require a controlled outreach trial.

[Inspect the frozen results](data/phase11/2a99bd35e644b496/summary.md) · [Compare every budget](data/phase11/2a99bd35e644b496/scorecard.csv) · [Read the verification record](VERIFICATION.md)

## Try it locally

For an offline preview, [download the portfolio ZIP](https://github.com/mahajansahil026/pennant-retention/releases/download/v1.0.2/pennant-portfolio.zip), extract it and open `index.html`. Keep the video, PDF and diagrams beside it.

For the interactive application, use Git and Python 3.15.2. Run these commands in Windows PowerShell.

```powershell
git clone https://github.com/mahajansahil026/pennant-retention.git
cd pennant-retention
python -m venv .venv
$pythonExe = ".\.venv\Scripts\python.exe"
& $pythonExe -m pip install --only-binary=:all: -r requirements-production.txt
& $pythonExe -B dashboard.py
```

Open the [local dashboard](http://127.0.0.1:8501/) and choose **Start walkthrough**. It uses the original models for September 18. Open **Model lab** for the optimized results above. The replay runs on loopback without a login. Keep it local.

For the private console, run `& .\.venv\Scripts\python.exe -B production.py preview` in a separate PowerShell window. Open [Deployment](http://127.0.0.1:8515/deployment) and set up an operator on first use. See [deployment and recovery](DEPLOYMENT.md) for the separate Docker configuration.

## Architecture

![System architecture from fictional histories through the Python build to local replay, authenticated scoring and operational storage](portfolio/architecture.svg)

The replay reads saved rankings and reveals outcomes separately. The authenticated service supports event scoring, role-based approvals and audit history. The scaled configuration uses two application replicas behind Nginx with shared PostgreSQL storage. Simulated experiments stay separate from operational feedback.

## How the model is evaluated

![Time-aware ML pipeline from Friday eligibility through five July folds, September freeze and four-Friday evaluation](portfolio/pipeline.svg)

The pipeline builds 3,058 subscriber snapshots. Each comparison needs two completed two-week periods. The September ranking pool contains 234 eligible rows from 79 people. Members with insufficient history remain visible in coverage counts.

## Verify the release

Use the Windows environment above, Node.js, npm and Microsoft Edge. In a new terminal from the repository root, run the following.

```powershell
npm.cmd install --no-save --ignore-scripts --no-audit --no-fund playwright-core@1.66.1 axe-core@4.14.1
& .\.venv\Scripts\python.exe -B -W error verify_project.py --repeat 2
```

Each pass rebuilds the published artifacts in a temporary directory, checks the portfolio numbers, and runs Python and browser tests. See [release verification](DEPLOYMENT.md#release-verification) for the Linux container and failover checks.

## Project map

| If you want to… | Start here |
| --- | --- |
| Present a three-minute walkthrough | [Interview preparation](INTERVIEW.md) · [Workspace controls](WORKSPACE.md) |
| Rebuild the data and models | [Engineering notes](ENGINEERING.md) · [Optimization code](optimize_models.py) |
| Review scoring and reliability | [Live operations](LIVE_AI.md) · [Deployment](DEPLOYMENT.md) |
| Inspect the synthetic decision workflow | [Intelligence](INTELLIGENCE.md) · [Decisions](DECISIONS.md) · [Campaigns](COMMAND.md) |

## Data credit

[The Work Gym](https://theworkgym.com/datasets/customer-churn/) provides the fictional Pennant dataset for portfolio use. This project uses the [subscriber](data/raw/subscribers.csv) and [workout](data/raw/workouts.csv) files covering April through October 2026. The separate treatment experiments use generated participants and responses. No real outreach or financial impact is claimed.
