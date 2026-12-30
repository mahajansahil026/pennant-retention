# Pennant · Workspace guide

## Start here

The [interview dashboard](http://127.0.0.1:8501/) opens the historical replay on this computer. Choose **Start walkthrough** to follow one decision in seven steps. The [authenticated workspace](http://127.0.0.1:8515/deployment) includes the same dashboards and the private tools. Run the commands in [README](README.md) in separate terminals to start both. Keep the open demo on loopback. The demo's private links use the default preview port 8515.

| Workspace | Where to start |
| --- | --- |
| Overview | Choose a Friday, ranking model and contact budget. Inspect the risk cutoff and activity mix. |
| Predictions | Inspect the ranked list, then reveal the next 30 days for that Friday. |
| Subscribers | Open a profile and check completed activity, score history and local explanations. |
| Retention | Carry the replay date, selected member and budget into the optimized model. Inspect scenarios and costs. |
| Experiments | Compare synthetic treatment groups or design a randomized study. |
| Decisions | Sign in to compare next actions and inspect approvals. |
| ML operations | Review historical performance, drift and serving checks. |

**Analysis** groups the budget explorer, model comparison, reliability and model lab. **Enterprise** in the authenticated sidebar contains intelligence, campaign command and live AI. The deployment console and sign-out action are next to the signed-in account. On narrow screens use the menu at the top left.

## Controls

| Shortcut | Action |
| --- | --- |
| Ctrl K, Cmd K or / | Search pages by name or subscribers by numeric ID |
| ↑ and ↓, then Enter | Select and open a search result |
| ? | View shortcuts |
| Escape | Close a dialog or exit the walkthrough |
| ← and →, Home and End | Change the focused overview cutoff or navigate campaign wave buttons |

Replay search uses the current Friday and ranking model. From other dashboards, numeric search opens the latest ranked September snapshot for each matching subscriber. Search never requests the outcome endpoint. The model lab and historical operations expose outcome data, so opening either from replay requires confirmation. The theme is saved per browser origin. The two local ports can use different preferences.

## Before an interview

1. Run [the full verification suite](README.md#verify-the-release) twice. Keep both application processes on the current revision after changes to the server or templates.
2. Use the overview walkthrough in a narrow and wide window. Confirm that exiting restores the original week, model and budget.
3. In [Campaign command](http://127.0.0.1:8515/command), simulate a disruption, select a wave by clicking the chart, and inspect the forecast shortfall. Rehearsals use fictional outcomes. No messages are sent.
4. For a portfolio demo, explain the difference between weekly ranking hits and distinct people, and between simulated value and measured retention. Use the [verification record](VERIFICATION.md) for the frozen numbers.
5. Keep the [offline presentation](portfolio/index.html) and [demo video](portfolio/demo.mp4) available in case the local server is unavailable. Keep operational databases, credentials and private audit exports out of the repository.

The automated checks use Edge with Playwright. Keyboard and automated accessibility checks supplement manual review. Real devices, assistive technologies, hosted services and delivery providers require separate evaluation.
