"use strict";
const $ = (id) => document.getElementById(id);
const txt = (id, v) => ($(id).textContent = v);
const GBP = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 2 });
const gb = (x) => GBP.format(x);
const pct = (x) => (x == null ? "—" : (100 * x).toFixed(1) + "%");
const dates = (d) =>
  new Date(d + "T00:00Z").toLocaleDateString("en-GB", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    year: "numeric",
  });
const fields = ["day", "plan", "channel", "region"];
const names = {
  monthly: "Monthly plan · £ per period",
  annual: "Annual plan · £ per period",
  margin: "Contribution margin · %",
  discount: "Annual discount · %",
  horizon: "Renewals · 1 to 24",
  capacity: "Contact limit · 0 to 100",
  cost: "Cost per contact · £",
  effect: "Relative risk reduction · %",
  stress: "Risk adjustment · −50 to +100%",
};
let catalog,
  result,
  pinned,
  chosen,
  latest = 0,
  askId = 0;
function el(tag, text = "", cls = "") {
  const n = document.createElement(tag);
  n.textContent = text;
  n.className = cls;
  return n;
}
function pair(a, b) {
  const box = el("div", "", "pair");
  box.append(el("span", a), el("strong", b));
  return box;
}
function btn(label, fn) {
  const b = el("button", label);
  b.type = "button";
  b.onclick = fn;
  return b;
}
function warn(err) {
  txt("error", err.message || "Request failed.");
  $("error").hidden = false;
}
async function api(path, body, download = false) {
  const res = await fetch(
    "/api/intelligence" + path,
    body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : {},
  );
  if (!res.ok) throw Error((await res.json()).error || "No response from the service.");
  return download ? res : res.json();
}
function show(page) {
  document.querySelectorAll("[data-page]").forEach((b) => {
    const selected = b.dataset.page === page;
    b.setAttribute("aria-pressed", String(selected));
    $(b.dataset.page).hidden = !selected;
  });
}
function configure() {
  $("parameters").replaceChildren();
  for (const key of fields) {
    const values = key === "day" ? catalog.days : ["All", ...catalog.options[key]];
    $(key).replaceChildren(
      ...values.map((v) => new Option(key === "day" ? dates(v) : v === "All" ? "All " + key + "s" : v, v)),
    );
    $(key).onchange = () => load({ ...result.scenario, [key]: $(key).value });
  }
  for (const [k, label] of Object.entries(names)) {
    const wrap = el("label", label),
      input = el("input");
    input.id = "v-" + k;
    const [, min, max] = catalog.limits[k];
    Object.assign(input, { type: "number", min, max, step: 1, required: true });
    wrap.append(input);
    $("parameters").append(wrap);
  }
  $("archives").replaceChildren(
    ...catalog.archives.map((week) => {
      const a = el("a", week + " · Open brief ↗");
      a.href = "/api/intelligence/weekly/" + week;
      a.target = "_blank";
      a.rel = "noopener";
      return a;
    }),
  );
}
function filters(s) {
  for (const key of fields) $(key).value = s[key];
}
async function load(s) {
  const seq = ++latest;
  askId++;
  $("error").hidden = true;
  $("loading").hidden = false;
  $("app").inert = true;
  $("brief").disabled = true;
  try {
    const fresh = await api("/analysis", s);
    if (seq !== latest) return;
    if (s === catalog.defaults) {
      $("include").value = "all";
      $("order").value = "increment";
      $("measure").value = "revenue";
      $("group").value = "plan";
      $("segment").value = "region";
    }
    if (!pinned || s === catalog.defaults || fields.some((k) => fresh.scenario[k] !== pinned.scenario[k]))
      pinned = fresh;
    result = fresh;
    chosen = null;
    $("search").value = "";
    $("answer").replaceChildren();
    $("question").value = "";
    if ($("note")) {
      $("note").value = "";
      $("disposition").selectedIndex = 0;
    }
    filters(result.scenario);
    render();
    $("app").hidden = false;
  } catch (e) {
    if (seq !== latest) return;
    if (result) filters(result.scenario);
    warn(e);
  } finally {
    if (seq === latest) {
      $("app").inert = false;
      $("loading").hidden = true;
      $("brief").disabled = !result;
    }
  }
}
async function init() {
  try {
    catalog = await api("");
    configure();
    await load(catalog.defaults);
  } catch (e) {
    warn(e);
    $("loading").hidden = true;
  }
}
function render() {
  const a = result.stats,
    s = result.scenario;
  txt(
    "assumptions",
    `${a.n} eligible · £${s.monthly} / £${s.annual} assumed prices per 30 days · ${s.capacity} contacts max · £${s.cost} per contact · ${s.effect}% assumed effect · ${s.stress}% risk adjustment`,
  );
  $("kpis").replaceChildren(
    ...[
      ["Revenue at risk", gb(a.exposure), `${gb(a.band[0])} – ${gb(a.band[1])} refit range`],
      ["Average CLV", gb(a.clv), `${s.horizon} renewals · ${s.margin}% margin`],
      ["Expected churn", a.expected.toFixed(1), `${pct(a.mean)} mean 30-day risk`],
      ["Net opportunity", gb(a.net), `${a.contacts} contacts · ${gb(a.spend)} spend`],
    ].map(([title, value, note]) => {
      const box = el("article", "", "card");
      box.append(el("span", title), el("strong", value), el("small", note));
      return box;
    }),
  );
  $("summary").replaceChildren(...result.brief.map((text) => el("p", text)));
  $("period").max = s.horizon;
  $("period").value = 1;
  plot();
  split();
  members();
  scenario();
  audit();
}
function plot() {
  const data = result.curve,
    gain = $("measure").value === "gain";
  const base = data.map((r) => (gain ? 0 : r.baseline)),
    plan = data.map((r) => (gain ? r.planned - r.baseline : r.planned));
  document.querySelector(".legend span:last-child").textContent = gain ? "Gross gain" : "With outreach";
  document.querySelector(".legend span:first-child").textContent = gain ? "Zero gain" : "Baseline";
  const width = 620,
    height = 236,
    left = 73,
    right = 604,
    bottom = 202,
    top = 16;
  const max = Math.max(1, ...plan, ...base) * 1.05;
  const x = (i) => (data.length === 1 ? (left + right) / 2 : left + ((right - left) * i) / (data.length - 1));
  const y = (v) => bottom - ((bottom - top) * v) / max;
  const path = (vs) => vs.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" ");
  const ticks = [0, 1, 2, 3, 4]
    .map(
      (i) =>
        `<line x1="${left}" x2="${right}" y1="${y((i * max) / 4)}" y2="${y((i * max) / 4)}" stroke="var(--line)"/><text x="65" text-anchor="end" y="${y((i * max) / 4) + 4}">£${((max * i) / 4).toFixed(max < 10 ? 2 : 0)}</text>`,
    )
    .join("");
  const marks = data
    .map(
      (r, i) =>
        `<circle cx="${x(i)}" cy="${y(plan[i])}" r="3.5" fill="var(--bar)"/><circle cx="${x(i)}" cy="${y(base[i])}" r="3" fill="var(--green)"/>${i % Math.ceil(data.length / 9) === 0 ? `<text x="${x(i)}" text-anchor="middle" y="224">${i + 1}</text>` : ""}`,
    )
    .join("");
  // All coordinates and labels in the SVG come from validated numeric values.
  $("chart").innerHTML =
    `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${gain ? "Incremental revenue" : "Projected recurring revenue"} across ${data.length} renewals. Use the period slider for exact values."><defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#8f8dfa" stop-opacity=".28"/><stop offset="1" stop-color="#eeeefc" stop-opacity=".1"/></linearGradient></defs>${ticks}<path d="${path(plan)} L${x(data.length - 1)},${bottom} L${x(0)},${bottom} Z" fill="url(#area)"/><path d="${path(plan)}" fill="none" stroke="var(--bar)" stroke-width="3"/><path d="${path(base)}" fill="none" stroke="var(--green)" stroke-width="2.6" stroke-dasharray="6 4"/>${marks}<line id="guideLine" y1="8" y2="${bottom}" stroke="var(--muted)" stroke-dasharray="3 3"/></svg>`;
  const inspect = () => {
    const row = data[Number($("period").value) - 1];
    const guide = $("guideLine");
    for (const attr of ["x1", "x2"]) guide.setAttribute(attr, x(row.month - 1));
    $("readout").replaceChildren(
      pair("Renewal", row.month),
      pair("Baseline", gb(row.baseline)),
      pair("With outreach", gb(row.planned)),
      pair("Gross gain", gb(row.planned - row.baseline)),
    );
  };
  $("period").oninput = inspect;
  inspect();
  $("chart").onpointermove = (e) => {
    const b = $("chart").getBoundingClientRect();
    $("period").value =
      1 +
      Math.round(((((e.clientX - b.left) / b.width) * width - left) / (right - left)) * (data.length - 1));
    inspect();
  };
}
function bar(label, detail, value, ratio, fn, selected = false) {
  const b = btn("", fn);
  b.className = "bar" + (selected ? " chosen" : "");
  const meter = el("span", "", "track"),
    fill = el("i");
  fill.style.width = 100 * ratio + "%";
  meter.append(fill);
  b.append(el("strong", label), meter, el("b", value), el("small", detail));
  return b;
}
function split() {
  const key = $("segment").value;
  const groups = result.segments.filter((r) => r.field === key).sort((a, b) => b.exposure - a.exposure);
  $("split").replaceChildren(
    ...groups.map((r) =>
      bar(
        r.name,
        `${r.n} people · ${pct(r.risk)} mean risk`,
        gb(r.exposure),
        r.exposure / (result.stats.exposure || 1),
        () => load({ ...result.scenario, [key]: r.name }),
      ),
    ),
  );
}
function members() {
  const key = $("order").value,
    filter = $("include").value;
  const rows = result.rows
    .filter(
      (r) =>
        String(r.id).includes($("search").value.trim()) &&
        (filter === "all" || r.selected === (filter === "yes")),
    )
    .sort((a, b) => b[key] - a[key]);
  if (!rows.some((r) => r.id === chosen)) chosen = rows[0]?.id;
  $("ranks").replaceChildren(
    ...rows.map((r) => {
      const tr = el("tr"),
        td = el("td"),
        pick = btn("#" + r.id, () => {
          chosen = r.id;
          members();
          document.querySelector("#ranks .picked button").focus({ preventScroll: true });
        });
      pick.setAttribute("aria-pressed", String(r.id === chosen));
      td.append(pick);
      if (r.id === chosen) tr.className = "picked";
      tr.append(
        td,
        el("td", pct(r.risk)),
        el("td", gb(r.clv)),
        el("td", gb(r.increment)),
        el("td", r.selected ? "Contact" : "Hold", r.selected ? "good" : ""),
      );
      return tr;
    }),
  );
  const r = rows.find((row) => row.id === chosen);
  if (!r) {
    txt("profile", "No matching subscribers. Try another filter.");
    return;
  }
  const link = el("a", "Inspect prediction ↗");
  link.href = `/strategy?date=${result.scenario.day}&id=${r.id}&model=${result.model}&scope=local#explain`;
  link.target = "_blank";
  link.rel = "noopener";
  $("profile").replaceChildren(
    el("h3", `#${r.id} · ${r.selected ? r.action : "Hold outreach"}`),
    el(
      "p",
      r.selected
        ? r.reason
        : r.increment > 0
          ? "Outside current contact capacity."
          : "Expected benefit does not exceed cost.",
    ),
    pair("30-day exposure", gb(r.exposure)),
    pair(
      "Break-even reduction",
      r.break_even === null ? "No recoverable value" : r.break_even > 1 ? "Above 100%" : pct(r.break_even),
    ),
    el("p", `${r.plan} · ${r.channel} · ${r.region} · ${r.tenure} days`),
    link,
  );
}

