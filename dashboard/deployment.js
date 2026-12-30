const byId = (id) => document.getElementById(id);
const put = (id, value) => {
  byId(id).textContent = value;
};
const time = (ts, withDate = false) =>
  new Date(ts * 1000)
    .toISOString()
    .slice(withDate ? 5 : 11, 16)
    .replace("T", " ");
const count = (value) => value.toLocaleString("en-GB");
function el(tag, value, style = "") {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = style;
  return node;
}
function metrics(id, items) {
  byId(id).replaceChildren(
    ...items.map(([title, value]) => {
      const block = el("div", "");
      block.append(el("span", title), el("strong", value));
      return block;
    }),
  );
}
function pair(a, b, cls = "") {
  const line = el("div", "", "line row");
  line.append(el("span", a), el("b", b, cls));
  return line;
}
let audit = [];
function renderAudit() {
  const filter = byId("filter").value;
  const rows = audit.filter(
    (r) =>
      ({
        Errors: r.status >= 400,
        Predictions: r.event === "Prediction",
        "Sign-ins": r.event === "Sign in",
        "All events": true,
      })[filter],
  );
  byId("activity").replaceChildren(
    ...rows.map((r) => {
      const tr = el("tr", "");
      tr.append(
        el("td", time(r.ts, true)),
        el("td", r.actor),
        el("td", r.event),
        el("td", r.status, r.status >= 400 ? "bad" : "good"),
        el("td", r.revision.slice(0, 12)),
      );
      return tr;
    }),
  );
  if (!rows.length) {
    const row = el("tr", ""),
      cell = el("td", "No matches among the last 40 events.");
    cell.colSpan = 5;
    row.append(cell);
    byId("activity").append(row);
  }
}
function render(d) {
  const h = d.health,
    checks = Object.entries(h.checks),
    passed = checks.filter(([, ok]) => ok).length;
  put("environment", d.environment);
  put("status", h.ready ? "Service ready" : "Service degraded");
  byId("status").className = h.ready ? "ok" : "down";
  put("passed", `${passed} of ${checks.length} checks passed`);
  put("revision", d.revision.slice(0, 12));
  byId("revision").title = d.revision;
  put("version", d.model);
  const minutes = Math.floor((d.at - d.started) / 60);
  put("uptime", minutes < 1 ? "< 1 min" : `${Math.floor(minutes / 60)}h ${minutes % 60}m`);
  put("ratio", `${passed} / ${checks.length}`);
  byId("checks").replaceChildren(
    ...checks.map(([label, ok]) => pair(label, ok ? "✓ Passed" : "Failed", ok ? "good" : "bad")),
  );
  const sum = (key) => d.series.reduce((n, r) => n + r[key], 0),
    requests = sum("requests");
  metrics("metrics", [
    ["Requests", count(requests)],
    ["Mean latency", requests ? (sum("ms") / requests).toFixed(1) + " ms" : "—"],
    ["Server errors", count(sum("errors"))],
  ]);
  const max = Math.max(1, ...d.series.map((r) => r.requests));
  const plot = byId("plot");
  plot.replaceChildren(
    ...d.series.map((r, i) => {
      const button = el("button", ""),
        bar = el("i", "");
      const text = `${time(r.slot)} · ${count(r.requests)} requests · ${r.errors} errors`;
      button.setAttribute("aria-label", text);
      button.title = text;
      bar.style.height = `${Math.max(2, (92 * r.requests) / max)}%`;
      if (!r.requests) button.classList.add("zero");
      if (r.errors) button.classList.add("error");
      button.append(bar);
      const highlight = () => {
        put("bucket", text);
        plot.querySelector(".selected")?.classList.remove("selected");
        button.classList.add("selected");
      };
      button.onclick = button.onfocus = button.onmouseenter = highlight;
      return button;
    }),
  );
  put("first", time(d.series[0].slot));
  put("last", time(d.at));
  put("bucket", "Choose a bar for details");
  const o = d.outcomes;
  metrics("outcomes", [
    ["Predictions", count(o.total)],
    ["Due", count(o.mature - o.labeled)],
    ["Brier score", o.brier == null ? "—" : o.brier.toFixed(4)],
  ]);
  byId("fill").style.width = (o.mature ? (100 * o.labeled) / o.mature : 0) + "%";
  put(
    "coverage",
    `${count(o.labeled)} of ${count(o.mature)} eligible predictions labeled · ${count(o.total - o.mature)} still in observation`,
  );
  byId("starts").replaceChildren(
    ...d.releases.slice(0, 4).map((r) => pair(time(r.ts, true), r.revision.slice(0, 12))),
  );
  if (byId("activity")) {
    audit = d.activity;
    renderAudit();
  }
  put("updated", `Updated ${time(d.at)} UTC`);
}
let loading = false;
async function refresh() {
  if (loading) return;
  loading = true;
  byId("refresh").disabled = true;
  try {
    const response = await fetch("/api/deployment", { cache: "no-store" });
    if (!response.ok) throw Error();
    render(await response.json());
    byId("problem").hidden = true;
  } catch {
    put("status", "Status unavailable");
    byId("status").className = "down";
    put("passed", "Check connection");
    put("problem", "Refresh failed. Previously loaded figures may be stale.");
    byId("problem").hidden = false;
  } finally {
    loading = false;
    byId("refresh").disabled = false;
  }
}
byId("refresh").onclick = refresh;
byId("filter")?.addEventListener("change", renderAudit);
byId("record")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const button = e.target.querySelector("button");
  button.disabled = true;
  try {
    const response = await fetch("/api/v1/outcomes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prediction_id: byId("key").value, churn: Number(byId("result").value) }),
    });
    const result = await response.json();
    put("message", response.ok ? "Verified outcome saved." : result.error);
    if (response.ok) e.target.reset();
    await refresh();
  } catch {
    put("message", "Could not verify the submission. Try again.");
  } finally {
    button.disabled = false;
  }
});
refresh();
setInterval(() => {
  if (!document.hidden && !byId("plot").contains(document.activeElement)) refresh();
}, 30000);
