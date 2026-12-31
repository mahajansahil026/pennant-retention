const $ = (id) => document.getElementById(id);
const icon = (name) =>
  `<svg class="icon" aria-hidden="true"><use href="icons.svg?v=10#${name}"></use></svg>`;
const money = (v) =>
  v.toLocaleString("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 0 });
const pct = (v) => (v == null ? "—" : (v * 100).toFixed(1) + "%");
const dec = (v) => (v == null ? "—" : v.toFixed(3));
const points = (v) => (v > 0 ? "+" : "") + (100 * v).toFixed(1) + " pp";
const num = (n) => n.toLocaleString("en-GB");
const day = (s) =>
  new Date(s + "T00:00Z").toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
const when = (s) => s.slice(0, 19).replace("T", " ");
const safe = (v) =>
  String(v)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const names = {
  logistic: "Logistic regression",
  boosted: "Gradient boosting",
  forest: "Random forest",
  extra_trees: "Extra trees",
  risk: "Churn score",
  brier: "Brier loss",
  recall: "Recall @ 25",
  auc: "ROC AUC",
  mean_risk: "Mean risk",
  tenure_days: "Tenure in days",
  recent_2w_workouts: "Recent workouts",
  previous_2w_workouts: "Previous workouts",
  activity_change_2w: "Workout change",
  active_share: "Active week share",
  idle_weeks: "Idle weeks",
  weekly_std: "Weekly deviation",
  weekly_slope: "Weekly trend",
  last_week: "Latest workouts",
  last_week_delta: "Weekly change",
  recent_vs_prior_mean: "Recent vs prior mean",
  four_week_total: "Four-week total",
  peak: "Peak workouts",
};
const pages = {
  monitor: [
    "Model monitoring",
    "Historical replay",
    "Review weekly churn performance, drift and alerts.",
  ],
  drift: [
    "Drift analysis",
    "Historical replay",
    "Compare features and scores with the training population.",
  ],
  registry: [
    "Model registry",
    "Historical replay",
    "Compare the champion, challengers and weekly retraining runs.",
  ],
  service: ["Prediction API", "Scoring service", "Score a workout history and inspect service health."],
  policy: [
    "Policy validation",
    "Synthetic holdout",
    "Evaluate the fixed Phase 13 decision rule on a fresh cohort.",
  ],
  audit: [
    "Audit log",
    "Scoring service",
    "Inspect monitoring, scoring and training activity for this release.",
  ],
};
let data,
  tab,
  week,
  fit,
  rows,
  metric = "recall",
  field = "risk",
  alertFilter = "All",
  eventType = "All",
  family = "All",
  pending = false;
let input = JSON.stringify({ tenure_days: 41, workouts: [3, 4, 3, 2, 1, 0] }, null, 2),
  prediction = null;
const stat = (label, value, hint, glyph) =>
  `<div class="card stat"><div class="line">${label}${icon(glyph)}</div><strong>${value}</strong><small>${hint}</small></div>`;
const stats = (...items) => '<div class="executiveStats">' + items.join("") + "</div>";
const panel = (title, hint, body, tools = "") =>
  `<section class="card panel"><div class="heading"><h2>${title}</h2>${tools}</div><p>${hint}</p>${body}</section>`;
const split = (a, b) => `<div class="split">${a}${b}</div>`;
const tag = (text, style = "") => `<span class="tag ${style}">${text}</span>`;
const table = (head, items, highlight = -1) =>
  `<div class="scroll" tabindex="0"><table><thead><tr>${head.map((h) => "<th>" + h + "</th>").join("")}</tr></thead><tbody>${items.map((cells, i) => `<tr class="${i === highlight ? "active" : ""}">${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const kv = (k, v) => `<div class="line kv"><span>${k}</span><b>${v}</b></div>`;
const go = (route, label) =>
  `<button class="textAction" data-go="${route}">${label}${icon("arrow-right")}</button>`;
const select = (id, title, values, current) =>
  `<select id="${id}" aria-label="${title}">${values.map((k) => `<option value="${k}" ${k === current ? "selected" : ""}>${names[k] || k}</option>`).join("")}</select>`;
const fmt = (k, v) => (["recall", "mean_risk"].includes(k) ? pct(v) : dec(v));
const severity = (v) => (v >= data.limits.drift ? "loss" : v >= data.limits.watch ? "warn" : "win");
function trend() {
  const series = data.weeks.map((w) => w.metrics[metric]),
    base = data.baseline[metric];
  const max = Math.max(
    metric === "brier" ? 0.2 : metric === "mean_risk" ? 0.25 : 1,
    ...series,
    base || 0,
  );
  const y = (v) => 100 - (100 * v) / max,
    x = (i) => 9 + (i * 82) / 3;
  const coords = series.map((v, i) => x(i) + " " + y(v)).join(" L");
  const chart = `<div class="legend"><b>Serving model</b>${base == null ? "" : "<span>July reference · " + fmt(metric, base) + "</span>"}</div>
 <div class="trend">${[0, 1, 2, 3, 4].map((i) => `<div class="tick" style="bottom:${25 * i}%"><small>${fmt(metric, (i * max) / 4)}</small></div>`).join("")}
 <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="wash" x2="0" y2="1"><stop stop-color="var(--bar)" stop-opacity=".23"/><stop offset="1" stop-color="var(--bar)" stop-opacity="0"/></linearGradient></defs>
 <path fill="url(#wash)" d="M${coords} V100 H9 Z"/><path fill="none" stroke="var(--bar)" stroke-width="3" vector-effect="non-scaling-stroke" d="M${coords}"/>
 ${base == null ? "" : `<path stroke="var(--cool)" stroke-width="2" stroke-dasharray="5 4" vector-effect="non-scaling-stroke" d="M0 ${y(base)} H100"/>`}</svg>
 ${data.weeks.map((w, i) => `<button class="point" style="left:${x(i)}%;--height:${y(series[i])}%" data-day="${w.day}" aria-pressed="${w === week}" title="${day(w.day)} · ${fmt(metric, series[i])}"><i></i><span>${fmt(metric, series[i])}</span><small>${day(w.day)}</small></button>`).join("")}</div>`;
  return panel(
    "Weekly performance",
    "Select a point to inspect that snapshot.",
    chart,
    select("metric", "Chart metric", ["recall", "brier", "auc", "mean_risk"], metric),
  );
}

function overview() {
  const w = week,
    m = w.metrics,
    s = w.signals.risk;
  const open = w.alerts.filter((a) => !data.reviewed[a.id]);
  const selected = w.alerts.filter(
    (a) => alertFilter === "All" || (alertFilter === "Open" ? !data.reviewed[a.id] : a.level === "High"),
  );
  const top = stats(
    stat("Ranked subscribers", m.rows, m.positives + " churned within 30 days", "users"),
    stat("Recall @ 25", pct(m.recall), m.hits + " of " + m.positives + " churners found", "target"),
    stat("Brier loss", dec(m.brier), "July reference " + dec(data.baseline.brier), "chart-column"),
    stat(
      "Prediction PSI",
      dec(s.psi),
      tag({ win: "Stable", warn: "Watch", loss: "High" }[severity(s.psi)], severity(s.psi)),
      "activity",
    ),
  );
  const high = open.filter((a) => a.level === "High").length;
  const alerts = panel(
    "Alert summary",
    day(w.day) + " · " + w.alerts.length + " signals flagged",
    `<div class="alertHead"><div class="ring" style="--share:${(100 * open.length) / Math.max(w.alerts.length, 1)}%"><div><strong>${open.length}</strong>Open</div></div>
 <div>${kv("High priority", high)}${kv("Watch", open.length - high)}${kv("Reviewed", w.alerts.length - open.length)}</div></div>
 <p class="note">${open.length ? names[open[0].key] + (open[0].type === "Performance" ? " crossed the July performance threshold." : " changed relative to the training population.") : "All flagged signals have been reviewed."}</p>${go("drift", "Inspect distributions")}`,
  );
  const queue = panel(
    "Review queue",
    "Reviews are saved on the server. Thresholds are explained in Methods.",
    selected
      .map(
        (
          a,
        ) => `<div class="alertRow">${tag(a.level, a.level === "High" ? "loss" : "warn")}<div><b>${names[a.key]}</b><small>${a.type}</small></div>
 <strong>${a.key === "recall" ? points(a.value) : a.key === "brier" ? "+" + dec(a.value) : dec(a.value) + " PSI"}</strong>
 ${data.reviewed[a.id] ? tag("Reviewed", "win") : `<button class="outline" data-review="${a.id}" aria-label="Mark reviewed · ${names[a.key]}">Mark reviewed</button>`}</div>`,
      )
      .join("") || '<p class="note">No alerts match this filter.</p>',
    select("alertFilter", "Filter alerts", ["All", "Open", "High"], alertFilter),
  );
  rows = [
    [
      "snapshot",
      "labels_complete",
      "n",
      "hits_at_25",
      "churners",
      "recall",
      "brier",
      "auc",
      "mean_risk",
      "risk_psi",
      "flagged",
      "open",
    ],
    ...data.weeks.map((x) => [
      x.day,
      x.matured,
      x.metrics.rows,
      x.metrics.hits,
      x.metrics.positives,
      x.metrics.recall,
      x.metrics.brier,
      x.metrics.auc,
      x.metrics.mean_risk,
      x.signals.risk.psi,
      x.alerts.length,
      x.alerts.filter((a) => !data.reviewed[a.id]).length,
    ]),
  ];
  return top + split(trend(), alerts) + queue;
}
function drift() {
  const keys = Object.keys(week.signals);
  const heat = `<div class="matrix"><small>Signal</small>${data.weeks.map((w) => "<small>" + day(w.day) + "</small>").join("")}
 ${keys.map((k) => `<span>${names[k]}</span>${data.weeks.map((w) => `<button class="cell ${severity(w.signals[k].psi)}" data-field="${k}" data-day="${w.day}" aria-pressed="${w === week && k === field}" aria-label="${names[k]} ${day(w.day)} PSI ${dec(w.signals[k].psi)}">${dec(w.signals[k].psi)}</button>`).join("")}`).join("")}</div>`;
  const s = week.signals[field],
    cuts = s.cuts.map((v) => (field === "risk" ? pct(v) : +v.toFixed(3)));
  const bars = s.reference
    .map((n, i) => {
      const a = n / data.release.train_rows,
        b = s.sample[i] / week.metrics.rows;
      const label =
        i === 0
          ? "≤ " + cuts[0]
          : i === cuts.length
            ? "&gt; " + cuts.at(-1)
            : "&gt; " + cuts[i - 1] + " to " + cuts[i];
      return `<div class="bin"><b>${label}</b>${[a, b].map((v, j) => `<div><i style="width:${pct(v)}"></i><small>${pct(v)} (${j ? s.sample[i] : n})</small></div>`).join("")}</div>`;
    })
    .join("");
  const summary = panel(
    names[field],
    day(week.day) + " · " + dec(s.psi) + " PSI",
    `<div class="legend"><b>Training</b><span>Replay</span></div>${bars}${kv("Training mean", field === "risk" ? pct(s.before) : dec(s.before))}${kv("Replay mean", field === "risk" ? pct(s.after) : dec(s.after))}<p>Each row groups values by training quantiles. Counts appear in parentheses.</p>`,
  );
  rows = [
    ["day", "signal", "psi", "training_mean", "replay_mean", "threshold"],
    ...data.weeks.flatMap((w) =>
      keys.map((k) => {
        const x = w.signals[k];
        return [
          w.day,
          k,
          x.psi,
          x.before,
          x.after,
          { win: "stable", warn: "watch", loss: "high" }[severity(x.psi)],
        ];
      }),
    ),
  ];
  return split(
    panel(
      "Population stability index",
      "Select a cell to inspect its distribution.",
      `<div class="thresholds">${tag("Stable < 0.10", "win")}${tag("Watch ≥ 0.10", "warn")}${tag("High ≥ 0.25", "loss")}</div>` +
        heat,
    ),
    summary,
  );
}
function registry() {
  if (!fit) {
    rows = [
      ["snapshot", "shadow_status"],
      [week.day, "unverified"],
    ];
    return panel(
      "Shadow version unavailable",
      "The saved model or its report could not be verified. This does not change the frozen serving model.",
      `<button class="primary" id="train">${icon("rotate-ccw")}Rebuild ${day(week.day)} shadow</button>`,
    );
  }
  const r = data.release,
    f = fit.metrics;
  const order = Object.keys(week.models);
  const list = order.map((k) => [names[k], k === r.champion ? "Serving" : "Challenger", week.models[k]]);
  list.push(["Weekly refit", "Shadow", f]);
  const compare = panel(
    "Champion vs challengers",
    "Same " + f.rows + " subscribers · outcomes through " + week.matured,
    table(
      ["Model", "Stage", "Hits @ 25", "Recall", "Brier ↓", "ROC AUC ↑", "Avg. precision ↑"],
      list.map(([name, stage, m]) => [
        name,
        tag(stage, stage === "Serving" ? "win" : ""),
        m.hits + " / " + m.positives,
        pct(m.recall),
        dec(m.brier),
        dec(m.auc),
        dec(m.ap),
      ]),
      order.indexOf(r.champion),
    ),
  );
  const training = panel(
    "Automated retraining",
    "The server fits missing weekly versions on startup. Each run verifies that the saved model reproduces its scores.",
    `<div class="steps">${[
      ["Training rows", fit.rows],
      ["Last outcome", day(fit.last)],
      ["Score date", day(fit.day)],
    ]
      .map(([k, v]) => `<div><small>${k}</small><b>${v}</b></div>`)
      .join("")}</div>
 ${kv("Shadow version", fit.version)}${kv("Change in recall", f.recall == null || week.metrics.recall == null ? "—" : points(f.recall - week.metrics.recall))}${kv("Change in Brier loss", dec(f.brier - week.metrics.brier))}
 <p>Refitting replaces this snapshot’s shadow copy only. The serving version stays frozen.</p><button class="primary" id="train">${icon("rotate-ccw")}Refit ${day(fit.day)} shadow</button>`,
  );
  const release = panel(
    "Serving release",
    tag("Frozen", "win") + " " + r.chosen,
    kv("Run ID", r.run_id) +
      kv("Frozen on", r.freeze) +
      kv("Last outcome", r.last_label) +
      kv("Training snapshots", r.train_rows) +
      kv("Subscribers", r.train_members) +
      kv("Input features", r.features[r.champion].length) +
      `<details><summary>Environment and inputs</summary><p>${Object.entries(r.packages)
        .map(([k, v]) => k + " " + v)
        .join(" · ")}</p><p>${r.features[r.champion].join(", ")}</p></details>`,
  );
  const fits = panel(
    "Shadow versions",
    "A version identifies the configuration, release and mature training records.",
    table(
      ["Score date", "Version", "Training rows", "Latest label", "Recall", "Brier"],
      data.fits.map((s) => [
        s.day,
        s.version,
        s.rows,
        s.last,
        pct(s.metrics.recall),
        dec(s.metrics.brier),
      ]),
      data.fits.indexOf(fit),
    ),
  );
  const search = data.search.filter((c) => family === "All" || c.family === family);
  const experiments = panel(
    "Experiment history",
    "July time-forward validation · family winners highlighted by stage.",
    table(
      ["Candidate", "Stage", "Features", "Parameter", "Hits / contacts", "Brier"],
      search.map((c) => [
        c.candidate,
        c.winner === "True" ? tag("Selected", "win") : "Evaluated",
        c.features,
        c.parameter + " = " + c.value,
        c.hits + " / " + c.contacts,
        dec(+c.brier),
      ]),
    ),
    select("family", "Model family", ["All", ...order], family),
  );
  rows = [
    ["date", "model", "stage", "version", "hits", "positives", "recall", "brier", "auc", "ap"],
    ...list.map(([k, s, m]) => [
      week.day,
      k,
      s,
      s === "Shadow" ? fit.version : r.version,
      m.hits,
      m.positives,
      m.recall,
      m.brier,
      m.auc,
      m.ap,
    ]),
  ];
  return compare + split(training, release) + fits + experiments;
}

function service() {
  const h = data.health,
    c = Object.entries(h.checks);
  rows = [
    ["time_utc", "version", "check", "passed", "successful_scores", "rejected", "failed", "p95_ms"],
    ...c.map(([k, v]) => [h.at, h.serving_version || h.version, k, v, h.requests, h.rejected, h.failures, h.p95]),
  ];
  const statsRow = stats(
    stat(
      "Checks passed",
      c.filter((x) => x[1]).length + " / " + c.length,
      "Current service probe",
      "circle-check",
    ),
    stat("Successful scores", num(h.requests), "For this release", "activity"),
    stat("Rejected inputs", h.rejected, h.failures + " internal scoring errors", "circle-alert"),
    stat(
      "P95 latency",
      h.p95 == null ? "—" : h.p95.toFixed(1) + " ms",
      h.times.length + " recent scores",
      "history",
    ),
  );
  const editor = panel(
    "Try a prediction",
    `${tag("POST", "win")} <code>/api/v1/predict</code>`,
    `<p>Enter tenure in days (27–75) and one count from 0 to 5 for each completed membership week, oldest first. Only these two fields are accepted.</p>
 <label for="input">Request body · JSON</label><textarea id="input" spellcheck="false">${safe(input)}</textarea>
 ${document.body.dataset.role && document.body.dataset.role !== "viewer" ? '<label><input type="checkbox" id="trackScore"> Record this prediction for 30-day follow-up</label><p>Leave unchecked to test without affecting live outcomes or drift.</p>' : ""}
 <div class="submit"><button class="primary" id="score">${icon("play")}Run prediction</button><button id="sample" class="outline">Reset example</button></div>
 <div id="response" role="status">${prediction ? `<div class="prediction">${kv("30-day churn score", pct(prediction.risk_30d))}${kv("Serving version", prediction.version)}${kv("Scoring time", prediction.latency_ms.toFixed(2) + " ms")}</div><details><summary>Full JSON response</summary><pre>${safe(JSON.stringify(prediction, null, 2))}</pre></details>` : ""}</div>`,
  );
  const checks = panel(
    "Service health",
    "Service checks · " + when(h.at) + " UTC",
    c.map(([k, v]) => kv(k, tag(v ? "Passed" : "Failed", v ? "win" : "loss"))).join("") +
      kv("Process uptime", Math.floor(h.uptime / 60) + "m " + (h.uptime % 60) + "s") +
      `<p class="note">The scoring probe runs without saving a customer record. Use refresh to repeat the checks.</p>${go("audit", "View activity")}`,
  );
  const stream = h.drift;
  const shifts = Object.entries(stream.psi).sort((a, b) => b[1] - a[1]);
  const live = panel(
    "Incoming request drift",
    "Latest 100 successful scores in this process · training bins · " + stream.samples + " collected",
    (shifts.length
      ? table(
          ["Signal", "PSI", "Level"],
          shifts.map(([k, v]) => [
            names[k],
            dec(v),
            tag({ win: "Stable", warn: "Watch", loss: "High" }[severity(v)], severity(v)),
          ]),
        )
      : `<div class="progress"><i style="width:${pct(stream.samples / stream.minimum)}"></i></div>
    <p>${stream.minimum - stream.samples} more valid requests before drift is calculated.</p>`) +
      '<p class="note">This window includes test requests and resets on restart. It measures distribution changes only. Accuracy needs completed 30-day outcomes.</p>',
    tag(stream.level, { High: "loss", Watch: "warn", Stable: "win" }[stream.level]),
  );
  return statsRow + split(editor, checks) + live;
}
function policy() {
  const p = data.policy,
    b = p.rows.at(-1);
  const header = stats(
    stat("New participants", num(p.n), "Simulation seed " + p.seed, "users"),
    stat("Contact limit", "1,500", "One action per person", "target"),
    stat("Estimated saves", b.saves.toFixed(1), "Optimized vs control", "user-check"),
    stat("Estimated net", money(b.net), "Based on simulated outcomes", "chart-column"),
  );
  const extent =
    Math.max(...p.comparisons.map((c) => Math.max(Math.abs(c.high), Math.abs(c.low)))) * 1.05;
  const position = (v) => 50 + (50 * v) / extent;
  const chart = panel(
    "Incremental net value",
    "Optimized allocation · paired 95% intervals",
    p.comparisons
      .map(
        (
          c,
        ) => `<div class="estimate arm1"><div class="line"><b>vs ${c.against}</b><strong>${money(c.net)}</strong></div>
 <div class="whisker"><i style="left:${position(c.low)}%;width:${position(c.high) - position(c.low)}%"></i><b style="left:${position(c.net)}%"></b></div><small>${money(c.low)} to ${money(c.high)}</small></div>`,
      )
      .join("") +
      `<p>Center line marks zero. These approximate intervals describe the simulated trial. They do not establish real campaign impact.</p>`,
  );
  const rules = panel(
    "Locked assumptions",
    "Default Phase 13 settings",
    kv("Revenue per save", "£120") +
      kv("Guided restart", "£3.00") +
      kv("Progress check-in", "£1.50") +
      kv("Uplift model", p.model) +
      "<p>Risk first assigns guided restart to the highest scores. The optimizer picks the highest positive predicted net per contact.</p>",
  );
  rows = [
    [
      "synthetic_seed",
      "rule",
      "no_contact",
      "restart",
      "checkin",
      "expected_saves",
      "estimated_saves",
      "cost_gbp",
      "net_gbp",
    ],
    ...p.rows.map((r) => [p.seed, r.name, ...r.mix, r.predicted, r.saves, r.spend, r.net]),
  ];
  return (
    header +
    split(chart, rules) +
    panel(
      "Holdout scorecard",
      "New randomized participants from the same simulator. All estimates compare with no contact.",
      table(
        [
          "Rule",
          "No contact",
          "Restart",
          "Check-in",
          "Forecast saves",
          "Trial saves",
          "Spend",
          "Net value",
        ],
        p.rows.map((r) => [
          r.name,
          ...r.mix.map(num),
          r.predicted.toFixed(1),
          r.saves.toFixed(1),
          money(r.spend),
          money(r.net),
        ]),
        2,
      ) +
        `<p class="note">The uplift models and allocation rule were fixed before evaluation. A prospective pilot with independent outcomes is still required.</p>`,
    )
  );
}
function audit() {
  const kinds = ["All", ...new Set(data.events.map((e) => e.kind))];
  if (!kinds.includes(eventType)) eventType = "All";
  const selected = data.events.filter((e) => eventType === "All" || e.kind === eventType);
  rows = [
    ["event_id", "utc", "release", "event", "details", "ms"],
    ...selected.map((e) => [e.id, e.created, e.run, e.kind, e.detail, e.ms]),
  ];
  return panel(
    "Activity history",
    "Most recent 200 events for this release · UTC · newest first",
    table(
      ["Event", "Time", "Type", "Details", "Duration"],
      selected.map((e) => [
        "#" + e.id,
        when(e.created),
        tag(safe(e.kind), /failed|Rejected/.test(e.kind) ? "loss" : ""),
        safe(e.detail),
        e.ms == null ? "—" : e.ms.toFixed(2) + " ms",
      ]),
    ),
    select("eventType", "Activity type", kinds, eventType),
  );
}
function render() {
  const r = data.release;
  week = data.weeks.find((w) => w.day === $("week").value) || data.weeks.at(-1);
  fit = data.fits.find((f) => f.day === week.day);
  $("week").value = week.day;
  $("model").textContent = names[r.champion];
  $("version").textContent = r.version;
  $("maturity").textContent = week.matured;
  const [title, mode, subtitle] = pages[tab];
  $("controls").hidden = mode !== "Historical replay";
  document.title = "Pennant · " + title;
  document.querySelector("h1").textContent = title;
  $("subtitle").innerHTML = tag(mode) + " " + subtitle;
  for (const btn of document.querySelectorAll("[data-page]")) {
    const active = btn.dataset.page === tab;
    btn.setAttribute("aria-pressed", active);
    if (active) $("crumb").textContent = btn.textContent;
  }
  $("status").textContent = data.health.ready ? "API healthy" : "Check service";
  $("status").className = data.health.ready ? "win" : "loss";
  $("updated").textContent = "Health checked " + when(data.health.at) + " UTC · Every 30 seconds";
  $("results").innerHTML = { monitor: overview, registry, service, audit, drift, policy }[tab]();
  const role = document.body.dataset.role;
  if (role && role !== "operator") {
    for (const button of document.querySelectorAll("#train, [data-review], #score")) {
      if (button.id === "score" && role === "analyst") continue;
      button.disabled = true;
      button.textContent = button.id === "score" ? "Analyst access required" : "Operator access required";
      const action = button.getAttribute("aria-label");
      if (action) button.setAttribute("aria-label", button.textContent + " · " + action);
    }
  }
  $("workspace").hidden = false;
  $("loading").hidden = true;
}
function message(text, bad = false) {
  $("message").textContent = text;
  $("message").classList.toggle("error", bad);
}
async function api(url, body) {
  const response = await fetch(
    url,
    body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body },
  );
  const payload = await response.json();
  if (!response.ok) throw Error(payload.error || "Service unavailable.");
  return payload;
}
async function run(path = "/api/ops", body, success = "") {
  if (pending) return;
  pending = true;
  $("workspace").inert = true;
  $("refresh").disabled = true;
  message("Checking service…");
  try {
    if (path === "/api/v1/predict" || path === "/api/ops/simulate") {
      prediction = null;
      prediction = await api(path, body);
      data = await api("/api/ops");
    } else data = await api(path, body);
    const selected = $("week").value;
    $("week").innerHTML = data.weeks
      .map((w) => `<option value="${w.day}">${day(w.day)} 2026</option>`)
      .join("");
    $("week").value = selected || data.weeks.at(-1).day;
    if (prediction?.version !== (data.health.serving_version || data.release.version)) prediction = null;
    render();
    message(success);
  } catch (error) {
    $("status").textContent = "Check service";
    $("status").className = "loss";
    if (!data || path === "/api/ops") {
      $("workspace").hidden = true;
      $("loading").hidden = false;
      $("loading").innerHTML =
        '<h2>Operations unavailable</h2><p>Check the local server and model release, then retry.</p><button class="primary" id="retry">Retry</button>';
    } else {
      if (path === "/api/v1/predict" || path === "/api/ops/simulate") {
        $("response")?.replaceChildren();
        try {
          data = await api("/api/ops");
          render();
        } catch {}
      }
      message(error.message, true);
    }
  } finally {
    pending = false;
    $("workspace").inert = false;
    $("refresh").disabled = false;
  }
}
function route() {
  const key = location.hash.slice(1);
  tab = Object.hasOwn(pages, key) ? key : "monitor";
  if (data && !$("workspace").hidden) render();
  message("");
  window.scrollTo(0, 0);
}
function download() {
  const csv = rows
    .map((row) => row.map((value) => '"' + String(value ?? "").replaceAll('"', '""') + '"').join(","))
    .join("\r\n");
  const link = document.createElement("a");
  link.download = "pennant-" + tab + "-" + data.release.version + ".csv";
  link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
for (const el of document.querySelectorAll("[data-icon]")) el.outerHTML = icon(el.dataset.icon);
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  if (d.page || d.go) {
    location.hash = d.page || d.go;
    return;
  }
  if (d.day) {
    if (d.field) field = d.field;
    $("week").value = d.day;
    render();
    message("");
    $("results").querySelector("[aria-pressed=true]")?.focus({ preventScroll: true });
    return;
  }
  if (d.review)
    return run("/api/ops/review", JSON.stringify({ alert: d.review }), "Alert marked reviewed.");
  switch (b.id) {
    case "retry":
    case "refresh":
      return run();

    case "guide":
      $("methods").showModal();
      break;
    case "close":
      $("methods").close();
      break;
    case "download":
      download();
      break;
    case "train":
      return run(
        "/api/ops/retrain",
        JSON.stringify({ day: week.day }),
        "Shadow model refitted and verified. The serving version is unchanged.",
      );
    case "score":
      if ($("trackScore") && !$("trackScore").checked)
        return run("/api/ops/simulate", input, "Test complete. No prediction recorded.");
      return run("/api/v1/predict", input, "Prediction complete.");
    case "sample":
      prediction = null;
      input = JSON.stringify({ tenure_days: 41, workouts: [3, 4, 3, 2, 1, 0] }, null, 2);
      render();
      message("");
      break;
  }
});
document.addEventListener("input", (e) => {
  if (e.target.id === "input") {
    input = e.target.value;
    prediction = null;
    $("response").replaceChildren();
    message("");
  }
});
document.addEventListener("change", (e) => {
  const { id, value } = e.target;
  if (e.target.tagName !== "SELECT") return;
  if (id === "metric") metric = value;
  if (id === "alertFilter") alertFilter = value;
  if (id === "family") family = value;
  if (id === "eventType") eventType = value;
  render();
  message("");
  $(id).focus({ preventScroll: true });
});
window.addEventListener("hashchange", route);
route();
run();
async function heartbeat() {
  if (document.hidden || pending || !data || $("workspace").hidden) return;
  const previous = data.health;
  try {
    const response = await fetch("/api/v1/health");
    const h = await response.json();
    if (pending || previous !== data.health) return;
    if (!h.checks || h.version !== data.release.version) throw Error();
    if (prediction && prediction.version !== (h.serving_version || h.version)) {
      prediction = null;
      $("response")?.replaceChildren();
      message("Serving version changed. Run a new prediction.");
    }
    data.health = h;
    $("status").textContent = h.ready ? "API healthy" : "Check service";
    $("status").className = h.ready ? "win" : "loss";
    $("updated").textContent = "Health checked " + when(h.at) + " UTC · Every 30 seconds";
    if (tab === "service" && !$("results").contains(document.activeElement)) render();
  } catch {
    if (!pending && previous === data.health) {
      $("status").textContent = "Check service";
      $("status").className = "loss";
      $("updated").textContent = "Health check unavailable · Last data " + when(previous.at) + " UTC";
    }
  }
}
setInterval(heartbeat, 30000);
