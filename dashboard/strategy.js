const $ = (id) => document.getElementById(id);
const icon = (id) => `<svg class="icon" aria-hidden="true"><use href="icons.svg?v=10#${id}"></use></svg>`;
const pages = {
  explain: [
    "Risk explanations",
    "Explore individual scores and the features that matter across the weekly cohort.",
  ],
  simulate: ["What-if lab", "Change two completed weeks and compare the four frozen models."],
  segments: ["Risk segments", "Review outreach ideas by risk tier, then inspect individual subscribers."],
  plan: ["Retention economics", "Estimate the cost and potential return of this week’s contact plan."],
};
const labels = {
  logistic: "Logistic regression",
  boosted: "Boosted trees",
  forest: "Random forest",
  extra_trees: "Extra trees",
};
const fieldLabels = {
  tenure_days: ["Tenure", "Days since signup"],
  previous_2w_workouts: ["Previous workouts", "Workouts in the earlier two weeks"],
  recent_2w_workouts: ["Recent workouts", "Workouts in the last two weeks"],
  activity_change_2w: ["Activity change", "Recent total minus previous total"],
  last_week: ["Latest week", "Workouts in the most recent completed week"],
  last_week_delta: ["One-week change", "Latest week minus the week before"],
  active_share: ["Active weeks", "Share of completed weeks with a workout"],
  idle_weeks: ["Idle streak", "Consecutive weeks with no logged workouts"],
  peak: ["Peak week", "Highest workout count in a completed week"],
  weekly_std: ["Weekly variability", "Standard deviation of weekly workout counts"],
  weekly_slope: ["Activity trend", "Change in workouts per week along a fitted line"],
  recent_vs_prior_mean: [
    "Recent vs. usual",
    "Recent weekly average minus the average across all earlier weeks",
  ],
  four_week_total: ["Four-week volume", "Total workouts across the latest four weeks"],
};
const names = ["High", "Medium", "Low"];
const ranges = ["25% and above", "10% to under 25%", "Below 10%"];
const settings = new URLSearchParams(location.search);
let data,
  rows,
  person,
  tab = "explain",
  scope = "local",
  expanded = false,
  segment = "all",
  edits,
  focusField = null;
