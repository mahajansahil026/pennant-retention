"use strict";
const $ = (id) => document.getElementById(id),
  text = (id, t) => ($(id).textContent = t);
const money = (n) =>
  n.toLocaleString("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 0 });
const num = (n) => n.toLocaleString("en-GB"),
  pct = (n) => (n == null ? "—" : (n * 100).toFixed(1) + "%");
const date = (n) =>
  n
    ? new Date(n * 1000).toLocaleString("en-GB", {
        timeZone: "UTC",
        dateStyle: "medium",
        timeStyle: "short",
      }) + " UTC"
    : "—";
const op = document.body.dataset.role === "operator";
let catalog,
  data,
  s,
  sim = true,
  config = {},
  shock = false,
  chartIndex = 0,
  page = "overview",
  selected = null,
  seq = 0,
  timer;
function el(tag, value = "", cls = "") {
  const n = document.createElement(tag);
  n.textContent = value;
  n.className = cls;
  return n;
}
function button(label, fn, cls = "") {
  const b = el("button", label, cls);
  b.type = "button";
  b.onclick = fn;
  return b;
}
function pair(k, v) {
  const row = el("div", "", "pair");
  row.append(el("span", k), el("strong", v));
  return row;
}
function row(...values) {
  const tr = el("tr");
  for (const v of values) {
    const td = el("td");
    td.append(v);
    tr.append(td);
  }
  return tr;
}
function bar(name, v, total, color = "") {
  const box = el("div", "", "gauge"),
    meter = el("div", "", "meter"),
    f = el("i", "", color);
  f.style.width = pct(Math.min(1, Math.abs(v) / (total || 1)));
  meter.append(f);
  box.append(pair(name, num(v)), meter);
  return box;
}
function fail(e) {
  text("error", e.message);
  $("error").hidden = false;
  $("error").scrollIntoView({ block: "nearest" });
}
async function api(path = "", body) {
  const r = await fetch(
    "/api/command" + path,
    body === undefined
      ? {}
      : { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } },
  );
  if (!r.ok)
    throw Error((await r.json().catch(() => ({}))).error || "Service unavailable. Refresh to retry.");
  return r.json();
}
function busy(value) {
  $("busy").hidden = !value;
  $("app").inert = value;
  $("refresh").disabled = value;
  $("configure").disabled =
    value || !data || (!sim && (!op || !catalog?.source?.active || catalog.revision > 0));
  if (value) $("error").hidden = true;
}
function show(name) {
  page = name;
  for (const b of document.querySelectorAll("[data-page]")) {
    const active = b.dataset.page === name;
    $(b.dataset.page).hidden = !active;
    b.setAttribute("aria-pressed", active);
  }
}
let offset = 0;
function filters() {
  return { query: $("search").value.trim(), offset, group: $("group").value };
}
function url() {
  const { query, offset, group } = filters();
  return "?" + new URLSearchParams({ member: query, offset, group });
}
async function load(mode = sim, cfg = config, disturbance = shock) {
  clearTimeout(timer);
  const version = ++seq;
  if (mode !== sim) {
    $("group").value = "all";
    offset = 0;
  }
  if (mode !== sim || !/^E?\d{0,5}$/i.test($("search").value.trim())) $("search").value = "";
  busy(true);
  try {
    const saved = await api(mode ? "" : url());
    const r = mode ? await api("/rehearsal", { config: cfg, shock: disturbance, ...filters() }) : saved;
    if (version !== seq) return;
    catalog = saved;
    sim = mode;
    config = cfg;
    shock = disturbance;
    data = r;
    s = r.summary;
    chartIndex = s.waves.length - 1;
    render();
    $("app").hidden = false;
  } catch (e) {
    if (version === seq) fail(e);
  } finally {
    if (version === seq) busy(false);
  }
}
async function command(operation, params) {
  if (sim || !op || !catalog.source) return;
  if (!confirm(`Record ${operation} for approval ${catalog.source.approval}? No messages will be sent.`))
    return;
  clearTimeout(timer);
  seq++;
  busy(true);
  const req = {
    token: crypto.randomUUID(),
    approval: catalog.source.approval,
    policy: catalog.source.policy,
    revision: catalog.revision,
    operation,
    data: params,
  };
  try {
    try {
      await api("/change", req);
    } catch (e) {
      if (!(e instanceof TypeError)) throw e;
      await api("/change", req);
    }
    await load(false);
  } catch (e) {
    await load(false);
    fail(e);
  }
}
function render() {
  const src = catalog.source;
  $("demo").setAttribute("aria-pressed", String(sim));
  $("saved").setAttribute("aria-pressed", String(!sim));
  text("configure", sim ? "Configure run" : "Create campaign");
  text(
    "description",
    sim ? "Virtual clock · Generated consent · No outreach" : "Saved simulation · Real clock · No outreach",
  );
  const notice = $("notice");
  notice.replaceChildren();
  if (sim) {
    notice.append(
      el("span", shock ? "Wave 3 disruption enabled" : "Synthetic randomized rehearsal"),
      button(shock ? "Restore normal response" : "Simulate disruption", () => load(true, config, !shock)),
    );
  } else if (!src) {
    const link = el("a", "Open Decision studio →");
    link.href = "/automation";
    notice.append(
      el(
        "span",
        "An independent operator must approve a Decision studio policy before you can create a campaign.",
      ),
      link,
    );
  } else {
    notice.append(
      el(
        "strong",
        `Approval ${src.approval} · ${src.active ? "Active" : "Paused in Decision studio"} · Revision ${catalog.revision}`,
      ),
    );
    if (catalog.revision && op && !s.closed) {
      if (src.active && !s.paused && !s.blocked && !s.pending && s.pools.Eligible)
        notice.append(button("Assign next wave", () => command("advance", {}), "primary"));
      if (!s.blocked && (src.active || !s.paused))
        notice.append(button(s.paused ? "Resume" : "Pause", () => reason(s.paused ? "resume" : "pause")));
      notice.append(button("Manage campaign", () => show("governance")));
    }
  }
  const c = s.config;
  text(
    "scope",
    `${num(s.population)} proposed members · ${c.batch} per wave · ${c.explore}% exploration · ${money(c.budget)} budget`,
  );
  const a = s.waves.reduce((n, w) => n + w.n, 0),
    retained = s.waves.reduce((n, w) => n + w.retained, 0);
  $("cards").replaceChildren(
    ...[
      ["Estimated net", a ? money(s.net) : "—", `${s.waves.length} completed waves`],
      ["30-day retention", a ? pct(retained / a) : "—", `${num(retained)} of ${num(a)} evaluated`],
      ["Contacted", num(s.sent), `${num(s.assigned - s.sent)} assigned to control`],
      ["Simulated spend", money(s.spent), `${money(s.available)} remaining`],
    ].map(([label, value, detail]) => {
      const d = el("article", "", "card");
      d.append(el("span", label), el("strong", value), el("small", detail));
      return d;
    }),
  );
  const status =
    !sim && (!src || !catalog.revision)
      ? "Not started"
      : !sim && !src.active && !s.closed
        ? "Policy paused"
        : s.status;
  text("health", status);
  $("health").className = s.blocked ? "warn" : "ok";
  $("funnel").replaceChildren(
    bar("Permission valid now", s.permission.Granted || 0, s.population),
    bar("Assigned", s.assigned, s.population, "teal"),
    bar("Outcomes received", s.observed, s.population, "teal"),
  );
  let next;
  if (s.blocked) next = "Review the retention shortfall in Investigations.";
  else if (!sim && !catalog.revision) next = "Create a campaign after approval.";
  else if (s.pending)
    next = `${s.pending} pending. ` + (data.now >= s.due ? "Ready for feedback." : `Due ${date(s.due)}.`);
  else if (s.closed) next = "Campaign closed. No further assignments.";
  else if (!sim && !src.active) next = "Assignments are paused in Decision studio.";
  else if (s.paused) next = "Resume this campaign to allow assignments.";
  else if (s.pools.Eligible) next = `${num(s.pools.Eligible)} eligible members remain.`;
  else if (s.pools["Over budget"]) next = "No permitted action fits the remaining budget.";
  else next = "No eligible members remain.";
  text(
    "nextStep",
    next +
      (s.inactive_grants
        ? " " +
          s.inactive_grants +
          " assigned members had valid permission at assignment that has since expired or been withdrawn."
        : ""),
  );
  $("pipeline").replaceChildren(
    ...[
      ["Proposed", s.population],
      ["Eligible at assignment", s.assigned],
      ["Control", s.assigned - s.sent],
      ["Contacted", s.sent],
      ["Feedback", s.observed],
    ].map(([k, v]) => pair(k, num(v))),
  );
  text(
    "conclusion",
    `The adaptive policy allocated ${num(s.sent)} contacts and ${num(s.assigned - s.sent)} controls. ${a ? "Net estimates compare completed waves with no contact." : "Estimates unlock after the first complete wave."} ${s.blocked ? "Progression is blocked pending investigation." : ""}`,
  );
  text("explore", c.explore + "% exploration");
  $("contexts").replaceChildren(
    ...s.contexts.map((g) =>
      row(
        g.segment,
        g.arm,
        pct(g.probability),
        g.contacted,
        g.control,
        pct(g.contact_rate),
        pct(g.control_rate),
      ),
    ),
  );
  $("waves").replaceChildren(
    ...s.waves.map((w) =>
      row(
        w.number,
        w.n,
        w.sent,
        pct(w.retained / w.n),
        pct(w.expected / w.n),
        money(w.spent),
        money(w.net),
        w.review ? "Reviewed" : w.alert ? "Investigate" : w.n < 30 ? "Limited" : "Clear",
      ),
    ),
  );
  if (!a) {
    $("waves").append(row("No completed waves"));
    $("contexts").append(row("Awaiting feedback"));
  }
  $("coverage").replaceChildren(
    ...["Granted", "Expired", "Withdrawn", "Unknown"].map((k) =>
      bar(k, s.permission[k] || 0, s.population, k === "Granted" ? "teal" : ""),
    ),
  );
  $("inspect").replaceChildren(...s.waves.map((w) => new Option("Wave " + w.number, w.number - 1)));
  $("inspect").value = chartIndex;
  plot();
  members();
  investigate();
  governance();
  show(page);
}
function plot() {
  const mode = $("metric").value,
    ws = s.waves;
  $("chart").replaceChildren();
  $("waveButtons").replaceChildren();
  text("legend", "");
  text("waveReading", "");
  if (!ws.length) {
    text("chart", "No completed waves. " + $("nextStep").textContent);
    return;
  }
  const rate = mode === "retention",
    values = ws.map((w) => (rate ? w.retained / w.n : mode === "net" ? w.net : w.spent)),
    forecast = ws.map((w) => w.expected / w.n);
  const hi = rate ? 1 : Math.max(1, ...values) * 1.05,
    lo = rate
      ? Math.max(0, Math.floor((Math.min(...values, ...forecast) - 0.08) * 10) / 10)
      : Math.min(0, ...values);
  const x = (i) => (ws.length === 1 ? 344 : 86 + (i * 512) / (ws.length - 1)),
    y = (v) => 204 - (180 * (v - lo)) / (hi - lo);
  const floor = mode === "net" ? y(0) : 204;
  const zero =
    mode === "net" && lo < 0
      ? `<line x1="86" x2="598" y1="${floor}" y2="${floor}" stroke="var(--muted)" stroke-dasharray="4 3"/>`
      : "";
  const coords = (vs) => vs.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  const grid = Array.from({ length: 5 }, (_, i) => {
    const v = lo + ((hi - lo) * i) / 4;
    return `<line x1="86" x2="598" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="76" y="${y(v) + 4}" text-anchor="end">${rate ? Math.round(v * 100) + "%" : money(v)}</text>`;
  }).join("");
  const marks = values
    .map(
      (v, i) =>
        `<circle cx="${x(i)}" cy="${y(v)}" r="${i === chartIndex ? 6 : 4}" fill="${ws[i].alert ? "var(--warn)" : "var(--bar)"}" stroke="var(--card)" stroke-width="2"/>${rate ? `<circle cx="${x(i)}" cy="${y(forecast[i])}" r="3" fill="var(--green)"/>` : ""}`,
    )
    .join("");
  text("legend", rate ? "Observed retention and model forecast" : "Completed waves");
  if (rate) $("legend").replaceChildren(el("span", "Observed", "key"), el("span", "Forecast", "key green"));
  $("chart").innerHTML =
    `<svg viewBox="0 0 630 224" role="img" aria-label="Completed wave chart. Use the wave buttons for exact values."><defs><linearGradient id="area19" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#8586ff" stop-opacity=".25"/><stop offset="1" stop-color="#8586ff" stop-opacity=".01"/></linearGradient></defs>${grid}${zero}<polygon points="${x(0)},${floor} ${coords(values)} ${x(ws.length - 1)},${floor}" fill="url(#area19)"/><line x1="${x(chartIndex)}" x2="${x(chartIndex)}" y1="14" y2="204" stroke="#81859d" stroke-dasharray="4 4"/><polyline points="${coords(values)}" stroke="var(--bar)" fill="none" stroke-width="3"/>${rate ? `<polyline points="${coords(forecast)}" stroke="var(--green)" fill="none" stroke-width="2.5" stroke-dasharray="6 5"/>` : ""}${marks}</svg>`;
  $("waveButtons").append(
    ...ws.map((w, i) => {
      const b = button(`${w.number}`, () => {
        chartIndex = i;
        plot();
        $("waveButtons").children[i].focus({ preventScroll: true });
      });
      b.setAttribute("aria-label", "Wave " + w.number);
      b.setAttribute("aria-pressed", String(i === chartIndex));
      return b;
    }),
  );
  const w = ws[chartIndex];
  $("chart").onclick = (event) => {
    const svg = $("chart").querySelector("svg");
    if (!svg || !svg.contains(event.target)) return;
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse());
    const nearest = Math.round(((point.x - 86) * (ws.length - 1)) / 512);
    $("waveButtons").children[Math.max(0, Math.min(nearest, ws.length - 1))].click();
  };
  text(
    "waveReading",
    `Wave ${w.number} · ${pct(w.retained / w.n)} retained · ${pct(w.expected / w.n)} forecast · ${money(w.spent)} spent · ${money(w.net)} net`,
  );
}

