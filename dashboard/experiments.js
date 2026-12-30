const $ = (id) => document.getElementById(id);
const icon = (name) =>
  `<svg class="icon" aria-hidden="true"><use href="icons.svg?v=10#${name}"></use></svg>`;
const T = TrialMath;
const pct = (x) => (x == null ? "—" : (100 * x).toFixed(1) + "%");
const points = (x) => (x > 0 ? "+" : "") + (100 * x).toFixed(2) + " pp";
const money = (x) =>
  x.toLocaleString("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 2 });
const integer = (x) => x.toLocaleString("en-GB");
const pText = (x) => (x === null ? "Insufficient sample" : x < 0.001 ? "<0.001" : x.toFixed(3));
const f = (x) => Number(x.toFixed(1)).toLocaleString("en-GB");
const pages = {
  campaigns: ["Campaign performance", "Compare randomized outreach with a no-contact control."],
  uplift: ["Uplift analysis", "Explore who the models expect to benefit from a campaign."],
  optimize: ["Strategy optimizer", "Compare targeting decisions at the same contact limit."],
  design: ["Design a retention test", "Assign a replay cohort and track imported 30-day outcomes."],
};
let data,
  cohorts,
  tab,
  plan = null,
  downloadRows = [],
  costs = [0, 3, 1.5],
  value = 120;
const activeArm = () => +$("arm").value;
const accountName = document.body.dataset.account;
const storageKey = "pennant.experiment.v1" + (accountName ? "." + accountName : "");
let savedState = null,
  blocked = false;
const stat = (label, v, detail, glyph) =>
  `<div class="card stat"><div class="line">${label}${icon(glyph)}</div><strong>${v}</strong><small>${detail}</small></div>`;
const stats = (...cards) =>
  `<section class="executiveStats" aria-live="polite">${cards.join("")}</section>`;
const panel = (title, sub, body, cls = "") =>
  `<section class="card panel ${cls}"><h2>${title}</h2><p>${sub}</p>${body}</section>`;
const table = (head, rows, highlight = -1) =>
  `<div class="scroll" tabindex="0"><table><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((cells, i) => `<tr class="${highlight === i ? "active" : ""}">${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const dot = (a) => `<i class="dot arm${a}"></i>`;
function curve(groups, day, arm) {
  const min = Math.max(0, Math.floor(Math.min(...groups.map((g) => g.rate)) * 10 - 0.01) / 10);
  const x = (i) => (i * 100) / 30,
    y = (v) => ((1 - v) * 100) / (1 - min);
  const paths = [...groups.filter((g) => g.arm !== arm), groups[arm]]
    .map((g) => {
      const d = g.history
        .slice(0, day + 1)
        .map((v, i) => `${i ? "L" : "M"}${x(i)} ${y(v)}`)
        .join("");
      return `<path class="arm${g.arm}" d="${d}" stroke="var(--series)" stroke-width="${g.arm === arm ? 3 : 2}" vector-effect="non-scaling-stroke"/>`;
    })
    .join("");
  const keys = groups
    .map((g) => `<span>${dot(g.arm)}${data.arms[g.arm]} <b>${pct(g.rate)}</b></span>`)
    .join("");
  return panel(
    "Retention over time",
    "All randomized participants · daily share still subscribed",
    `<div class="chartKeys">${keys}</div><div id="timeline" role="slider" tabindex="0" aria-label="Follow-up day" aria-valuemin="0" aria-valuemax="30" aria-valuenow="${day}">
 <div class="gridlines">${[0, 1, 2, 3, 4].map((i) => `<span style="bottom:${i * 25}%">${pct(min + ((1 - min) * i) / 4)}</span>`).join("")}</div>
 <svg viewBox="0 0 100 100" preserveAspectRatio="none" fill="none" aria-hidden="true">${paths}</svg>
 ${[0, 5, 10, 15, 20, 25, 30].map((i) => `<span class="rankTick" style="left:${x(i)}%">${i}</span>`).join("")}
 <div class="marker" style="left:${x(day)}%">${groups.map((g) => `<i class="arm${g.arm}" style="top:${y(g.rate)}%"></i>`).join("")}</div>
 <div id="hover" hidden></div></div>
 <div class="plotHint">${icon("crosshair")} Click or use arrow keys to review a day</div>`,
  );
}
function bindTimeline(groups, day) {
  const chart = $("timeline");
  const pick = (e) =>
    Math.min(
      30,
      Math.max(
        0,
        Math.round(((e.clientX - chart.getBoundingClientRect().left) * 30) / chart.clientWidth),
      ),
    );
  chart.onpointermove = (e) => {
    const i = pick(e),
      tip = $("hover");
    tip.hidden = false;
    tip.innerHTML =
      `<b>Day ${i}</b>` +
      (i > day
        ? " · Select to advance"
        : groups
            .map((g) => `<div class="line">${data.arms[g.arm]}<b>${pct(g.history[i])}</b></div>`)
            .join(""));
    tip.style.left =
      Math.max(
        -25,
        Math.min(
          chart.clientWidth - tip.offsetWidth + 10,
          (i * chart.clientWidth) / 30 - tip.offsetWidth / 2,
        ),
      ) + "px";
  };
  chart.onpointerleave = () => ($("hover").hidden = true);
  chart.onclick = (e) => {
    $("day").value = pick(e);
    render();
  };
  chart.onkeydown = (e) => {
    const i = {
      ArrowRight: day + 1,
      ArrowUp: day + 1,
      ArrowLeft: day - 1,
      ArrowDown: day - 1,
      Home: 0,
      End: 30,
    }[e.key];
    if (i === undefined) return;
    e.preventDefault();
    $("day").value = i;
    render();
    $("timeline").focus({ preventScroll: true });
  };
}
function evidence(rows) {
  const extent = Math.max(0.08, ...rows.flatMap((r) => [Math.abs(r.test.low), Math.abs(r.test.high)]));
  const pos = (v) => 50 + (50 * v) / extent;
  return `<div class="evidence">${rows
    .map(
      ({ name, test: t, arm }) => `<div class="estimate arm${arm}">
  <div class="line"><b>${name}</b><strong>${points(t.diff)}</strong></div>
  <div class="whisker"><i style="left:${pos(t.low)}%;width:${pos(t.high) - pos(t.low)}%"></i><b style="left:${pos(t.diff)}%"></b></div>
  <small>${points(t.low)} to ${points(t.high)}</small>
  <div class="line"><span class="tag ${t.clear ? (t.diff > 0 ? "win" : "loss") : ""}">${t.clear ? (t.diff > 0 ? "Clear increase" : "Clear decrease") : "Inconclusive"}</span><small>${t.small ? "Small sample" : "p " + pText(t.pvalue)}</small></div>
 </div>`,
    )
    .join("")}</div>`;
}
function campaigns() {
  const day = +$("day").value,
    arm = activeArm(),
    groups = T.summarize(data.rows, day),
    a = groups[arm],
    c = groups[0];
  const delta = a.rate - c.rate,
    complete = day === 30;
  const kpis = stats(
    stat(
      "Campaign retention",
      pct(a.rate),
      integer(a.kept) + " of " + integer(a.n) + " retained",
      "users",
    ),
    stat(
      "Control retention",
      pct(c.rate),
      integer(c.kept) + " of " + integer(c.n) + " retained",
      "layers",
    ),
    stat("Retention lift", points(delta), "Day " + day + " · absolute difference", "activity"),
    stat(
      "Incremental saves",
      f(a.n * delta),
      complete ? "Estimated at day 30" : "Interim estimate",
      "user-check",
    ),
  );
  const proof = complete
    ? panel(
        "Evidence at 30 days",
        "95% family confidence · adjusted p-values",
        evidence(groups.slice(1).map((g) => ({ ...g, name: data.arms[g.arm] }))) +
          '<p class="muted">Center line marks zero lift. Both campaigns share the same control.</p>',
      )
    : panel(
        "Follow-up in progress",
        "Day " + day + " of 30",
        `<div class="pending">${icon("history")}<h3>${30 - day} days remaining</h3><p>Interim counts are descriptive. Significance tests appear at the planned endpoint.</p><button id="finish" class="textAction">Go to day 30 ${icon("arrow-right")}</button></div>`,
      );
  const head = [
    "Group",
    "Assigned",
    "Retained",
    "Retention",
    "Lift",
    "Est. saves",
    "Revenue",
    "Spend",
    "Net value",
    "ROI",
  ];
  const cells = groups.map((g) => {
    const d = g.rate - c.rate,
      n = g.n * d,
      cost = g.n * costs[g.arm],
      gross = n * value;
    return [
      dot(g.arm) + data.arms[g.arm],
      integer(g.n),
      integer(g.kept),
      pct(g.rate),
      ...(g.arm
        ? [
            points(d),
            f(n),
            money(gross),
            money(cost),
            money(gross - cost),
            pct(cost ? (gross - cost) / cost : null),
          ]
        : Array(6).fill("—")),
    ];
  });
  const budget = a.n * costs[arm],
    gain = a.n * delta * value - budget;
  const note = complete
    ? `${data.arms[arm]} · ${money(gain)} estimated net value. Holding unit costs and revenue fixed, the lift interval implies ${money(a.test.low * a.n * value - budget)} to ${money(a.test.high * a.n * value - budget)}.`
    : "Values before day 30 use the current retention difference and are provisional.";
  const finances = panel(
    "Campaign economics",
    "Incremental revenue and net value against control. Unit assumptions are editable above.",
    table(head, cells, arm) + `<p class="fieldHint">${note}</p>`,
  );
  const risk = panel(
    "Allocation check",
    "Pre-contact churn risk is measured before assignment.",
    table(
      ["Arm", "Participants", "Share", "Mean risk", "Cancelled by day " + day],
      groups.map((g) => [
        data.arms[g.arm],
        integer(g.n),
        pct(g.n / data.rows.length),
        pct(g.risk),
        integer(g.n - g.kept),
      ]),
      arm,
    ),
  );
  downloadRows = [
    [
      "source",
      "synthetic_id",
      "assignment",
      "pre_contact_risk",
      "followup_day",
      "retained_at_day",
      "unit_cost_gbp",
      "revenue_per_save_gbp",
    ],
    ...data.rows.map((r) => [
      "synthetic",
      r.id,
      data.arms[r.arm],
      r.risk,
      day,
      Number(!r.day || r.day > day),
      costs[r.arm],
      value,
    ]),
  ];
  $("results").innerHTML =
    kpis + `<div class="split">${curve(groups, day, arm)}${proof}</div>` + finances + risk;
  bindTimeline(groups, day);
  if ($("finish"))
    $("finish").onclick = () => {
      $("day").value = 30;
      render();
      $("day").focus();
    };
}

function uplift() {
  const a = activeArm(),
    ordered = T.rank(data.rows, (r) => T.lift(r, a)),
    n = +$("bins").value,
    size = ordered.length / n;
  const bins = Array.from({ length: n }, (_, i) => {
    const group = ordered.slice(i * size, (i + 1) * size);
    const g = T.summarize(group, 30),
      t = g[a],
      c = g[0];
    return {
      name: `${(i * 100) / n}–${((i + 1) * 100) / n}%`,
      pred: T.mean(group.map((r) => T.lift(r, a))),
      actual: t.rate - c.rate,
      t,
      c,
    };
  });
  const scale = Math.max(0.01, ...bins.flatMap((g) => [Math.abs(g.pred), Math.abs(g.actual)]));
  function bar(v, cls) {
    return `<span class="miniTrack"><i class="${cls}" style="left:${50 + (Math.min(0, v) * 50) / scale}%;width:${(Math.abs(v) * 50) / scale}%"></i></span>`;
  }
  const positive = ordered.filter((r) => T.lift(r, a) > 0).length;
  const chart = panel(
    "Predicted vs. observed lift",
    "Participants ranked by predicted benefit, highest first. Center line marks zero.",
    `<div class="chartKeys"><span>${dot(1)}Predicted</span><span>${dot(2)}Observed</span></div>
 ${bins.map((b) => `<div class="pairRow"><b>${b.name}</b><div>${bar(b.pred, "arm1")}${bar(b.actual, "arm2")}</div><small>${points(b.pred)}<br>${points(b.actual)}</small></div>`).join("")}`,
  );
  const about = panel(
    "How targeting works",
    "A separate retention model is trained for each assigned arm.",
    `<div class="calculation">
 <div class="line">${data.arms[a]}<b>${pct(T.mean(ordered.map((r) => r.p[a])))}</b></div>
 <div class="line">No contact<b>${pct(T.mean(ordered.map((r) => r.p[0])))}</b></div>
 <div class="line">Mean predicted gain<b>${points(T.mean(ordered.map((r) => T.lift(r, a))))}</b></div></div>
 <p>These are model averages on the evaluation group. A high churn score alone does not establish that outreach will help.</p>
 <button class="textAction" data-go="optimize">Compare targeting strategies ${icon("arrow-right")}</button>`,
  );
  const counts = panel(
    "Randomized group checks",
    "Observed differences use the assigned campaign and control within each band. The other treatment is excluded from this comparison.",
    table(
      ["Uplift rank", "Band size", "Treatment retained", "Control retained", "Predicted", "Observed"],
      bins.map((b) => [
        b.name,
        integer(size),
        b.t.kept + " / " + b.t.n,
        b.c.kept + " / " + b.c.n,
        points(b.pred),
        points(b.actual),
      ]),
    ) +
      '<p class="fieldHint">These exploratory groups are sensitive to sampling noise. The day-30 significance tests apply only to the two full-arm comparisons.</p>',
  );
  $("results").innerHTML =
    stats(
      stat("Training cohort", integer(data.train_n), "Distinct synthetic participants", "layers"),
      stat(
        "Predicted benefit",
        pct(positive / ordered.length),
        integer(positive) + " positive estimates",
        "target",
      ),
      stat("Top band lift", points(bins[0].actual), integer(size) + " in the highest band", "activity"),
      stat(
        "Bottom band lift",
        points(bins.at(-1).actual),
        integer(size) + " in the lowest band",
        "chart-column",
      ),
    ) +
    `<div class="split">${chart}${about}</div>` +
    counts;
  downloadRows = [
    [
      "source",
      "synthetic_id",
      "assignment",
      "retained_day_30",
      "risk",
      "predicted_control",
      "predicted_campaign",
      "campaign",
      "predicted_uplift",
    ],
    ...ordered.map((r) => [
      "synthetic",
      r.id,
      data.arms[r.arm],
      Number(!r.day),
      r.risk,
      r.p[0],
      r.p[a],
      data.arms[a],
      T.lift(r, a),
    ]),
  ];
}

function optimize() {
  const cap = +$("cap").value,
    arm = activeArm();
  const strategies = T.policies(data.rows, arm, cap, value, costs),
    best = strategies.at(-1);
  const scale = Math.max(1, ...strategies.flatMap((s) => [Math.abs(s.net), Math.abs(s.estimatedNet)]));
  const mix = [1, 2].map((a) => best.list.filter((x) => x.arm === a).length);
  const bars = panel(
    "Net value by targeting rule",
    "The first three contact rules use " +
      data.arms[arm] +
      ". The optimizer can choose either campaign or abstain.",
    `<div class="chartKeys"><span>${dot(1)}Forecast</span><span>${dot(2)}Trial estimate</span></div>
 ${strategies
   .map(
     (
       s,
     ) => `<div class="policyRow"><div class="line"><b>${s.name}</b><small>${integer(s.list.length)} contacts</small></div>
 ${[s.net, s.estimatedNet].map((v, i) => `<div class="line"><span class="miniTrack"><i class="arm${i + 1}" style="left:${50 + (Math.min(0, v) * 50) / scale}%;width:${(Math.abs(v) * 50) / scale}%"></i></span><small>${money(v)}</small></div>`).join("")}</div>`,
   )
   .join("")}`,
  );
  const allocation = panel(
    "Recommended allocation",
    "Maximize predicted net value under the contact limit.",
    `<div class="allocation">
 <div class="stackBar">${[...mix, data.rows.length - best.list.length].map((n, i) => `<i class="arm${(i + 1) % 3}" style="width:${pct(n / data.rows.length)}"></i>`).join("")}</div>
 ${[1, 2, 0].map((a, i) => `<div class="line"><span>${dot(a)}${a ? data.arms[a] : "No contact"}</span><b>${integer(a ? mix[i] : data.rows.length - best.list.length)}</b></div>`).join("")}</div>
 <p class="fieldHint">${cap === 0 ? "No contact slots are available." : best.list.length === 0 ? "No treatment has a positive forecast at these costs." : `${integer(cap - best.list.length)} unused slots. Each person gets at most one campaign. A slot is used only if predicted benefit covers its cost with money left over.`}</p>
 <button class="textAction" data-go="design">Design a follow-up test ${icon("arrow-right")}</button>`,
  );
  const detail = panel(
    "Policy evaluation",
    "Forecast choices use pre-contact information only. Trial estimates use randomized assignments and observed 30-day retention with a doubly robust correction.",
    table(
      [
        "Strategy",
        "Contacts",
        "Predicted saves",
        "Trial saves",
        "Trial revenue",
        "Spend",
        "Trial net",
        "Trial ROI",
      ],
      strategies.map((s) => [
        s.name,
        integer(s.list.length),
        f(s.expected),
        f(s.measured),
        money(s.measured * value),
        money(s.cost),
        money(s.estimatedNet),
        pct(s.cost ? s.estimatedNet / s.cost : null),
      ]),
      4,
    ) +
      '<p class="fieldHint">The allocation is a simulation. Trial estimates can be noisy and differ from the forecast. Check a chosen policy on new data before using it.</p>',
  );
  $("results").innerHTML =
    stats(
      stat("Proposed contacts", integer(best.list.length), integer(cap) + " slots available", "users"),
      stat("Predicted saves", f(best.expected), "Compared with no contact", "activity"),
      stat("Campaign spend", money(best.cost), "One action per participant", "target"),
      stat("Forecast net", money(best.net), "Revenue minus outreach cost", "chart-column"),
    ) +
    `<div class="split">${bars}${allocation}</div>` +
    detail;
  const choices = new Map(best.list.map(({ row, arm }) => [row.id, arm]));
  downloadRows = [
    [
      "source",
      "synthetic_id",
      "proposed_action",
      "predicted_lift",
      "cost_gbp",
      "revenue_per_save_gbp",
      "predicted_net_gbp",
    ],
    ...data.rows.map((r) => {
      const a = choices.get(r.id) || 0;
      return [
        "synthetic",
        r.id,
        a ? data.arms[a] : "No contact",
        T.lift(r, a),
        costs[a],
        value,
        T.lift(r, a) * value - costs[a],
      ];
    }),
  ];
}

function newPlan() {
  const date = $("snapshot").value,
    seed = +$("seed").value,
    share = +$("share").value,
    arm = +$("campaign").value;
  if (!Object.hasOwn(cohorts, date) || ![1, 2].includes(arm)) throw Error("Invalid campaign or snapshot");
  const members = cohorts[date].rows;
  return {
    date,
    seed,
    share,
    arm,
    key: `P${date.replaceAll("-", "")}-${seed}-${arm}-${share}`,
    rows: T.assignment(
      members.map((r) => r.id),
      share,
      seed,
    ),
  };
}
function message(text, error = false) {
  $("message").textContent = text;
  $("message").classList.toggle("error", error);
}
function savePlan(next) {
  try {
    if (localStorage.getItem(storageKey) !== savedState) {
      restore();
      if (tab === "design") design();
      if (!blocked)
        message("Test changed in another tab. Review the updated assignments before continuing.", true);
      return false;
    }
    const encoded = next ? JSON.stringify(next) : null;
    if (next) localStorage.setItem(storageKey, encoded);
    else localStorage.removeItem(storageKey);
    savedState = encoded;
    blocked = false;
  } catch {
    message("Local storage is unavailable. Allow storage in this browser to save the test.", true);
    return false;
  }
  plan = next;
  return true;
}
function restore() {
  const fields = [
    ["date", "snapshot"],
    ["seed", "seed"],
    ["share", "share"],
    ["arm", "campaign"],
  ];
  const prior = fields.map(([, id]) => $(id).value);
  try {
    savedState = localStorage.getItem(storageKey);
    blocked = false;
    message("");
    if (savedState === null) {
      plan = null;
      return;
    }
    const stored = JSON.parse(savedState);
    for (const [key, id] of fields) $(id).value = stored[key];
    const expected = newPlan();
    if (
      !Array.isArray(stored.rows) ||
      expected.key !== stored.key ||
      expected.rows.length !== stored.rows.length ||
      expected.rows.some((r, i) => {
        const s = stored.rows[i];
        return r.id !== s.id || r.arm !== s.arm || ![null, 0, 1].includes(s.retained);
      })
    )
      throw Error();
    plan = {
      ...expected,
      rows: expected.rows.map((r, i) => ({ ...r, retained: stored.rows[i].retained })),
    };
  } catch {
    plan = null;
    blocked = true;
    fields.forEach(([, id], i) => ($(id).value = prior[i]));
    message(
      "Cannot verify saved assignments. Check browser storage and the cohort, or clear the local test to start again.",
      true,
    );
  }
}
function showPower() {
  const baseline = $("baseline"),
    lift = $("targetLift");
  const target = baseline.valueAsNumber + lift.valueAsNumber;
  if (!baseline.validity.valid || !lift.validity.valid || target >= 100) {
    $("powerLabel").textContent = "Use positive whole numbers that add up to less than 100.";
    $("armSizes").textContent = "";
    return;
  }
  const { control, treatment } = T.sampleSize(
    baseline.valueAsNumber / 100,
    target / 100,
    +$("share").value,
  );
  const available = cohorts[$("snapshot").value].rows.length;
  const needed = control + treatment;
  $("powerLabel").textContent =
    baseline.value +
    "% to " +
    target +
    "% · About " +
    integer(needed) +
    " needed · " +
    (needed > available ? integer(needed - available) + " short" : "Cohort meets target");
  $("armSizes").textContent =
    integer(control) + " control and " + integer(treatment) + " treatment for " + target + "% retention.";
}
function design() {
  $("download").disabled = !plan;
  $("designForm").hidden = Boolean(plan) || blocked;
  $("locked").hidden = !plan && !blocked;
  $("importLabel").hidden = blocked;
  $("power").hidden = blocked;
  if (!blocked) showPower();
  $("locked").querySelector("p").hidden = blocked;
  if (blocked) {
    $("planName").textContent = "Saved test unavailable";
    $("results").replaceChildren();
    return;
  }
  let current;
  try {
    current = plan || newPlan();
  } catch {
    $("results").innerHTML = panel("Check your design", "Use a whole seed between 1 and 999999.", "");
    return;
  }
  const split = ["control", "treatment"].map((key) => {
    const rows = current.rows.filter((r) => r.arm === key);
    return {
      n: rows.length,
      kept: rows.filter((r) => r.retained === 1).length,
      done: rows.filter((r) => r.retained !== null).length,
    };
  });
  const [c, t] = split,
    total = c.n + t.n,
    done = c.done + t.done;
  const complete = done === total;
  const test = complete ? T.contrast(t, c, 1) : null;
  const campaign = data.arms[current.arm];
  if (plan) $("planName").textContent = `${plan.date} · ${campaign} · ${plan.key}`;
  const card = panel(
    "30-day follow-up",
    plan
      ? "All assigned subscribers count toward the endpoint."
      : "Preview only. Lock the allocation before collecting outcomes.",
    `<div class="progress"><i style="width:${pct(done / total)}"></i></div>` +
      table(
        ["Arm", "Assigned", "Complete", "Retained"],
        split.map((g, i) => [
          i ? campaign : "Control",
          g.n,
          g.done,
          complete ? pct(g.kept / g.n) : "Pending",
        ]),
      ) +
      '<p class="fieldHint">The replay cohort is small and simulated. Do not attach the original replay churn labels as treatment outcomes.</p>',
  );
  const result = complete
    ? panel(
        "Imported outcome comparison",
        "Single two-sided comparison · 95% interval",
        evidence([{ name: campaign, arm: current.arm, test }]) +
          "<p>Interpret as an experiment only if assignments were followed and follow-up was complete.</p>",
      )
    : panel(
        "Waiting for outcomes",
        "Primary endpoint · 30-day retention",
        `<div class="pending">${icon("calendar-days")}<h3>${total - done} pending</h3><p>Incomplete rows are never treated as cancellations. The comparison appears after all outcomes are recorded.</p></div>`,
      );
  const roster = panel(
    "Assignment register",
    "One subscriber per row. Export preserves the original assignments and any completed results.",
    table(
      ["Subscriber", "Group", "Campaign", "Day 30"],
      current.rows.map((r) => [
        r.id,
        r.arm,
        r.arm === "treatment" ? campaign : "No contact",
        r.retained === null ? "Pending" : r.retained ? "Retained" : "Cancelled",
      ]),
    ),
  );
  $("results").innerHTML =
    stats(
      stat("Cohort size", total, current.date, "users"),
      stat("Control", c.n, "No contact", "layers"),
      stat("Treatment", t.n, campaign, "target"),
      stat("Follow-up", pct(done / total), done + " of " + total + " complete", "circle-check"),
    ) +
    `<div class="split">${card}${result}</div>` +
    roster;
  downloadRows = [
    T.header.split(","),
    ...current.rows.map((r) => [current.key, current.date, r.id, r.arm, r.retained ?? ""]),
  ];
}
function setUpPlanner() {
  $("snapshot").innerHTML = Object.keys(cohorts)
    .sort()
    .map((d) => `<option>${d}</option>`)
    .join("");
  restore();
  $("baseline").oninput = $("targetLift").oninput = showPower;
  $("designForm").oninput = () => {
    message("");
    design();
  };
  $("designForm").onsubmit = (e) => {
    e.preventDefault();
    if (plan || blocked) return;
    if (savePlan(newPlan())) {
      message("Allocation locked. Export the template to record follow-up.");
      design();
    }
  };
  $("clearPlan").onclick = () => $("confirm").showModal();
  $("cancel").onclick = () => $("confirm").close();
  $("erase").onclick = () => {
    $("confirm").close();
    if (savePlan(null)) {
      message("Local test cleared.");
      design();
    }
  };
  $("upload").onchange = async (e) => {
    const file = e.target.files[0],
      before = plan;
    e.target.value = "";
    if (!file || !before) return;
    try {
      if (file.size > 100000) throw Error("Choose a CSV under 100 KB.");
      const rows = T.parseOutcomes(await file.text(), before);
      if (plan !== before) return;
      if (savePlan({ ...before, rows })) {
        const count = rows.filter((r) => r.retained !== null).length;
        message(`Validated and saved. ${count} of ${rows.length} outcomes complete.`);
        // Reading a file is asynchronous. Preserve the active view and its CSV export.
        if (tab === "design") design();
      }
    } catch (error) {
      message(error.message, true);
    }
  };
  window.addEventListener("storage", (e) => {
    if (e.key === storageKey || e.key === null) {
      $("confirm").close();
      restore();
      if (tab === "design") design();
    }
  });
}
function render() {
  $("dayLabel").textContent = $("day").value + " / 30";
  $("capLabel").textContent = integer(+$("cap").value);
  for (const id of ["day", "cap"])
    $(id).style.setProperty("--position", (100 * $(id).value) / $(id).max + "%");
  $("summary").textContent = validCosts()
    ? `${money(value)} per save · ${money(costs[1])} / ${money(costs[2])} per contact`
    : "Check the amounts. Last valid settings still apply.";
  $("download").disabled = false;
  ({ campaigns, uplift, optimize, design })[tab]();
}
function navigate() {
  const route = location.hash.slice(1);
  tab = Object.hasOwn(pages, route) ? route : "campaigns";
  const [title, sub] = pages[tab];
  document.title = "Pennant · " + title;
  document.querySelector("h1").textContent = title;
  $("crumb").textContent = document.querySelector('[data-page="' + tab + '"]').textContent;
  $("subtitle").innerHTML =
    `<span class="tag">${tab === "design" ? "Local test · replay IDs" : "Simulated trial"}</span> ${sub}`;
  $("sim").hidden = tab === "design";
  $("setup").hidden = tab !== "design";
  $("dayPanel").hidden = tab !== "campaigns";
  $("capPanel").hidden = tab !== "optimize";
  $("rankPanel").hidden = tab !== "uplift";
  $("economics").hidden = tab === "uplift";
  $("download").innerHTML =
    icon("download") +
    {
      campaigns: "Export trial",
      uplift: "Export estimates",
      optimize: "Export allocation",
      design: "Export test CSV",
    }[tab];
  for (const button of document.querySelectorAll("[data-page]"))
    button.setAttribute("aria-pressed", button.dataset.page === tab);
  render();
  window.scrollTo(0, 0);
}
function validCosts() {
  return ["value", "restart", "checkin"].every((id) => $(id).validity.valid && $(id).value !== "");
}
function changeMoney() {
  const nodes = ["value", "restart", "checkin"].map($);
  if (!validCosts()) {
    $("summary").textContent = "Enter valid non-negative amounts. Last valid settings still apply.";
    return;
  }
  [value, costs[1], costs[2]] = nodes.map((el) => el.valueAsNumber);
  render();
}
function download() {
  const blob = new Blob([downloadRows.map((row) => row.join(",")).join("\r\n")], {
    type: "text/csv;charset=utf-8",
  });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = (tab === "design" ? plan.key : "pennant-simulation-" + tab) + ".csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
async function init() {
  for (const el of document.querySelectorAll("[data-icon]")) el.outerHTML = icon(el.dataset.icon);

  $("guide").onclick = () => $("methods").showModal();
  $("close").onclick = () => $("methods").close();
  try {
    [data, cohorts] = await Promise.all(
      ["/api/experiments", "/api/weeks"].map(async (path) => {
        const response = await fetch(path);
        if (!response.ok) throw Error();
        return response.json();
      }),
    );
    if (data.source !== "synthetic" || data.rows.length !== data.test_n) throw Error();
    $("version").textContent = "Risk model " + data.version + " · Synthetic trial seed " + data.test_seed;
    $("cap").max = data.test_n;
    setUpPlanner();
    navigate();
  } catch {
    $("loading").innerHTML =
      '<h2>Experiment data unavailable</h2><p>Rebuild the trial using build_experiments.py and check the local server.</p><button id="retry" class="primary">Retry</button>';
    $("retry").onclick = () => location.reload();
    return;
  }
  $("loading").hidden = true;
  $("workspace").hidden = false;
  for (const button of document.querySelectorAll("[data-page]"))
    button.onclick = () => {
      location.hash = button.dataset.page;
    };
  window.addEventListener("hashchange", navigate);
  $("results").onclick = (e) => {
    const btn = e.target.closest("[data-go]");
    if (btn) location.hash = btn.dataset.go;
  };
  for (const id of ["arm", "day", "cap", "bins"]) $(id).oninput = render;
  for (const id of ["value", "restart", "checkin"]) $(id).oninput = changeMoney;
  $("resetCosts").onclick = () => {
    $("value").value = 120;
    $("restart").value = 3;
    $("checkin").value = 1.5;
    changeMoney();
  };
  $("download").onclick = download;
}
init();