const model = () => $("model").value;
const limit = () => Number($("capacity").value);
const contacts = () => rows.slice(0, limit());
const score = (r, m = model()) => r.scores[m].risk;
const rank = (r) => rows.indexOf(r) + 1;
const tier = (v) => (v >= 0.25 ? 0 : v >= 0.1 ? 1 : 2);
const badge = (v) => `<span class="tag tier${tier(v)}">${names[tier(v)]} risk</span>`;
const pp = (v) => (v > 0 ? "+" : "") + (v * 100).toFixed(2) + " pp";
const pct = (v) => (v * 100).toFixed(1) + "%";
const money = (v) =>
  v.toLocaleString("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 2 });
const total = (values) => values.reduce((a, b) => a + b, 0);
const average = (values) => total(values) / values.length;
const quantile = (sorted, q) => {
  const pos = q * (sorted.length - 1),
    i = Math.floor(pos);
  return sorted[i] + (pos - i) * ((sorted[i + 1] ?? sorted[i]) - sorted[i]);
};
function bounds(values) {
  const sorted = [...values].sort((a, b) => a - b);
  return [quantile(sorted, 0.1), quantile(sorted, 0.9)];
}
const band = (r) => bounds(r.scores[model()].boot);
// Every column is one common subscriber-cluster refit for the entire Friday.
const refitRanks = new Map();
function rankStability(r) {
  const ranks = refitRanks.get(r.id);
  return ranks.filter((i) => i <= limit()).length / ranks.length;
}
function indexRefits() {
  refitRanks.clear();
  for (const r of rows) refitRanks.set(r.id, []);
  for (let i = 0; i < data.replicates; i++) {
    const ordered = [...rows].sort(
      (a, b) => b.scores[model()].boot[i] - a.scores[model()].boot[i] || a.id - b.id,
    );
    ordered.forEach((r, j) => refitRanks.get(r.id).push(j + 1));
  }
}
const valueText = (key, v) =>
  key === "active_share" ? pct(v) : Number(v.toFixed(2)) + (key === "tenure_days" ? " days" : "");
const dateText = (d) =>
  new Date(d + "T12:00:00").toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
function suggestion(r) {
  const c = r.counts,
    recent = c.at(-1) + c.at(-2),
    previous = c.at(-3) + c.at(-4);
  if (tier(score(r)) === 2)
    return [
      "Maintain routine",
      "Recent activity and a low score support a light touch. Keep regular updates and skip a special offer.",
      "Your next weekly activity summary is ready when you are.",
    ];
  if (!recent)
    return [
      "Offer a restart",
      "No workouts were logged in the last two weeks. Offer a short session and ask about barriers.",
      "Would a short guided session help you get back into your routine?",
    ];
  if (recent < previous)
    return [
      "Adapt the schedule",
      `Workouts fell from ${previous} to ${recent}. Offer a flexible session or an optional reminder.`,
      "Would you like to move your next session to a time that works better?",
    ];
  if (!c.at(-1))
    return [
      "Check in",
      "Activity paused in the latest week. Ask whether a reminder would be helpful.",
      "Would you like a reminder for your next workout?",
    ];
  if (r.values[0] < 49)
    return [
      "Support onboarding",
      "This member is in the first seven weeks. Offer a goal review before proposing an incentive.",
      "How are your first weeks going? We can help you pick your next goal.",
    ];
  return [
    "Review progress",
    `Recent workouts moved from ${previous} to ${recent}. Ask about goals before assuming disengagement.`,
    "Would you like to review your progress and set a new training goal?",
  ];
}
function stat(label, value, note, glyph) {
  return `<div class="card stat"><div class="line">${label}${icon(glyph)}</div><strong>${value}</strong><small>${note}</small></div>`;
}
function profile() {
  const risk = score(person),
    i = rank(person),
    [low, high] = band(person);
  return `<section class="card identity"><div class="memberName"><div class="avatar">${icon("users")}</div><div><h2>Subscriber ${person.id}</h2><p>${person.values[0]} days · Rank ${i} of ${rows.length}</p></div></div>
 <div><small>Predicted risk</small><strong>${pct(risk)}</strong>${badge(risk)}</div>
 <div class="rangeBox"><small>Middle 80% of refits</small><b>${pct(low)} – ${pct(high)}</b>
 <div class="rangeTrack"><i style="left:${pct(low)};width:${pct(high - low)}"></i><em style="left:${pct(risk)}"></em></div></div>
 <div><small>Contact decision</small><b>${i <= limit() ? "Selected" : "Outside list"}</b><p id="stability">In ${pct(rankStability(person))} of refit lists</p></div></section>`;
}
function switches(key, options, active) {
  return `<div class="toggle">${options.map(([k, label]) => `<button data-${key}="${k}" aria-pressed="${k === active}">${label}</button>`).join("")}</div>`;
}
function drivers() {
  const local = scope === "local";
  const method = data.methods[model()];
  const impacts = method.fields
    .map((key, i) => ({
      key,
      i,
      impact: local
        ? person.scores[model()].shap[i]
        : average(rows.map((r) => Math.abs(r.scores[model()].shap[i]))),
    }))
    .sort((a, b) => Math.abs(b.impact) - Math.abs(a.impact));
  const max = Math.max(0.000001, Math.abs(impacts[0].impact));
  const display = impacts.slice(0, expanded ? undefined : 6);
  const active = display.find((d) => d.key === focusField) ?? display[0];
  const base = method.base;
  const bars = display
    .map(
      ({
        key,
        impact,
        i,
      }) => `<button data-feature="${key}" aria-pressed="${key === active.key}" class="impactRow ${local ? (impact < 0 ? "negative" : "positive") : "absolute"}">
 <span>${fieldLabels[key][0]}<small>${local ? valueText(key, person.values[i]) : "Mean absolute SHAP"}</small></span>
 <span class="impactLine"><i style="width:${(Math.abs(impact) / max) * (local ? 50 : 100)}%"></i></span>
 <b>${local ? pp(impact) : pp(impact).replace("+", "")}</b></button>`,
    )
    .join("");
  return `<section class="card panel drivers"><div class="line"><h2>${local ? "What shaped this score?" : "Global feature importance"}</h2>
 ${switches(
   "scope",
   [
     ["local", "Individual"],
     ["global", "Global"],
   ],
   scope,
 )}</div>
 <p>${local ? "Estimated SHAP contributions in percentage points" : "Mean absolute impact across " + rows.length + " ranked subscribers this Friday"}</p>
 <div class="baseline">${local ? `Training average <b>${pct(base)}</b> ${icon("arrow-right")} Subscriber <b>${pct(score(person))}</b>` : `${labels[model()]} · ${method.fields.length} features`}</div>
 ${local ? '<div class="impactKey"><span>← Lowers risk</span><span>Raises risk →</span></div>' : ""}
 ${bars}
 <p class="fieldHint" role="status"><b>${fieldLabels[active.key][0]}</b> · ${fieldLabels[active.key][1]}. ${local ? `This input ${active.impact < 0 ? "lowered" : active.impact > 0 ? "raised" : "did not change"} the score${active.impact ? " by " + pp(Math.abs(active.impact)).slice(1) : ""}.` : "Direction varies by subscriber."}</p>
 ${impacts.length > 6 ? `<button class="textAction" data-expand="features" aria-expanded="${expanded}">${expanded ? "Show fewer features" : "Show all " + impacts.length + " features"} ${icon("chevron-down")}</button>` : ""}
 </section>`;
}
function compareCard(sim = false) {
  return `<section class="card panel"><h2>${sim ? "Model response" : "Model comparison"}</h2>
 <p>${sim ? "Original → edited 30-day score" : "Select a model to inspect its explanation."}</p>
 <div class="scoreRows">${Object.keys(data.methods)
   .map((m) => {
     const current = score(person, m),
       v = sim ? editedScore(m) : current;
     return `<button class="modelRow" data-method="${m}" aria-pressed="${m === model()}"><span class="line">${labels[m]}<b>${sim ? pct(current) + " → " : ""}${pct(v)}</b></span><span class="track"><i style="width:${pct(v)}"></i></span></button>`;
   })
   .join("")}</div>
 <p>${sim ? "Edits stay in the simulator. The original plan is unchanged." : "The range above shows sensitivity to the training sample. It cannot tell us whether this subscriber will leave."}</p></section>`;
}
function advice() {
  const [title, reason, draft] = suggestion(person);
  return `<section class="card panel suggestion"><div class="line"><h2>${icon("sparkles")} ${title}</h2><span class="tag">Proposed</span></div>
 <p>${reason}</p><blockquote>${draft}</blockquote>
 <button class="textAction" data-open="simulate">Test a workout scenario ${icon("arrow-right")}</button></section>`;
}
function explain() {
  return (
    profile() +
    `<div class="split">${drivers()}<div class="stack">${compareCard()}${advice()}</div></div>`
  );
}

const editedScore = (m) => person.scores[m].grid[edits[0] * (data.maximum + 1) + edits[1]];
function simulate() {
  const values = person.scores[model()].grid;
  const n = data.maximum + 1,
    low = Math.min(...values),
    high = Math.max(...values);
  const current = score(person),
    next = editedScore(model());
  const newRank =
    1 +
    rows.filter((r) => r !== person && (score(r) > next || (score(r) === next && r.id < person.id)))
      .length;
  const counts = person.counts;
  const plot = values
    .map((v, i) => {
      const a = Math.floor(i / n),
        b = i % n,
        hit = a === edits[0] && b === edits[1],
        actual = a === counts.at(-2) && b === counts.at(-1);
      const intensity = high === low ? 0 : (v - low) / (high - low);
      return `${b === 0 ? `<span>${a}</span>` : ""}<button data-pair="${i}" style="--level:${8 + intensity * 42}%" class="${actual ? "actual" : ""}" aria-pressed="${hit}" aria-label="${pct(v)} risk, ${a} then ${b} workouts${actual ? ", recorded" : ""}">${pct(v)}</button>`;
    })
    .join("");
  return `<section class="executiveStats">${stat("Recorded risk", pct(current), "Subscriber " + person.id, "users") + stat("Scenario risk", pct(next), pp(next - current) + " change", "activity") + stat("Revised rank", "#" + newRank, "Original rank " + rank(person), "chart-column") + stat("Scenario list", newRank <= limit() ? "In" : "Out", "Other scores held fixed", "target")}</section>
 <div class="split"><section class="card panel"><div class="line"><h2>Workout scenarios</h2><button class="textAction" data-reset="scenario">${icon("rotate-ccw")} Reset</button></div>
 <p>Select a square or adjust the last two completed weeks.</p>
 <div class="editors">${edits.map((v, i) => `<label>${i ? "Latest week" : "Week before"}<select data-edit="${i}">${Array.from({ length: n }, (_, j) => `<option value="${j}" ${v === j ? "selected" : ""}>${j} workout${j === 1 ? "" : "s"}</option>`).join("")}</select></label>`).join("")}</div>
 <div class="heatLabel">Latest week →</div><div class="heat" style="--n:${n}"><span>Prior ↓</span>${Array.from({ length: n }, (_, i) => `<span>${i}</span>`).join("")}${plot}</div>
 <div class="heatKey"><span>● Recorded</span><span>Outline · Edited</span><span>${pct(low)} <i></i> ${pct(high)}</span></div>
 <p class="fieldHint">The model recomputes all activity inputs from each edited history. A lower score does not prove that changing workouts prevents cancellation.</p></section>
 <div class="stack">${compareCard(true)}
 <section class="card panel"><h2>Completed workout weeks</h2><p>Final two bars reflect this scenario.</p>
 <div class="weekly">${[...counts.slice(0, -2), ...edits].map((v, i) => `<div><b>${v}</b><i style="height:${Math.max(2, (100 * v) / data.maximum)}px"></i>W${i + 1}</div>`).join("")}</div></section></div></div>`;
}

function segmentsView() {
  const selected = segment === "all" ? rows : rows.filter((r) => tier(score(r)) === Number(segment));
  const buttons = names
    .map((name, i) => {
      const members = rows.filter((r) => tier(score(r)) === i);
      const n = members.filter((r) => rank(r) <= limit()).length;
      return `<button class="card bucket tier${i}" data-tier="${i}" aria-pressed="${segment === String(i)}"><span class="line"><b>${name} risk</b><small>${ranges[i]}</small></span>
 <strong>${members.length}</strong><span class="track"><i style="width:${pct(members.length / rows.length)}"></i></span>
 <small>${n} selected · ${members.length ? pct(average(members.map((r) => score(r)))) + " mean risk" : "Empty group"}</small></button>`;
    })
    .join("");
  return `<div class="buckets">${buttons}</div><section class="card panel">
 <div class="line"><h2>${segment === "all" ? "All ranked subscribers" : names[Number(segment)] + " risk"} · ${selected.length}</h2><button class="textAction" data-tier="all">Show all</button></div>
 <p>Choose a subscriber to review the recommendation. Segment filters keep the full ranking cutoff. Exports include the entire selected list.</p>
 <div class="scroll" tabindex="0"><table><thead><tr>${["Rank", "Subscriber", "Risk", "Refit range", "Tier", "Contact list", "Suggested action"].map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${selected.map((r) => `<tr><td>${rank(r)}</td><td><button data-member="${r.id}" class="textAction">${r.id} ${icon("arrow-up-right")}</button></td><td>${pct(score(r))}</td><td>${band(r).map(pct).join(" – ")}</td><td>${badge(score(r))}</td><td>${rank(r) <= limit() ? "Selected" : "Outside list"}</td><td>${suggestion(r)[0]}</td></tr>`).join("") || '<tr><td colspan="7">No subscribers in this risk tier.</td></tr>'}</tbody></table></div>
 </section>`;
}

const defaults = { cost: 3, value: 120, save: 15 };
const assumptions = [
  ["cost", "Cost per contact (£)", 100, 0.5],
  ["value", "Net contribution per save (£)", 1000, 5],
  ["save", "Assumed save rate (%)", 100, 1],
];
let inputs = { ...defaults };
function economics(list, params) {
  const risk = total(list.map((r) => score(r)));
  const cost = list.length * params.cost;
  const saved = (risk * params.save) / 100;
  const gross = saved * params.value;
  return {
    risk,
    cost,
    saved,
    gross,
    net: gross - cost,
    roi: cost ? (gross - cost) / cost : null,
    breakEven: risk * params.value ? cost / (risk * params.value) : null,
  };
}
function planResults() {
  const list = contacts();
  const x = economics(list, inputs);
  const moneyRange = bounds(
    Array.from(
      { length: data.replicates },
      (_, i) =>
        ((total(list.map((r) => r.scores[model()].boot[i])) * inputs.save) / 100) * inputs.value - x.cost,
    ),
  );
  const rates = [...new Set([0, 5, 10, 15, 20, 25, 50, 75, 100, inputs.save])].sort((a, b) => a - b);
  const nets = rates.map((save) => economics(list, { ...inputs, save }).net);
  const scale = Math.max(1, ...nets.map(Math.abs));
  const scenarios = rates
    .map(
      (rate, i) =>
        `<button data-save="${rate}" class="sensitivity ${nets[i] < 0 ? "negative" : "positive"}" aria-pressed="${rate === inputs.save}"><b>${rate}%</b><span class="impactLine"><i style="width:${(50 * Math.abs(nets[i])) / scale}%"></i></span><span>${money(nets[i])}</span></button>`,
    )
    .join("");
  return `<section class="executiveStats">
 ${stat("Outreach cost", money(x.cost), list.length + " selected", "users")}
 ${stat("Expected saves", x.saved.toFixed(2), x.risk.toFixed(2) + " expected cancellations", "target")}
 ${stat("Net value", money(x.net), money(x.gross) + " gross value", "activity")}
 ${stat("Modeled ROI", x.roi === null ? "—" : pct(x.roi), x.roi === null ? "Zero outreach cost" : "Net value ÷ cost", "chart-column")}
 </section><div class="split"><section class="card panel">
 <h2>Net value by assumed save rate</h2><p>Select a rate to update the plan. The center line marks break-even.</p>
 <div class="sensitivityChart">${scenarios}</div></section>
 <div class="stack"><section class="card panel"><h2>Break-even save rate</h2>
 <strong class="big">${x.cost === 0 ? "0%" : x.breakEven === null ? "Unreachable" : pct(x.breakEven)}</strong>
 <p>${x.cost === 0 ? "Outreach is free in this scenario. ROI is undefined." : x.breakEven === null || x.breakEven > 1 ? "Even preventing all expected cancellations would not cover these costs." : "Share of expected cancellations that must be prevented to cover outreach costs."}</p>
 <div class="baseline">${moneyRange.map(money).join(" to ")}</div><p>Middle 80% of net values across refits, holding contacts and business assumptions fixed. Actual outreach effectiveness is unknown.</p></section>
 <section class="card panel"><h2>Proposed contact mix</h2><p>${list.length} of ${limit()} requested slots filled</p>
 ${names.map((name, i) => `<div class="line mixRow">${name} risk <b>${list.filter((r) => tier(score(r)) === i).length}</b></div>`).join("")}
 <button class="textAction" data-open="segments">Inspect contacts ${icon("arrow-right")}</button></section></div></div>`;
}
function plan() {
  return `<section class="card panel"><div class="line"><h2>Planning assumptions</h2><button class="textAction" data-reset="finance">${icon("rotate-ccw")} Reset</button></div>
 <p>Illustrative inputs. No outreach experiment has measured the save rate.</p>
 <div class="assumptions">${assumptions
   .map(
     ([k, name, max, step]) =>
       `<div><label for="${k}">${name}</label><output for="${k}" id="out-${k}">${inputs[k]}</output><input id="${k}" data-money="${k}" type="range" min="0" max="${max}" step="${step}" value="${inputs[k]}" style="--position:${(100 * inputs[k]) / max}%"/></div>`,
   )
   .join("")}</div></section>
 <div id="profit">${planResults()}</div>`;
}
function download() {
  const fields = [
    "snapshot_date",
    "model_version",
    "model",
    "subscriber_id",
    "rank",
    "risk",
    "bootstrap_p10",
    "bootstrap_p90",
    "contact_budget",
    "refit_selection_share",
    "tier",
    "proposed_action",
    "cost_gbp",
    "contribution_gbp",
    "assumed_save_pct",
    "expected_net_gbp",
  ];
  const table = contacts().map((r) => [
    $("date").value,
    data.version,
    model(),
    r.id,
    rank(r),
    score(r),
    ...band(r),
    limit(),
    rankStability(r),
    names[tier(score(r))],
    suggestion(r)[0],
    inputs.cost,
    inputs.value,
    inputs.save,
    economics([r], inputs).net.toFixed(6),
  ]);
  const file = new Blob([[fields, ...table].map((r) => r.join(",")).join("\r\n")], { type: "text/csv" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = `pennant-plan-${$("date").value}-${model()}-${table.length}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
function resetEdits() {
  edits = person.counts.slice(-2);
}
function sortRows(id) {
  rows = [...data.weeks[$("date").value]].sort((a, b) => score(b) - score(a) || a.id - b.id);
  indexRefits();
  const next = rows.find((r) => r.id === id) ?? rows[0];
  $("notice").hidden = true;
  if (id && id !== next.id && ["explain", "simulate"].includes(tab)) {
    $("notice").textContent =
      `Subscriber ${id} has no ranking on this Friday. Showing subscriber ${next.id} at rank 1.`;
    $("notice").hidden = false;
  }
  if (person !== next) resetFor(next);
  $("person").innerHTML = rows
    .map((r, i) => `<option value="${r.id}">#${i + 1} · Subscriber ${r.id}</option>`)
    .join("");
  $("person").value = person.id;
}
function resetFor(row) {
  person = row;
  focusField = null;
  resetEdits();
}
function draw() {
  $("amount").textContent = limit();
  $("capacity").style.setProperty("--position", ((limit() - 1) * 100) / 99 + "%");
  $("personLabel").hidden = tab === "segments" || tab === "plan";
  $("crumb").textContent = document.querySelector(`[data-page="${tab}"]`).textContent;
  document.querySelector("h1").textContent = pages[tab][0];
  $("description").textContent = pages[tab][1];
  for (const btn of document.querySelectorAll("[data-page]"))
    btn.setAttribute("aria-pressed", btn.dataset.page === tab);
  $("analysis").innerHTML = { explain, simulate, segments: segmentsView, plan }[tab]();
  $("status").textContent = `${pages[tab][0]} · ${labels[model()]} · ${contacts().length} contacts`;
  syncLocation();
}
function syncLocation() {
  const params = new URLSearchParams({
    date: $("date").value,
    id: person.id,
    model: model(),
    budget: limit(),
  });
  if (document.body.classList.contains("dark")) params.set("theme", "dark");
  for (const key of Object.keys(inputs)) {
    if (inputs[key] !== defaults[key]) params.set(key, inputs[key]);
  }
  if (tab === "simulate") params.set("edit", edits.join(","));
  if (tab === "segments") params.set("tier", segment);
  if (tab === "explain") params.set("scope", scope);
  const url = "?" + params + "#" + tab;
  if (location.search + location.hash !== url) history.replaceState(null, "", url);
}
function openPage(name) {
  $("notice").hidden = true;
  tab = name;
  draw();
  window.scrollTo(0, 0);
  document.querySelector("h1").focus({ preventScroll: true });
}
function refreshMoney() {
  for (const k of Object.keys(inputs)) {
    $("out-" + k).textContent = inputs[k];
    $(k).value = inputs[k];
    $(k).style.setProperty("--position", (100 * inputs[k]) / Number($(k).max) + "%");
  }
  $("profit").innerHTML = planResults();
  syncLocation();
  $("status").textContent = "Estimated net value " + money(economics(contacts(), inputs).net);
}
function act(event) {
  const btn = event.target.closest("button");
  if (!btn) return;
  const {
    member,
    method,
    open,
    feature,
    expand,
    scope: selection,
    pair,
    reset,
    tier: chosen,
    save,
  } = btn.dataset;
  if (member) {
    resetFor(rows.find((r) => r.id === Number(member)));
    $("person").value = member;
    scope = "local";
    openPage("explain");
    return;
  }
  if (open) {
    openPage(open);
    return;
  }
  if (method) {
    $("model").value = method;
    sortRows(person.id);
  }
  if (selection) {
    scope = selection;
    focusField = null;
  }
  if (feature) focusField = feature;
  if (expand) expanded = !expanded;
  if (pair !== undefined) edits = [Math.floor(+pair / (data.maximum + 1)), +pair % (data.maximum + 1)];
  if (chosen !== undefined) segment = chosen;
  if (reset === "scenario") resetEdits();
  if (reset === "finance") inputs = { ...defaults };
  if (save !== undefined) inputs.save = +save;
  if (save !== undefined || reset === "finance") refreshMoney();
  else draw();
  const key = Object.keys(btn.dataset)[0];
  document.querySelector(`[data-${key}="${btn.dataset[key]}"]`)?.focus({ preventScroll: true });
}
async function init() {
  for (const mark of document.querySelectorAll("[data-icon]")) mark.outerHTML = icon(mark.dataset.icon);
  $("guide").onclick = () => $("methods").showModal();
  $("close").onclick = () => $("methods").close();
  window.addEventListener("pennant-theme", () => { if (person) syncLocation(); });
  try {
    const response = await fetch("/api/strategy");
    if (!response.ok) throw Error();
    data = await response.json();
    $("date").innerHTML = Object.keys(data.weeks)
      .map((d) => `<option value="${d}">${dateText(d)}</option>`)
      .join("");
    if (Object.hasOwn(data.weeks, settings.get("date"))) $("date").value = settings.get("date");
    $("model").innerHTML = Object.keys(data.methods)
      .map((m) => `<option value="${m}">${labels[m]}</option>`)
      .join("");
    $("model").value = Object.hasOwn(data.methods, settings.get("model"))
      ? settings.get("model")
      : data.default;
    const requested = Number(settings.get("budget"));
    const capacity = $("capacity");
    capacity.value =
      Number.isInteger(requested) && requested >= +capacity.min && requested <= +capacity.max
        ? requested
        : 25;
    if (Object.hasOwn(pages, location.hash.slice(1))) tab = location.hash.slice(1);
    sortRows(Number(settings.get("id")));
    for (const [key, , maximum, step] of assumptions) {
      const v = Number(settings.get(key));
      if (settings.get(key) && v >= 0 && v <= maximum && Number.isInteger(v / step)) inputs[key] = v;
    }
    if (
      tab === "simulate" &&
      Number(settings.get("id")) === person.id &&
      settings.get("date") === $("date").value &&
      /^\d,\d$/.test(settings.get("edit"))
    ) {
      const pair = settings.get("edit").split(",").map(Number);
      if (pair.every((v) => v <= data.maximum)) edits = pair;
    }
    if (["0", "1", "2"].includes(settings.get("tier"))) segment = settings.get("tier");
    if (settings.get("scope") === "global") scope = "global";
    $("version").textContent = "Model " + data.version;
    $("shapNote").textContent =
      `Estimated probability contributions use the ${data.reference} training rows. For each one we replace features with the subscriber’s inputs in a random order and its reverse, then average their incremental effects.`;
    $("bootNote").textContent =
      `The range spans the 10th to 90th percentiles across ${data.replicates} refits. Each resamples training subscribers with replacement and keeps their weeks together. Model settings stay fixed. The refit list percentage tells how often that subscriber ranked inside the chosen budget. Neither measure guarantees a correct prediction.`;
    draw();
  } catch {
    $("loading").innerHTML =
      '<h2>Strategy data unavailable</h2><p>Run build_strategy.py for the current Phase 11 release, then retry.</p><button id="retry" class="primary">Retry</button>';
    $("retry").onclick = () => location.reload();
    return;
  }
  $("workspace").hidden = false;
  $("loading").hidden = true;
  $("date").onchange = () => {
    sortRows(person.id);
    draw();
  };
  $("model").onchange = () => {
    sortRows(person.id);
    draw();
  };
  $("person").onchange = () => {
    $("notice").hidden = true;
    resetFor(rows.find((r) => r.id === Number($("person").value)));
    draw();
  };
  $("capacity").oninput = draw;
  $("analysis").onclick = act;
  $("analysis").onchange = (e) => {
    if (e.target.dataset.edit === undefined) return;
    const i = e.target.dataset.edit;
    edits[+i] = Number(e.target.value);
    draw();
    document.querySelector(`[data-edit="${i}"]`).focus({ preventScroll: true });
  };
  $("analysis").oninput = (e) => {
    const key = e.target.dataset.money;
    if (key) {
      inputs[key] = Number(e.target.value);
      refreshMoney();
    }
  };
  for (const button of document.querySelectorAll("[data-page]"))
    button.onclick = () => openPage(button.dataset.page);
  window.addEventListener("hashchange", () => {
    const route = location.hash.slice(1);
    openPage(Object.hasOwn(pages, route) ? route : "explain");
  });
  $("download").onclick = download;
}
init();