$("waveButtons").onkeydown = (event) => {
  const last = s.waves.length - 1;
  const targets = { ArrowLeft: chartIndex - 1, ArrowRight: chartIndex + 1, Home: 0, End: last };
  if (!Object.hasOwn(targets, event.key)) return;
  event.preventDefault();
  $("waveButtons").children[Math.max(0, Math.min(targets[event.key], last))]?.click();
};

function field(label, id, values) {
  const wrapper = el("label", label),
    input = el(values ? "select" : "input");
  if (values) for (const [key, name] of values) input.add(new Option(name, key));
  input.id = id;
  wrapper.append(input);
  return wrapper;
}
function members() {
  offset = data.offset;
  $("prev").disabled = offset === 0;
  $("next").disabled = offset + data.members.length >= data.total;
  text(
    "range",
    data.total
      ? offset + 1 + "–" + (offset + data.members.length) + " of " + num(data.total)
      : "No matches",
  );
  const list = data.members;
  if (!list.some((r) => r.member === selected)) selected = list[0]?.member;
  $("ledger").replaceChildren(
    ...list.map((m) => {
      const pick = button(m.member, () => {
        selected = m.member;
        members();
        $("ledger").querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
      });
      pick.setAttribute("aria-pressed", String(m.member === selected));
      const a = m.assignment;
      return row(
        pick,
        m.permission,
        a ? (a.sent ? m.action : "Control") : "—",
        a?.retained == null ? "—" : a.retained ? "Retained" : "Churned",
      );
    }),
  );
  const m = list.find((r) => r.member === selected),
    d = $("detail");
  if (!m) {
    text("detail", "No matching member in this queue.");
    return;
  }
  const a = m.assignment;
  d.replaceChildren(
    el("div", "Retention study", "eyebrow"),
    el("h2", m.member),
    pair("Permission", m.permission),
    pair("Approved action", m.action),
  );
  if (m.expires && m.permission !== "Withdrawn") d.append(pair("Expires", date(m.expires)));
  if (a)
    d.append(
      pair("Wave", a.wave),
      pair("Assignment", a.sent ? m.action : "Control"),
      pair("Contact probability", pct(a.probability)),
      pair("Forecast retention", pct(a.expected)),
      pair("Outcome due", date(a.due)),
      pair("Outcome", a.retained == null ? "Pending" : a.retained ? "Retained" : "Churned"),
    );
  if (!sim && op && catalog.revision) {
    const opts = s.closed
      ? [["withdraw", "Withdraw"]]
      : [
          ["withdraw", "Withdraw"],
          ["grant", "Grant for study"],
        ];
    d.append(
      el("h3", "Record permission"),
      field("Decision", "permission", opts),
      field("Duration in days", "days"),
      field("Evidence reference", "reference"),
    );
    Object.assign($("days"), { type: "number", min: 1, max: 365, value: 90, disabled: true });
    $("permission").onchange = () => ($("days").disabled = $("permission").value !== "grant");
    $("reference").maxLength = 48;
    d.append(
      el("p", "Use an opaque reference. Keep personal data out of notes."),
      button("Save permission", () =>
        command("consent", {
          member: m.member,
          allowed: $("permission").value === "grant",
          days: Number($("days").value),
          reference: $("reference").value.trim(),
        }),
      ),
    );
    if (a && a.retained == null && a.due <= data.now) {
      d.append(
        field("30-day outcome", "outcome", [
          ["", "Choose outcome"],
          ["0", "Churned"],
          ["1", "Retained"],
        ]),
        button("Record outcome", () => {
          if ($("outcome").value === "") {
            fail(Error("Choose a verified outcome first."));
            return;
          }
          command("feedback", { results: { [m.member]: Number($("outcome").value) } });
        }),
      );
    }
  }
}
function investigate() {
  const w = s.waves[Number($("inspect").value)],
    d = $("analysis"),
    alerts = s.waves.filter((v) => v.alert);
  $("inspect").disabled = !s.waves.length;
  if (!w) text("analysis", "Complete a wave to compare forecast and observed outcomes.");
  else {
    const max = Math.max(1, ...w.groups.map((g) => Math.abs(g.loss)));
    d.replaceChildren(
      pair("Observed retentions", w.retained),
      pair("Forecast", w.expected.toFixed(1)),
      pair("Standardized shortfall", w.z.toFixed(2)),
      el("h3", "Shortfall by context"),
    );
    for (const g of w.groups)
      d.append(
        bar(
          `${g.segment} · ${g.n} members`,
          Number(g.loss.toFixed(1)),
          max,
          g.loss > 0 ? "orange" : "teal",
        ),
      );
    d.append(el("p", w.message, w.alert ? "warning" : "callout"));
  }
  const box = $("incidents");
  box.replaceChildren();
  if (!alerts.length)
    box.append(
      el(
        "p",
        "No flagged waves. A review is triggered at a shortfall of three standard deviations with at least 30 observations.",
      ),
    );
  for (const a of alerts) {
    box.append(
      el("h3", `Wave ${a.number} · ${a.review ? "Reviewed" : "Open"}`),
      el("p", a.message),
      pair("Shortfall", a.loss.toFixed(1)),
    );
    if (a.review) box.append(el("p", a.review.note + " · " + a.review.actor));
    else if (!sim && op) box.append(button("Record investigation", () => reason("review")));
    else if (sim)
      box.append(
        el(
          "p",
          "The rehearsal stopped before making another assignment. Restore normal response to rerun it.",
        ),
      );
  }
  const m = catalog.live;
  text(
    "service",
    `Separate live feed · ${m.samples} recent scores · ${m.version} · Worker ${date(m.heartbeat)}`,
  );
  const target = $("liveSignals");
  target.replaceChildren();
  for (const i of m.incidents) target.append(pair(i.kind, i.detail));
  for (const i of m.signals)
    target.append(
      pair(i.name, `PSI ${i.psi.toFixed(3)} · mean ${i.mean.toFixed(2)} vs ${i.baseline.toFixed(2)}`),
    );
  target.append(
    el(
      "p",
      m.samples >= 30
        ? "Signals are ranked by population stability index. Check changes in source coverage and feature definitions before attributing drift."
        : "Waiting for 30 scores to assess distribution changes.",
    ),
  );
}
function reason(action) {
  const note = prompt("Record a reason of 5 to 200 characters for " + action + ".");
  if (note) command(action, { note });
}
function governance() {
  const box = $("controls"),
    src = catalog.source;
  box.replaceChildren(
    el(
      "p",
      "Only an operator can change a saved campaign. Rehearsal results are never written to the approval ledger.",
    ),
  );
  if (src) {
    box.append(
      pair("Policy", src.policy),
      pair("Approval", src.approval),
      pair("Revision", catalog.revision),
      pair(
        "Next wave",
        catalog.summary.closed ? "Closed" : catalog.summary.automatic ? "Automatic" : "Manual",
      ),
    );
    if (sim) box.append(button("Manage approved campaign", () => load(false)));
    else if (op && catalog.revision && !s.closed) {
      box.append(
        el(
          "p",
          "Automatic progression assigns the next eligible wave after all pending outcomes arrive. It stops on a pause or an open investigation.",
        ),
        button(s.automatic ? "Switch to manual" : "Enable automatic progression", () =>
          command("schedule", { automatic: !s.automatic }),
        ),
        button("Close campaign", () => reason("close")),
      );
    }
  } else
    box.append(
      el(
        "p",
        "No current approval. Submit a policy in Decision studio and have a different operator approve it.",
      ),
    );
  const history = $("events");
  history.replaceChildren();
  if (!catalog.events.length) text("events", "No saved campaign history.");
  const printed = new Set();
  for (const item of catalog.events) {
    const card = el("article");
    card.append(
      el("strong", `${item.operation} · ${item.actor}`),
      el("small", `Approval ${item.approval} · Revision ${item.revision} · ${date(item.recorded)}`),
    );
    if (op && !printed.has(item.approval)) {
      const link = el("a", "Download audit JSON ↓");
      link.href = "/api/command/audit/" + item.approval;
      card.append(link);
      printed.add(item.approval);
    }
    history.append(card);
  }
}
$("settings").onsubmit = (e) => {
  e.preventDefault();
  $("drawer").close();
  const values = {
    batch: Number($("batch").value),
    explore: Number($("exploration").value),
    budget: Number($("budget").value),
  };
  if (sim) load(true, values, $("shock").value === "yes");
  else command("create", values);
};
$("configure").onclick = () => {
  text("heading", sim ? "Configure rehearsal" : "Create campaign");
  text(
    "modeHelp",
    sim
      ? "Recalculate up to eight synthetic waves."
      : "Settings are fixed for this approval. Each member needs permission before assignment.",
  );
  text("submit", sim ? "Run rehearsal" : "Create campaign");
  $("batch").value = s.config.batch;
  $("exploration").value = s.config.explore;
  $("budget").value = s.config.budget;
  $("shockLabel").hidden = !sim;
  $("shock").value = shock ? "yes" : "no";
  $("drawer").showModal();
};
$("cancel").onclick = () => $("drawer").close();
$("demo").onclick = () => load(true);
$("saved").onclick = () => load(false);
$("refresh").onclick = () => load();
$("metric").onchange = plot;
$("inspect").onchange = investigate;
$("search").oninput = $("group").onchange = () => {
  offset = 0;
  searchMembers();
};
$("prev").onclick = () => {
  offset = Math.max(0, offset - 15);
  searchMembers();
};
$("next").onclick = () => {
  offset += 15;
  searchMembers();
};
function searchMembers() {
  $("prev").disabled = $("next").disabled = true;
  clearTimeout(timer);
  const version = ++seq;
  $("ledger").replaceChildren();
  text("detail", "Searching…");
  timer = setTimeout(async () => {
    try {
      const r = sim ? await api("/rehearsal", { config, shock, ...filters() }) : await api(url());
      if (seq !== version) return;
      // A policy may pause, a grant may expire or feedback may mature without a
      // campaign revision. Keep the actions and clock in sync with the ledger.
      if (!sim) {
        catalog = data = r;
        s = r.summary;
        chartIndex = s.waves.length - 1;
        render();
        busy(false);
        return;
      }
      data.members = r.members;
      data.total = r.total;
      data.offset = r.offset;
      members();
    } catch (e) {
      if (seq === version) text("detail", e.message);
    }
  }, 200);
}
$("investigateBtn").onclick = () => {
  show("investigate");
  $("inspect").value = chartIndex;
  investigate();
};
for (const b of document.querySelectorAll("[data-page]")) b.onclick = () => show(b.dataset.page);
$("download").onclick = () => {
  const lines = [
    "Pennant · Campaign command",
    sim ? "Isolated rehearsal" : "Approved simulation",
    new Date().toISOString(),
    $("scope").textContent,
    $("conclusion").textContent,
    `Estimated incremental net ${s.waves.length ? money(s.net) : "unavailable"}. Spend ${money(s.spent)}.`,
    `Remaining budget ${money(s.available)}. ${s.pending} outcomes pending.`,
    ...s.waves.map(
      (w) =>
        `Wave ${w.number} · ${pct(w.retained / w.n)} retained · ${pct(w.expected / w.n)} forecast · ${money(w.net)} net. ${w.message}`,
    ),
    "All monetary values and members are fictional. Group differences are exploratory. No outreach sent.",
  ];
  const link = el("a");
  link.href = URL.createObjectURL(new Blob([lines.join("\n\n")], { type: "text/plain;charset=utf-8" }));
  link.download = sim ? "rehearsal.txt" : "campaign.txt";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 3000);
};
load();