function scenario() {
  const a = result.stats,
    b = pinned.stats;
  const changes = Object.keys(names).filter(
    (k) => k !== "effect" && pinned.scenario[k] !== result.scenario[k],
  );
  $("restore").disabled = pinned.id === result.id;
  const lines = [
    ["Measure", "Pinned", "Current"],
    ...changes.map((k) => [names[k], pinned.scenario[k], result.scenario[k]]),
    ["Risk reduction", `${pinned.scenario.effect}%`, `${result.scenario.effect}%`],
    ["Selected", b.contacts, a.contacts],
    ["Spend", gb(b.spend), gb(a.spend)],
    ["Estimated saves", b.saved.toFixed(2), a.saved.toFixed(2)],
    ["Net value", gb(b.net), gb(a.net)],
    ["ROI", pct(b.roi), pct(a.roi)],
  ];
  $("comparison").replaceChildren(
    ...lines.map((values) => {
      const row = el("div", "", "case");
      row.append(...values.map((v) => el("span", v)));
      return row;
    }),
    el("p", `Change from pinned net value · ${gb(a.net - b.net)}`),
  );
  const max = Math.max(1, ...result.sensitivity.map((x) => x.net));
  $("sensitivity").replaceChildren(
    ...result.sensitivity.map((x) =>
      bar(
        x.effect + "%",
        x.contacts + " contacts",
        gb(x.net),
        x.net / max,
        () => load({ ...result.scenario, effect: x.effect }),
        x.effect === result.scenario.effect,
      ),
    ),
  );
}
function audit() {
  const group = result.groups[$("group").value];
  txt(
    "gap",
    group.gap == null
      ? "Select multiple groups to compare selection rates."
      : `Selection rate gap · ${(group.gap * 100).toFixed(1)} percentage points`,
  );
  $("fairness").replaceChildren(
    ...group.groups.map((r) => {
      const tr = el("tr");
      tr.append(
        ...[
          r.name + (r.limited ? " · Limited" : ""),
          `${r.selected}/${r.n} · ${pct(r.selection)}`,
          r.interval.map(pct).join(" – "),
          pct(r.recall),
          pct(r.fpr),
          r.brier.toFixed(3),
        ].map((v) => el("td", v)),
      );
      return tr;
    }),
  );
  $("lineage").replaceChildren(
    pair("Frozen model", result.model),
    pair("Version", result.version),
    pair("Run", result.run),
    pair("Policy", result.policy),
    pair("Scenario", result.id),
    pair("Brier score", result.stats.brier.toFixed(4)),
  );
  const r = result.review;
  $("record").replaceChildren(
    ...(r
      ? [
          el("strong", r.disposition),
          el("p", r.rationale),
          el("small", `${r.reviewer} · ${new Date(r.reviewed * 1000).toISOString()}`),
        ]
      : [el("p", "Awaiting operator review.")]),
  );
  if ($("review")) $("review").hidden = !!r;
}
function edit() {
  for (const k in names) $("v-" + k).value = result.scenario[k];
  $("drawer").showModal();
}
$("inputs").onsubmit = (e) => {
  e.preventDefault();
  const s = { ...result.scenario };
  for (const k in names) s[k] = Number($("v-" + k).value);
  $("drawer").close();
  load(s);
};
$("edit").onclick = $("tune").onclick = edit;
$("cancel").onclick = () => $("drawer").close();
$("restore").onclick = () => load(pinned.scenario);
$("pin").onclick = () => {
  pinned = result;
  scenario();
};
$("measure").onchange = plot;
$("segment").onchange = split;
$("group").onchange = audit;
$("search").oninput = $("include").onchange = $("order").onchange = members;
$("reset").onclick = () => {
  if (catalog) load(catalog.defaults);
  else init();
};
document.querySelectorAll("[data-page]").forEach((b) => (b.onclick = () => show(b.dataset.page)));
$("review")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const current = result;
  if (!confirm(`Record this review for ${current.id}? It cannot be edited.`)) return;
  try {
    const review = await api("/review", {
      id: current.id,
      scenario: current.scenario,
      disposition: $("disposition").value,
      rationale: $("note").value,
    });
    if (current === result) {
      result.review = review;
      audit();
    }
  } catch (err) {
    warn(err);
  }
});
async function download(format) {
  if (!result) return;
  try {
    const res = await api("/export", { format, scenario: result.scenario }, true);
    const a = el("a");
    a.download = res.headers.get("Content-Disposition").split("filename=")[1].replaceAll('"', "");
    a.href = URL.createObjectURL(await res.blob());
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } catch (err) {
    warn(err);
  }
}
$("brief").onclick = () => download("html");
$("csv").onclick = () => download("csv");
$("ask").onsubmit = async (e) => {
  e.preventDefault();
  const seq = ++askId;
  txt("answer", "Checking the selected cohort…");
  try {
    const a = await api("/ask", { question: $("question").value, scenario: result.scenario });
    if (seq !== askId) return;
    const box = $("answer");
    box.replaceChildren(el("p", a.answer), ...a.facts.map((v) => el("p", v, "fact")));
    if (a.supported) {
      const s = a.scenario;
      box.append(
        el(
          "small",
          `${dates(s.day)} · ${a.n} subscribers · ${s.plan} / ${s.channel} / ${s.region} · ${s.capacity} contacts max · ${s.effect}% effect`,
        ),
      );
      if (a.id !== result.id)
        box.append(
          btn("Apply this case", () => {
            load(s);
            show("scenarios");
          }),
        );
    }
  } catch (err) {
    if (seq === askId) txt("answer", err.message);
  }
};
for (const b of $("prompts").children)
  b.onclick = () => {
    $("question").value = b.textContent;
    $("ask").requestSubmit();
  };
show("outlook");
init();
