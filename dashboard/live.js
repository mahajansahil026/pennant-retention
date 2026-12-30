"use strict";
const $ = (id) => document.getElementById(id);
const op = document.body.dataset.role === "operator";
let data,
  paused = false,
  demo = null,
  busy = false;
const fmt = (x) => (x == null ? "—" : x.toFixed(4));
const pct = (x) => (x == null ? "—" : (100 * x).toFixed(1) + "%");
const stamp = (x) => new Date(x * 1000).toISOString().slice(5, 19).replace("T", " ");
const txt = (id, value) => {
  $(id).textContent = value;
};
function node(tag, value = "", cls = "") {
  const item = document.createElement(tag);
  item.textContent = value;
  item.className = cls;
  return item;
}
function pair(label, value) {
  const row = node("div", "", "line row");
  row.append(node("span", label), node("b", value));
  return row;
}
function control(title, action, target) {
  const b = node("button", title);
  b.onclick = () => {
    if (action === "ack" || confirm(`${title} · ${target}? This changes the live model registry.`))
      update("/api/live/control", { action, target: String(target) });
  };
  return b;
}
function plot() {
  const field = $("measure").value,
    volume = field === "volume";
  const max = volume ? Math.max(...data.trend.map((r) => r.volume), 1) : 1;
  const selected = Array.from($("bars").children).indexOf(document.activeElement);
  txt("from", stamp(data.trend[0].slot * 300).slice(6, 11));
  txt("to", stamp(data.chart_at || data.at).slice(6, 11));
  txt("detail", data.trend.some((r) => r.volume) ? "Select an interval" : "No scores this hour");
  $("bars").replaceChildren(
    ...data.trend.map((r) => {
      const bar = node("button"),
        value = r[field],
        mark = node("i");
      mark.style.height = Math.max(2, (90 * (value || 0)) / max) + "%";
      if (!r.volume) mark.className = "empty";
      const description = `${stamp(r.slot * 300).slice(6, 11)} · ${volume ? r.volume + " scores" : pct(r.risk)}`;
      bar.setAttribute("aria-label", description);
      bar.onmouseenter = bar.onfocus = bar.onclick = () => txt("detail", description);
      bar.append(mark);
      return bar;
    }),
  );
  if (selected >= 0) $("bars").children[selected].focus({ preventScroll: true });
}
function events() {
  const kind = $("kind").value;
  const rows = data.recent.filter((r) => !kind || r.kind === kind);
  $("events").replaceChildren(
    ...rows.map((r) => {
      const row = node("tr");
      row.append(node("td", stamp(r.received)), node("td", r.kind), node("td", pct(r.risk)));
      return row;
    }),
  );
  if (!rows.length) {
    const row = node("tr"),
      cell = node(
        "td",
        kind ? "No match in the latest 30 events." : "Waiting for the first subscription event.",
      );
    cell.colSpan = 3;
    row.append(cell);
    $("events").append(row);
  }
}
function monitor() {
  txt(
    "scope",
    `${data.samples} of 200 recent scores · ${data.samples < 30 ? "Collecting until 30 samples" : "Compared with frozen training data"}`,
  );
  const list = $("signals");
  list.replaceChildren();
  if (!data.samples)
    list.append(
      node("p", "Send a snapshot or run the operator rehearsal to inspect feature changes.", "emptyState"),
    );
  for (const s of data.signals) {
    const row = node("details"),
      head = node("summary"),
      name = node("span", s.name.replaceAll("_", " ")),
      score = node("b", s.psi.toFixed(3));
    const meter = node("i");
    meter.style.width = Math.min(100, s.psi * 200) + "%";
    if (s.psi >= 0.25 && data.samples >= 30) meter.className = "high";
    head.append(name, score, meter);
    row.append(
      head,
      pair("Training mean", fmt(s.baseline)),
      pair("Recent mean", fmt(s.mean)),
      pair("Cumulative distance", pct(s.distance)),
    );
    list.append(row);
  }
  txt("openCount", `${data.incidents.filter((i) => !i.closed).length} open`);
  const alerts = $("alerts");
  alerts.replaceChildren();
  if (!data.incidents.length) alerts.append(node("p", "No incidents recorded.", "emptyState"));
  for (const r of data.incidents) {
    const box = node("div", "", "incident");
    box.append(
      node("b", r.signal),
      node("p", r.detail),
      node(
        "small",
        `${stamp(r.opened)} · ${r.closed ? "Resolved" : r.acknowledged ? "Acknowledged" : r.severity}`,
      ),
    );
    if (op && !demo && !r.closed && !r.acknowledged) box.append(control("Acknowledge", "ack", r.id));
    alerts.append(box);
  }
}
function review() {
  const c = data.comparison,
    panel = $("comparison");
  panel.replaceChildren();
  panel.append(pair("Available training subscribers", data.training));
  if (!c) {
    panel.append(
      node(
        "p",
        "No challenger awaiting review. The scheduled worker checks training eligibility automatically.",
        "emptyState",
      ),
    );
    if (op && !demo) panel.append(control("Request refit", "train", "current"));
  } else {
    panel.append(
      pair("Candidate", c.version),
      pair("Fit subscribers", c.size),
      pair("New subscribers", `${c.enrolled} / ${c.target}`),
      pair("Verified outcomes", `${c.labeled} / ${c.target}`),
      pair("Champion Brier", fmt(c.champion)),
      pair("Challenger Brier", fmt(c.challenger)),
    );
    panel.append(
      node(
        "p",
        c.eligible
          ? "Quality gate passed"
          : c.labeled === c.target
            ? "Gate failed. Reject to close this review."
            : "Waiting for complete follow-up",
        c.eligible ? "good" : "",
      ),
    );
    if (op && !demo) {
      const approve = control("Promote", "approve", c.version);
      approve.disabled = !c.eligible;
      panel.append(approve, control("Reject", "reject", c.version));
    }
  }
  const history = demo ? demo.history : data.history;
  $("history").replaceChildren(
    ...history.map((r) => {
      const box = node("div", "", "incident");
      box.append(
        node("b", r.action + " · " + r.version),
        node("p", stamp(r.ts) + (r.actor ? " · " + r.actor : "")),
      );
      return box;
    }),
  );
  if (!history.length) $("history").append(node("p", "Model decisions will appear here.", "emptyState"));
  $("restore").replaceChildren();
  if (demo) txt("restore", "Rehearsal complete. The original model was restored.");
  else if (op && data.previous && !c)
    $("restore").append(control("Roll back to " + data.previous, "rollback", data.champion));
}
function render(d) {
  data = d;
  const s = d.stats,
    age = d.heartbeat ? d.at - d.heartbeat : null;
  txt("mode", demo ? "Synthetic exercise" : paused ? "Updates paused" : "Event processing");
  txt(
    "worker",
    demo
      ? "Rehearsal complete"
      : age === null
        ? "Awaiting first check"
        : age > 60
          ? "Worker delayed"
          : "Worker healthy",
  );
  $("worker").className = age == null || age > 60 ? "warn" : "";
  txt("version", d.champion);
  txt("engine", d.engine);
  txt("updatedAt", stamp(d.at).slice(6));
  $("tiles").replaceChildren(
    ...[
      ["Events", d.events, `${d.retries} duplicate retries`],
      ["Predictions", s.scores, "Recorded snapshots"],
      ["Scoring p95", d.p95 == null ? "—" : d.p95.toFixed(1) + " ms", "Last 200 snapshots"],
      ["Brier score", fmt(s.brier), `${s.labeled} verified outcomes`],
    ].map(([title, value, hint]) => {
      const box = node("article", "", "card");
      box.append(node("span", title), node("strong", value), node("small", hint));
      return box;
    }),
  );
  const percent = s.mature ? (100 * s.labeled) / s.mature : 0;
  const ring = node("div", s.mature ? Math.round(percent) + "%" : "—", "ring");
  ring.style.setProperty("--fill", percent + "%");
  const legend = node("div");
  legend.append(
    pair("In observation", s.scores - s.mature),
    pair("Awaiting evidence", s.mature - s.labeled),
    pair("Verified", s.labeled),
  );
  $("progress").replaceChildren(ring, legend);
  txt(
    "example",
    JSON.stringify(
      {
        event_id: "evt-123",
        type: "snapshot",
        subject: "sub-123",
        observed_at: d.at,
        tenure_days: 41,
        workouts: [3, 4, 3, 2, 1, 0],
      },
      null,
      2,
    ),
  );
  plot();
  events();
  monitor();
  review();
}
async function update(url = "/api/live", body) {
  if (busy) return;
  busy = true;
  try {
    const response = await fetch(
      url,
      body
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
        : {},
    );
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Update failed.");
    if (result.synthetic) {
      demo = result;
      $("simulation").hidden = false;
      $("demo").hidden = true;
      $("pause").hidden = true;
      show("release");
    }
    $("problem").hidden = true;
    render(result.snapshot || result);
    if (body)
      txt(
        "notice",
        result.synthetic ? "Synthetic review completed. Live state is unchanged." : "Action recorded.",
      );
  } catch (e) {
    $("problem").hidden = false;
    txt("problem", e.message + " Displayed values may be stale.");
    if (!body) txt("worker", "Status unavailable"); else txt("notice", "");
  } finally {
    busy = false;
  }
}
function show(view) {
  for (const b of document.querySelectorAll("[data-view]")) {
    const active = b.dataset.view === view;
    b.setAttribute("aria-pressed", String(active));
    $(b.dataset.view).hidden = !active;
  }
}
for (const b of document.querySelectorAll("[data-view]")) b.onclick = () => show(b.dataset.view);
$("demo")?.addEventListener("click", () => {
  if (!busy) {
    txt("notice", "Running an isolated 60-day exercise…");
    update("/api/live/rehearsal", {});
  }
});
$("back").onclick = () => location.reload();
$("pause").onclick = () => {
  paused = !paused;
  txt("pause", paused ? "Resume updates" : "Pause updates");
  if (paused) txt("mode", "Updates paused");
  else update();
};
$("kind").onchange = () => {
  if (data) events();
};
$("measure").onchange = () => {
  if (data) plot();
};
update();
setInterval(() => {
  if (
    !paused &&
    !demo &&
    !document.hidden &&
    !document.querySelector(
      "#signals details[open],#alerts button:focus,#comparison button:focus,#restore button:focus",
    )
  )
    update();
}, 3000);
