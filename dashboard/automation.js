"use strict";
const $ = (id) => document.getElementById(id);
const num = (n) => n.toLocaleString("en-GB", { maximumFractionDigits: 0 });
const money = (n) =>
  n.toLocaleString("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 0 });
const pct = (n) => (n * 100).toFixed(1) + "%";
const points = (n) => (n * 100).toFixed(1) + " pp";
const band = (o) => money(o.lower) + " to " + money(o.upper);
const time = (n) => (n ? new Date(n * 1000).toLocaleString("en-GB") : "Awaiting worker");
const role = document.body.dataset.role,
  actor = document.body.dataset.account;
let state,
  report,
  view = "overview",
  page = 0,
  listId = 0,
  timer,
  refreshId = 0;
const labels = {
  capacity: "Contact limit",
  value: "Value per retained member (£)",
  restart: "Guided restart cost (£)",
  checkin: "Progress check-in cost (£)",
};
function el(tag, value = "", cls = "") {
  const n = document.createElement(tag);
  n.textContent = value;
  n.className = cls;
  return n;
}
function pair(label, value, cls = "") {
  const n = el("div", "", "pair " + cls);
  n.append(el("span", label), el("b", value));
  return n;
}
function button(name, fn) {
  const n = el("button", name);
  n.type = "button";
  n.onclick = fn;
  return n;
}
function line(...items) {
  const tr = el("tr");
  for (const value of items) {
    const n = el("td");
    n.append(value);
    tr.append(n);
  }
  return tr;
}
function text(id, val) {
  $(id).textContent = val;
}
function warn(e) {
  text("error", e.message);
  $("error").hidden = false;
  $("error").scrollIntoView({ block: "nearest" });
}
async function api(path = "", data) {
  const r = await fetch(
    "/api/automation" + path,
    data === undefined
      ? {}
      : { method: "POST", body: JSON.stringify(data), headers: { "Content-Type": "application/json" } },
  );
  if (!r.ok) throw Error((await r.json().catch(() => ({}))).error || "Service unavailable. Try again.");
  return r.json();
}
function busy(active) {
  $("busy").hidden = !active;
  $("app").inert = active;
  $("reset").disabled = active;
  $("edit").disabled = active || !report;
  if (active) $("error").hidden = true;
}
function show(name) {
  view = name;
  for (const b of document.querySelectorAll("[data-view]")) {
    const active = b.dataset.view === name;
    b.setAttribute("aria-pressed", active);
    $(b.dataset.view).hidden = !active;
  }
  if (name === "recommendations") members();
  if (["monitor", "approval"].includes(name)) refresh();
}
function configure() {
  $("parameters").replaceChildren(
    ...Object.entries(labels).map(([k, label]) => {
      const wrap = el("label", label),
        n = el("input");
      const [min, max] = state.bounds[k];
      Object.assign(n, { id: "v-" + k, min, max, step: 1, type: "number", required: true });
      wrap.append(n);
      return wrap;
    }),
  );
}
async function calculate(settings = {}, reset = false) {
  busy(true);
  listId++;
  refreshId++;
  try {
    const [config, r] = await Promise.all([api(), api("/report", settings)]);
    if (config.release !== r.release) throw Error("Release changed. Refresh and try again.");
    state = config;
    report = r;
    configure();
    $("group").value = "all";
    $("search").value = "";
    page = 0;
    if (reset) $("measure").value = "estimate";
    $("steps")?.replaceChildren();
    render();
    $("app").hidden = false;
    show(reset ? "overview" : view);
  } catch (e) {
    warn(e);
  } finally {
    busy(false);
  }
}
function cautions(r) {
  return r.support
    .filter((v) => v.selected && v.net.lower <= 0)
    .map(
      (v) =>
        v.name +
        " has an estimated net of " +
        money(v.net.estimate) +
        " (" +
        band(v.net) +
        "). " +
        (v.net.upper < 0 ? "The full interval is negative." : "The interval includes zero.") +
        " Test this action separately before rollout.",
    );
}
function render() {
  const r = report,
    s = r.settings,
    a = r.current;
  text(
    "assumptions",
    `${num(s.capacity)} contacts max  ·  ${money(s.value)} retained value  ·  ${money(s.restart)} restart  /  ${money(s.checkin)} check-in  ·  ${s.caution} SE penalty  ·  ${$("mode").querySelector(`[value="${s.mode}"]`).textContent}`,
  );
  $("metrics").replaceChildren(
    ...[
      ["Estimated net value", money(a.net.estimate), "95% interval " + band(a.net)],
      ["Incremental retentions", a.retained.estimate.toFixed(1), "30-day holdout estimate"],
      ["Contact spend", money(a.spend), `${num(a.contacts)} simulated contacts`],
      ["Forecast net", money(a.forecast), "Before holdout correction"],
    ].map(([title, value, detail]) => {
      const card = el("article", "", "card");
      card.append(el("span", title), el("strong", value), el("small", detail));
      return card;
    }),
  );
  $("insights").replaceChildren(
    ...r.insights.map((t) => el("p", t)),
    ...cautions(r).map((t) => el("p", t, "blocked")),
  );
  const x = a.counts[1] / 60,
    y = a.contacts / 60;
  $("ring").style.background = `conic-gradient(var(--bar) ${x}%,var(--green) ${x}% ${y}%,var(--line) ${y}%)`;
  text("ratio", pct(a.contacts / 6000));
  $("mix").replaceChildren(
    ...[1, 2, 0].map((i) => pair(i ? state.arms[i] : "No contact", num(a.counts[i]), "arm" + i)),
  );
  $("cap").value = s.capacity;
  plot();
  readout();
  evidence();
  review();
  monitor();
}
function plot() {
  const estimate = $("measure").value === "estimate",
    data = report.curve;
  const points = data.map((r) => (estimate ? r.estimate : r.forecast));
  const hi = Math.max(1, ...points, ...(estimate ? data.map((r) => r.upper) : [])),
    lo = Math.min(0, ...points, ...(estimate ? data.map((r) => r.lower) : []));
  const x = (n) => 82 + (500 * n) / 6000,
    y = (n) => 195 - (175 * (n - lo)) / (hi - lo);
  const path = (rows, key) => rows.map((r) => `${x(r.cap)},${y(r[key])}`).join(" ");
  const grid = Array.from({ length: 5 }, (_, i) => {
    const v = lo + ((hi - lo) * i) / 4;
    return `<line x1="82" x2="582" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="74" y="${y(v) + 4}" text-anchor="end">${money(v)}</text>`;
  }).join("");
  const area = estimate
    ? `<polygon points="${path(data, "upper")} ${path([...data].reverse(), "lower")}" fill="var(--pale)" opacity=".8"/>`
    : "";
  const marks = data
    .map(
      (r, i) =>
        `<circle cx="${x(r.cap)}" cy="${y(points[i])}" r="${r.cap === report.settings.capacity ? 6 : 3.5}" fill="var(--bar)" stroke="var(--card)" stroke-width="1.5"/>`,
    )
    .join("");
  const ticks = [0, 1500, 3000, 4500, 6000]
    .map((n) => `<text x="${x(n)}" y="220" text-anchor="middle">${num(n)}</text>`)
    .join("");
  $("plot").innerHTML =
    `<svg viewBox="0 0 610 233" role="img" aria-label="Net value versus no contact at different contact limits. Use the slider for exact values.">${grid}${area}<line x1="82" x2="582" y1="${y(0)}" y2="${y(0)}" stroke="#7b849e" stroke-dasharray="4 3"/><polyline points="${path(data, $("measure").value)}" fill="none" stroke="var(--bar)" stroke-width="3"/>${marks}${ticks}<line id="cursor" x1="${x(report.settings.capacity)}" x2="${x(report.settings.capacity)}" y1="10" y2="195" stroke="var(--muted)" stroke-dasharray="3 4"/></svg>`;
  text(
    "legend",
    estimate
      ? "Shaded band shows the approximate 95% interval versus no contact."
      : "Net forecast before holdout correction, after contact costs.",
  );
}
function readout() {
  const cap = Number($("cap").value);
  text("capLabel", num(cap));
  const r = report.curve.find((r) => r.cap === cap);
  const pos = 82 + (500 * cap) / 6000;
  for (const k of ["x1", "x2"]) $("cursor").setAttribute(k, pos);
  text(
    "readout",
    r
      ? `${num(r.contacts)} contacts  ·  ${money(r[$("measure").value])} net` +
          ($("measure").value === "estimate" ? `  ·  ${band(r)}` : "")
      : "Apply this limit to calculate an exact estimate.",
  );
  $("applyCap").disabled = cap === report.settings.capacity;
}
$("plot").onclick = (e) => {
  const b = $("plot").getBoundingClientRect(),
    v = (((e.clientX - b.left) * 610) / b.width - 82) * 12;
  $("cap").value = report.curve.reduce((p, r) => (Math.abs(v - r.cap) < Math.abs(v - p) ? r.cap : p), 0);
  readout();
};
function evidence() {
  const r = report;
  $("comparison").replaceChildren(
    ...[r.current, r.reference].map((v, i) =>
      line(
        i ? "Risk first" : "Personalized",
        num(v.contacts),
        money(v.spend),
        money(v.forecast),
        money(v.net.estimate),
        band(v.net),
      ),
    ),
  );
  text(
    "paired",
    `Paired difference in net value · ${money(r.difference.estimate)} (${band(r.difference)}). ${r.insights[2]}`,
  );
  $("support").replaceChildren(
    ...r.support.map((v) =>
      line(
        v.name,
        num(v.selected),
        num(v.matched),
        num(v.controls),
        money(v.net.estimate),
        v.selected ? band(v.net) : "—",
      ),
    ),
  );
  $("stages").replaceChildren(
    ...r.stages.map((v) =>
      line(
        num(v.size),
        v.changed === null ? "—" : num(v.changed),
        num(v.contacts),
        money(v.net.estimate),
        band(v.net),
      ),
    ),
  );
  $("arms").replaceChildren(
    ...r.trial.map((v, i) =>
      line(
        v.name,
        num(v.n),
        pct(v.rate),
        i ? points(v.lift) : "Reference",
        i ? points(v.lower) + " to " + points(v.upper) : "—",
        v.brier.toFixed(4),
      ),
    ),
  );
}
async function members() {
  const seq = ++listId;
  const search = $("search").value.trim();
  $("rows").replaceChildren();
  text("detail", "Retrieving decisions…");
  $("prev").disabled = $("next").disabled = true;
  try {
    const data = await api("/choices", { settings: report.settings, page, search, group: $("group").value });
    if (seq !== listId) return;
    if (data.id !== report.id) throw Error("Release changed. Refresh the analysis.");
    $("prev").disabled = page === 0;
    $("next").disabled = (page + 1) * 10 >= data.total;
    text(
      "total",
      data.total ? `${1 + page * 10}–${page * 10 + data.rows.length} of ${num(data.total)}` : "No matches",
    );
    const inspect = (r) => {
      for (const b of $("rows").querySelectorAll("button"))
        b.setAttribute("aria-pressed", String(b.textContent === r.id));
      const action = r.action ? state.arms[r.action] : "No contact",
        s = report.settings;
      const d = $("detail"),
        [, tenure, recent, previous] = r.features;
      d.replaceChildren(
        el("div", r.id, "eyebrow"),
        el("h2", action),
        el("p", r.reason),
        pair("Tenure", tenure + " days"),
        pair("Workouts · last 14 days", recent),
        pair("Previous 14 days", previous),
        el("h3", "Estimated retention"),
      );
      for (const [i, p] of r.probabilities.entries()) {
        const div = pair(state.arms[i], pct(p));
        const bar = el("div", "", "bar"),
          fill = el("i");
        fill.style.width = pct(p);
        bar.append(fill);
        d.append(div, bar);
      }
      const a = r.preferred;
      d.append(
        el("h3", `Best option · ${state.arms[a]}`),
        pair("Predicted uplift", points(r.probabilities[a] - r.probabilities[0])),
        pair("Penalty", points(s.caution * r.se[a - 1])),
        pair("Adjusted net", "£" + r.score.toFixed(2)),
        el(
          "p",
          `${r.driver} ${r.contribution > 0 ? "raises" : "lowers"} the modeled log-odds contrast most relative to average training features. Individual treatment effects remain uncertain.`,
        ),
      );
      d.append(
        el("h3", "Decision history by training size"),
        ...r.history.map((choice, i) =>
          pair(num(report.stages[i].size) + " records", choice ? state.arms[choice] : "No contact"),
        ),
      );
    };
    $("rows").replaceChildren(
      ...data.rows.map((r) =>
        line(
          button(r.id, () => inspect(r)),
          pct(r.risk),
          r.action ? state.arms[r.action] : "No contact",
          "£" + r.score.toFixed(2),
        ),
      ),
    );
    if (data.rows.length) inspect(data.rows[0]);
    else text("detail", "No matching members. Try another ID or filter.");
  } catch (e) {
    if (seq === listId) {
      text("detail", e.message);
      text("total", "Unavailable");
    }
  }
}

const titles = {
  submit: "Submitted",
  approve: "Approved",
  reject: "Rejected",
  pause: "Paused",
  resume: "Resumed",
  retire: "Retired",
  withdraw: "Withdrawn",
};
function review() {
  $("workflow").inert = false;
  const last = state.history[0],
    a = report.current,
    same = last?.policy === report.id;
  const pending = last?.action === "submit",
    active = ["approve", "resume"].includes(last?.action),
    paused = last?.action === "pause";
  text("policyId", "Scenario " + report.id);
  const approved = !report.blocks.length;
  $("evidence").replaceChildren(
    pair("Net estimate", money(a.net.estimate)),
    pair("Matched actions", num(a.matched)),
    pair("Matched controls", num(a.controls)),
    el(
      "p",
      approved ? "Evidence checks passed for simulation." : report.blocks.join(" "),
      approved ? "pass" : "blocked",
    ),
  );
  $("evidence").append(...cautions(report).map((t) => el("p", t, "blocked")));
  if ($("rehearse")) $("rehearse").disabled = !approved;
  const panel = $("workflow");
  panel.replaceChildren(el("h3", last ? "Latest decision · " + titles[last.action] : "No active proposal"));
  $("history").replaceChildren(
    ...state.history.map((row) => {
      const d = el("article");
      d.append(
        el("b", titles[row.action] + " · " + row.actor),
        el("small", time(row.recorded)),
        el("p", row.note),
        button("Load " + row.policy.slice(0, 8), () => calculate(row.settings)),
      );
      return d;
    }),
  );
  if (!last) text("history", "No recorded decisions yet.");
  if ((pending || active || paused) && !same) {
    panel.append(
      el("p", "Load the current proposal to manage it."),
      button("Load current proposal", () => calculate(last.settings)),
    );
    return;
  }
  const actions = [];
  if (pending) {
    if (actor === last.actor) {
      panel.append(el("p", "Waiting for another operator. The submitter can withdraw this proposal."));
      actions.push("withdraw");
    } else if (role === "operator") actions.push("approve", "reject");
  } else if (active || paused) {
    if (role === "operator") {
      if (active) {
        const link = el("a", "Export simulated queue ↓");
        link.href = "/api/automation/queue/" + report.id;
        panel.append(link);
      }
      actions.push(paused ? "resume" : "pause", "retire");
    }
  } else if (approved && role !== "viewer") actions.push("submit");
  if (role === "viewer") panel.append(el("p", "Read-only access."));
  if (actions.length) {
    const label = el("label", "Decision reason · visible to all users"),
      note = el("textarea");
    note.id = "note";
    note.maxLength = 300;
    note.minLength = 5;
    label.append(note);
    const controls = el("div", "", "actions");
    for (const a of actions)
      controls.append(button(a[0].toUpperCase() + a.slice(1), () => transition(a, note.value)));
    panel.append(label, controls);
  }
}
async function transition(action, note) {
  if (note.trim().length < 5) {
    warn(Error("Enter a reason of at least five characters."));
    return;
  }
  if (!confirm(`${action.toUpperCase()} simulation ${report.id}? This decision will be recorded.`)) return;
  busy(true);
  refreshId++;
  try {
    await api("/transition", { settings: report.settings, id: report.id, seq: state.seq, action, note });
    await refresh();
  } catch (e) {
    warn(e);
    await refresh();
  } finally {
    busy(false);
  }
}
$("rehearse")?.addEventListener("click", async () => {
  busy(true);
  text("steps", "Running isolated workflow…");
  try {
    const data = await api("/rehearsal", report.settings);
    $("steps").replaceChildren(
      ...data.steps.map((row) => pair(titles[row.action], num(row.available) + " available")),
      el("p", "Completed in isolation. Saved history is unchanged."),
    );
  } catch (e) {
    text("steps", e.message);
  } finally {
    busy(false);
  }
});
function monitor() {
  const m = state.monitor;
  $("gates").replaceChildren(
    el("h3", m.status),
    ...m.gates.map((g) => {
      const div = el("div"),
        bar = el("div", "", "bar"),
        fill = el("i");
      fill.style.width = pct(Math.min(1, g.actual / g.need));
      bar.append(fill);
      div.append(pair(g.name, num(g.actual) + " / " + g.need), bar);
      return div;
    }),
  );
  $("live").replaceChildren(
    pair("Serving version", m.champion),
    pair("Last worker check", time(m.heartbeat)),
    pair("Live scores", num(m.stats.scores)),
    pair("Verified outcomes", num(m.stats.labeled)),
    pair("Open incidents", m.incidents),
    pair("Shadow model", m.comparison?.version || "None"),
    ...(m.comparison
      ? [
          pair("Verified shadow outcomes", m.comparison.labeled + " / " + m.comparison.target),
          pair("Serving Brier", m.comparison.champion?.toFixed(4) ?? "Pending"),
          pair("Shadow Brier", m.comparison.challenger?.toFixed(4) ?? "Pending"),
          pair("Promotion gate", m.comparison.eligible ? "Eligible for review" : "Closed"),
        ]
      : []),
  );
}
async function refresh() {
  const seq = ++refreshId;
  $("workflow").inert = true;
  try {
    const next = await api();
    if (seq !== refreshId) return;
    if (next.release !== report.release) throw Error("Release changed. Reset before continuing.");
    const changed = state.seq !== next.seq;
    state = next;
    monitor();
    if (changed) review();
  } catch (e) {
    if (seq === refreshId) warn(e);
  } finally {
    if (seq === refreshId) $("workflow").inert = false;
  }
}
$("brief").onclick = () => {
  const r = report;
  const summary = [
    "Pennant | Simulated retention policy",
    new Date().toISOString(),
    `Scenario ${r.id} · Release ${r.release} · ${r.version}`,
    $("assumptions").textContent,
    ...r.insights,
    ...cautions(r),
    `Net estimate versus no contact · ${money(r.current.net.estimate)} (${band(r.current.net)})`,
    `Paired net versus risk first · ${money(r.difference.estimate)} (${band(r.difference)})`,
    `Guided restart ${r.current.counts[1]} · Progress check-in ${r.current.counts[2]} · No contact ${r.current.counts[0]}`,
    ...r.blocks,
    "Synthetic randomized trial. Approximate 95% intervals assume a fixed policy. Repeated exploration requires fresh validation. No real messages are sent.",
  ];
  const link = el("a");
  link.download = `policy-${r.id}.txt`;
  link.href = URL.createObjectURL(new Blob([summary.join("\n\n")], { type: "text/plain;charset=utf-8" }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 3000);
};
$("edit").onclick = () => {
  const s = report.settings;
  for (const k of Object.keys(labels)) $("v-" + k).value = s[k];
  $("mode").value = s.mode;
  $("caution").value = s.caution;
  $("drawer").showModal();
};
$("cancel").onclick = () => $("drawer").close();
$("inputs").onsubmit = (e) => {
  e.preventDefault();
  const s = { mode: $("mode").value, caution: Number($("caution").value) };
  for (const k of Object.keys(labels)) s[k] = Number($("v-" + k).value);
  $("drawer").close();
  calculate(s);
};
$("search").oninput = () => {
  page = 0;
  listId++;
  clearTimeout(timer);
  timer = setTimeout(members, 180);
};
$("group").onchange = () => {
  page = 0;
  members();
};
$("next").onclick = () => {
  page++;
  members();
};
$("prev").onclick = () => {
  page--;
  members();
};
$("cap").oninput = readout;
$("measure").onchange = () => {
  plot();
  readout();
};
$("applyCap").onclick = () => calculate({ ...report.settings, capacity: Number($("cap").value) });
$("reset").onclick = () => calculate({}, true);
for (const b of document.querySelectorAll("[data-view]")) b.onclick = () => show(b.dataset.view);
for (const b of document.querySelectorAll(".refresh")) b.onclick = refresh;
setInterval(() => {
  if (view === "monitor" && !document.hidden && !$("app").inert) refresh();
}, 15000);
calculate({}, true);
