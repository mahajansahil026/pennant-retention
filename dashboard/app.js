const $ = (id) => document.getElementById(id);
const icon = (name) =>
  `<svg class="icon" aria-hidden="true"><use href="icons.svg?v=10#${name}"></use></svg>`;
const models = { boosted: "Boosted trees", logistic: "Logistic regression", baseline: "Workout drop" };
const percent = (value) => (value * 100).toFixed(1).replace(/\.0$/, "") + "%";
const signed = (value) => (value > 0 ? "+" + value : String(value));
const formatDay = (day, year = false) =>
  new Date(day + "T12:00:00").toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    ...(year && { year: "numeric" }),
  });

let weeks,
  dates,
  outcomes = null,
  request;
let view = "replay",
  filter = "All",
  page = 0;
const views = {
  overview: ["Executive overview", "Explore churn risk and plan this week’s subscriber outreach."],
  replay: ["Historical replay", "Rank subscribers by churn risk, then see who left in the next 30 days."],
  budget: ["Contact budget explorer", "Compare contact lists across budgets, then reveal who churned."],
  compare: ["Model comparison", "Compare the three rankings on the same subscribers and budget."],
  subscribers: ["Customer intelligence", "Explore a subscriber’s activity, risk history and ranking."],
  reliability: [
    "Model reliability",
    "Reveal outcomes to check ranking quality, calibration and prediction errors.",
  ],
};
const pageSize = 10;
const model = () => $("model").value;
const day = () => $("date").value;
const budget = () => Number($("budget").value);
const week = () => weeks[day()];
const selected = (row) => row.rank[model()] <= budget();
const inNextGroup = (row) => !selected(row) && row.rank[model()] <= budget() + increment;
const ordered = () => [...week().rows].sort((a, b) => a.rank[model()] - b.rank[model()]);
const churned = (row) => outcomes?.[row.id] === 1;
const baseline = () => model() === "baseline";

async function readJSON(path, signal) {
  const response = await fetch(path, { signal });
  if (!response.ok) throw new Error("Request failed");
  return response.json();
}

function summary(method, limit = budget()) {
  const list = week().rows.filter((row) => row.rank[method] <= limit);
  const hits = list.filter(churned).length;
  return {
    count: list.length,
    hits,
    precision: hits / list.length,
    overlap: list.filter(selected).length,
  };
}

function drawPlot(rows, count) {
  const base = baseline();
  const values = rows.map((r) => (base ? -r.change : r.scores[model()] * 100));
  const step = base
    ? Math.max(1, Math.ceil(Math.max(...values.map(Math.abs)) / 2))
    : Math.max(1, Math.ceil(Math.max(...values) / 4));
  const max = step * (base ? 2 : 4);
  const min = base ? -max : 0;
  const scale = (value) => ((value - min) * 100) / (max - min);
  const ticks = Array.from(
    { length: 5 },
    (_, i) => `<span style="bottom:${i * 25}%">${min + i * step}${base ? "" : "%"}</span>`,
  ).join("");
  const bars = rows
    .map((r, i) => {
      const label = base ? signed(-r.change) + " workout drop" : percent(r.scores[model()]) + " risk score";
      const outcome = outcomes ? (churned(r) ? " · Churned" : " · Stayed") : "";
      const tip = `#${i + 1} · ID ${r.id} · ${label}${outcome}`;
      const position = scale(values[i]);
      const height = Math.abs(position - scale(0));
      return `<div class="bar ${selected(r) ? "picked" : ""} ${churned(r) ? "churn" : ""} ${values[i] < 0 ? "negative" : ""}" data-tip="${tip}">
      <i style="height:${height}%;bottom:${Math.min(scale(0), position)}%"></i>
      ${i === 0 || ((i + 1) % 10 === 0 && i + 1 <= rows.length - 4) || i + 1 === rows.length ? `<small>${i + 1}</small>` : ""}
    </div>`;
    })
    .join("");
  const cutoff = (count * 100) / rows.length;
  return `<section class="card chart">
    <div class="line chartHead"><h2>${base ? "Workout drop by rank" : "Churn risk by rank"}</h2>
      <div class="legend"><span>Selected</span><span>Outside list</span>${outcomes ? "<span>Churned</span>" : ""}</div>
    </div>
    <div class="plot" role="img" aria-label="${count} of ${rows.length} subscribers selected. Values listed in the ranking table.">
      <div class="gridlines">${ticks}</div>
      <div class="bars">${bars}</div>
      <div class="cut" style="left:${cutoff}%"><b style="--shift:${cutoff < 12 ? 0 : cutoff > 88 ? -100 : -50}%">Top ${count}</b></div>
      <div id="tip" hidden></div>
    </div>
    <div class="axis">Subscriber rank</div>
  </section>`;
}

function overview(rows, count) {
  const share = count / rows.length;
  const average =
    rows.slice(0, count).reduce((sum, r) => sum + (baseline() ? -r.change : r.scores[model()]), 0) / count;
  const hits = rows.filter((r) => selected(r) && churned(r)).length;
  const total = rows.filter(churned).length;
  const portion = outcomes ? (total ? hits / total : 0) : share;
  return `<section class="card overview">
    <div class="line"><h2>${outcomes ? "Churners found" : "Contact list"}</h2><span class="tag">${outcomes ? "30-day results" : "Top " + count}</span></div>
    <div class="overviewBody">
      <div class="ring" style="--fill:${portion * 360}deg">
        <div><strong>${outcomes && !total ? "—" : Math.round(portion * 100) + "%"}</strong><small>${outcomes ? "Recall" : "Coverage"}</small></div>
      </div>
      <div class="key">
        <div><span>${outcomes ? "Found" : "Selected"}</span><b>${outcomes ? hits : count}</b></div>
        <div><span>${outcomes ? "Missed" : "Outside list"}</span><b>${outcomes ? total - hits : rows.length - count}</b></div>
      </div>
    </div>
    <div class="line average">
      <span>${icon("target")}${outcomes ? "Precision" : baseline() ? "Mean workout drop" : "Average selected risk"}</span>
      <strong>${outcomes ? percent(hits / count) : baseline() ? average.toFixed(1) : percent(average)}</strong>
    </div>
  </section>`;
}

function comparison() {
  const selectedCount = summary(model()).count;
  const total = week().rows.filter(churned).length;
  return `<section class="card compare">
    <div class="line"><h2>${outcomes ? "Churners found by model" : "Contact list overlap"}</h2>
      <span>${selectedCount} selected per model</span></div>
    <p>${
      outcomes
        ? `${total} of ${week().rows.length} ranked subscribers cancelled by ${formatDay(week().end)}.`
        : `Subscribers shared with your ${models[model()]} list. Reveal outcomes to compare precision.`
    }</p>
    <div class="methods">${Object.entries(models)
      .map(([method, name]) => {
        const result = summary(method);
        const expanded = summary(method, budget() + 25);
        const extra = expanded.count - result.count;
        const gain = expanded.hits - result.hits;
        const number = outcomes ? result.hits : result.overlap;
        const denominator = outcomes ? total : selectedCount;
        return `<button class="method" data-method="${method}" aria-pressed="${method === model()}">
        <span class="line">${name}${method === model() ? icon("check") : ""}</span>
        <strong>${number} <small>/ ${denominator}</small></strong>
        <div class="track"><i style="width:${denominator ? (100 * number) / denominator : 0}%"></i></div>
        <span>${outcomes ? percent(result.precision) + " precision" : percent(number / denominator) + " overlap"}</span>
        ${outcomes && extra ? `<small>Next ${extra} contact${extra === 1 ? "" : "s"} · ${gain} more churner${gain === 1 ? "" : "s"}</small>` : ""}
      </button>`;
      })
      .join("")}</div></section>`;
}

function renderVisuals() {
  if (view === "overview") {
    renderExecutive();
    return;
  }
  if (view === "reliability" && outcomes) {
    renderReliability();
    return;
  }
  if (view === "subscribers") {
    renderProfile();
    return;
  }
  if (view === "budget") {
    renderExplorer();
    return;
  }
  const rows = ordered();
  const count = Math.min(rows.length, budget());
  $("visuals").innerHTML =
    view === "compare"
      ? comparison()
      : (view === "reliability" ? auditPreview(rows, count) : "") +
        drawPlot(rows, count) +
        overview(rows, count) +
        (outcomes ? comparison() : "");
  const plot = document.querySelector(".plot");
  if (!plot) return;
  plot.onpointermove = (event) => {
    const bar = event.target.closest(".bar");
    const tip = $("tip");
    tip.hidden = !bar;
    if (!bar) return;
    tip.textContent = bar.dataset.tip;
    const x = event.clientX - plot.getBoundingClientRect().left;
    tip.style.left =
      Math.max(0, Math.min(x - tip.offsetWidth / 2, plot.clientWidth - tip.offsetWidth)) + "px";
  };
  plot.onpointerleave = () => {
    $("tip").hidden = true;
  };
}

function matchingRows() {
  const term = $("search").value.trim().replace(/^#/, "");
  return ordered().filter((r) => {
    if (!String(r.id).includes(term)) return false;
    if (activitySlice && !inActivityGroup(r)) return false;
    if (auditSlice && !auditSlice.ids.has(r.id)) return false;
    if (filter === "Found") return selected(r) && churned(r);
    if (filter === "Correct stays") return !selected(r) && !churned(r);
    if (filter === "Selected") return selected(r);
    if (filter === "Next") return inNextGroup(r);
    if (filter === "Churned") return churned(r);
    if (filter === "Missed") return !selected(r) && churned(r);
    if (filter === "False alarms") return selected(r) && !churned(r);
    return true;
  });
}

function renderTable() {
  const filters = outcomes ? ["All", "Selected", "Churned", "Missed"] : ["All", "Selected"];
  if (view === "reliability" && outcomes)
    filters.splice(1, 3, "Found", "False alarms", "Missed", "Correct stays");
  const slice = activitySlice || auditSlice;
  $("clearSlice").hidden = !slice;
  $("clearSlice").textContent = slice ? slice.name + " · Clear ×" : "";
  if (view === "budget" && budget() < week().rows.length) filters.splice(2, 0, "Next");
  if (view === "subscribers" && outcomes) filters.push("False alarms");
  if (!filters.includes(filter)) filter = "All";
  const rows = matchingRows();
  const last = Math.min(week().rows.length, budget() + increment);
  $("rankTitle").textContent =
    filter === "Next"
      ? "Next contacts · " + (last === budget() + 1 ? `Rank ${last}` : `Ranks ${budget() + 1}–${last}`)
      : "Subscriber rankings";
  $("filters").innerHTML = filters
    .map((f) => `<button aria-pressed="${f === filter}">${f}</button>`)
    .join("");
  const start = page * pageSize;
  const visible = rows.slice(start, start + pageSize);
  const headings = [
    "Rank",
    "Subscriber",
    "Tenure",
    "Workouts · 2w",
    "Change",
    baseline() ? "Workout drop" : "Risk score",
    "Contact list",
  ];
  if (outcomes) headings.push("30-day outcome");
  $("list").innerHTML = `<thead><tr>${headings.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
    <tbody>${
      visible
        .map((r) => {
          const direction = r.change < 0 ? "down" : r.change > 0 ? "up" : "same";
          const arrow = direction === "same" ? "minus" : "arrow-" + direction + "-right";
          const score = r.scores[model()];
          return `<tr><td>${r.rank[model()]}</td><td class="member"><a href="#subscribers/${day()}/${r.id}" aria-label="Open subscriber ${r.id}">${icon("users")}${r.id}</a></td>
        <td>${r.tenure} days</td><td>${r.recent}</td>
        <td><span class="delta ${direction}">${icon(arrow)}${signed(r.change)}</span></td>
        <td>${baseline() ? signed(-r.change) : `<div class="risk"><span class="track"><i style="width:${score * 100}%"></i></span>${percent(score)}</div>`}</td>
        <td>${selected(r) ? '<span class="tag pick">Selected</span>' : view === "budget" && inNextGroup(r) ? '<span class="tag pendingPick">Next group</span>' : "Outside list"}</td>
        ${outcomes ? `<td class="${churned(r) ? "down" : "up"}">${churned(r) ? "Churned" : "Stayed"}</td>` : ""}</tr>`;
        })
        .join("") ||
      `<tr><td class="empty" colspan="${headings.length}">No subscribers match this filter. <button id="clearEmpty">Clear filters</button></td></tr>`
    }</tbody>`;
  for (const row of $("list").tBodies[0].rows) {
    for (const cell of row.cells) cell.dataset.label = headings[cell.cellIndex];
  }
  $("count").textContent = rows.length
    ? `${start + 1}–${start + visible.length} of ${rows.length} subscribers`
    : "0 subscribers";
  $("prevPage").disabled = !page;
  $("nextPage").disabled = start + pageSize >= rows.length;
  $("export").disabled = !rows.length;
}

function render() {
  auditSlice = null;
  activitySlice = null;
  document.body.dataset.view = view;
  $("breadcrumb").textContent = $(view + "Tab").textContent.trim();
  $("back").disabled = day() === dates[0];
  $("next").disabled = day() === dates.at(-1);
  $("amount").textContent = budget() + (budget() === 1 ? " contact" : " contacts");
  $("budget").style.setProperty("--position", ((budget() - 1) * 100) / 99 + "%");
  for (const button of $("presets").children) {
    button.setAttribute("aria-pressed", Number(button.textContent) === budget());
  }
  for (const tab of Object.keys(views)) $(tab + "Tab").setAttribute("aria-pressed", tab === view);
  const [title, description] = views[view];
  document.querySelector("h1").textContent = title;
  document.title = "Pennant · " + title;
  const start = new Date(day() + "T00:00:00Z");
  start.setUTCDate(start.getUTCDate() + 1);
  $("description").textContent = outcomes
    ? `30-day outcomes · ${formatDay(start.toISOString().slice(0, 10))} through ${formatDay(week().end, true)}`
    : description;
  $("reveal").innerHTML = request
    ? "Loading outcomes…"
    : outcomes
      ? icon("rotate-ccw") + "Reset replay"
      : icon("eye") + "Reveal next 30 days";
  $("reveal").disabled = Boolean(request);
  const capped = budget() > week().rows.length;
  $("notice").hidden = !capped;
  $("notice").textContent = capped
    ? `${week().rows.length} of ${budget()} slots filled. Everyone with comparable workout history is selected.`
    : "";
  $("coverage").textContent = `${week().rows.length} ranked out of ${week().eligible} active subscribers`;
  const current = summary(model());
  $("status").textContent = outcomes
    ? `${current.hits} churners found among ${current.count} selected.`
    : `${current.count} selected. Outcomes hidden.`;
  renderVisuals();
  updateStrategyLink();
  renderTable();
  updateTour();
}

function updateStrategyLink() {
  const params = new URLSearchParams({ date: day(), budget: budget() });
  if (view === "subscribers" && week().profiles[profileID]) params.set("id", profileID);
  if (document.body.classList.contains("dark")) params.set("theme", "dark");
  $("strategyLink").href = "/strategy?" + params;
}

function changeWeek(index) {
  request?.abort();
  request = null;
  outcomes = null;
  metric = "hits";
  $("error").hidden = true;
  $("date").value = dates[index];
  filter = "All";
  $("search").value = "";
  page = 0;
  render();
}

async function reveal() {
  if (outcomes) {
    outcomes = null;
    metric = "hits";
    if (["Churned", "Missed"].includes(filter)) filter = "All";
  } else {
    $("error").hidden = true;
    const controller = new AbortController();
    request = controller;
    $("reveal").disabled = true;
    $("reveal").textContent = "Loading outcomes…";
    updateTour();
    try {
      const result = await readJSON("/api/outcomes/" + day(), controller.signal);
      if (request !== controller) return;
      if (week().rows.some((r) => ![0, 1].includes(result[r.id]))) throw new Error("Missing outcomes");
      outcomes = result;
    } catch (error) {
      if (controller.signal.aborted) return;
      $("error").textContent = "Couldn’t load outcomes. Try revealing again.";
      $("error").hidden = false;
    }
    request = null;
  }
  page = 0;
  render();
}

function download() {
  const headers = [
    "snapshot_date",
    "model",
    "rank",
    "subscriber_id",
    "tenure_days",
    "previous_2w_workouts",
    "recent_2w_workouts",
    "change",
    "risk_score",
    "selected",
  ];
  if (view === "budget") headers.push("next_group");
  const audit = view === "reliability" && outcomes;
  if (audit) headers.push("contact_budget", "decision_result");
  if (outcomes) headers.push("churn_next_30d");
  const rows = matchingRows().map((r) => [
    day(),
    model(),
    r.rank[model()],
    r.id,
    r.tenure,
    r.previous,
    r.recent,
    r.change,
    r.scores[model()] ?? "",
    Number(selected(r)),
    ...(view === "budget" ? [Number(inNextGroup(r))] : []),
    ...(audit ? [budget(), decisionResult(r)] : []),
    ...(outcomes ? [outcomes[r.id]] : []),
  ]);
  const csv = [headers, ...rows].map((row) => row.join(",")).join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  link.download = `pennant-${day()}-${model()}-${budget()}-${outcomes ? "results" : "ranking"}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

for (const node of document.querySelectorAll("[data-icon]")) node.outerHTML = icon(node.dataset.icon);
window.addEventListener("pennant-theme", () => {
  if (weeks && day()) updateStrategyLink();
});
$("help").onclick = () => $("guide").showModal();
$("close").onclick = () => $("guide").close();
function showResultsPrompt(ops) {
  $("labTitle").textContent = ops ? "Open ML operations?" : "Open the model lab?";
  document.querySelector("#labPrompt a").href = ops ? "/ops" : "/model-lab";
  $("labPrompt").showModal();
}
$("lab").onclick = () => showResultsPrompt(false);
document.querySelector(".opsLink").onclick = (e) => {
  e.preventDefault();
  showResultsPrompt(true);
};
$("cancelLab").onclick = document.querySelector("#labPrompt a").onclick = () => $("labPrompt").close();

function syncView() {
  const [route, date, id] = location.hash.slice(1).split("/");
  const routes = {
    "": "overview",
    overview: "overview",
    "budget-explorer": "budget",
    compare: "compare",
    subscribers: "subscribers",
    reliability: "reliability",
  };
  view = Object.hasOwn(routes, route) ? routes[route] : "replay";
  window.scrollTo(0, 0);
  if (view === "subscribers") {
    if (dates.includes(date) && /^\d+$/.test(id)) {
      profileID = Number(id);
      if (date !== day()) {
        changeWeek(dates.indexOf(date));
        return;
      }
    }
  }
  page = 0;
  render();
}

function setBudget(value) {
  $("budget").value = value;
  page = 0;
  render();
}

async function init() {
  $("loading").innerHTML = '<span>Loading weekly rankings…</span><div class="skeleton"></div>';
  try {
    weeks = await readJSON("/api/weeks");
    dates = Object.keys(weeks).sort();
    if (
      !dates.length ||
      dates.some((d) => {
        const snapshot = weeks[d];
        return (
          !Array.isArray(snapshot?.rows) ||
          !snapshot.rows.length ||
          snapshot.rows.some(
            (row) =>
              !snapshot.profiles?.[row.id] ||
              methods.some((m) => !Number.isInteger(row.rank?.[m]) || !Number.isFinite(scoreOf(row, m))),
          )
        );
      })
    )
      throw new Error("Incomplete weekly rankings");
    $("date").innerHTML = dates.map((d) => `<option value="${d}">${formatDay(d, true)}</option>`).join("");
    syncView();
    $("loading").hidden = true;
    $("workspace").hidden = false;
  } catch (error) {
    $("loading").innerHTML =
      '<h2>Rankings unavailable</h2><p>Check that the local server has a complete September dataset.</p><button id="retry" class="primary">Try again</button>';
    $("retry").onclick = init;
    return;
  }
  $("back").onclick = () => changeWeek(dates.indexOf(day()) - 1);
  $("next").onclick = () => changeWeek(dates.indexOf(day()) + 1);
  $("date").onchange = () => changeWeek($("date").selectedIndex);
  $("model").onchange = $("budget").oninput = () => {
    page = 0;
    render();
  };
  $("presets").onclick = (event) => {
    if (event.target.tagName !== "BUTTON") return;
    setBudget(event.target.textContent);
  };
  $("visuals").onclick = (event) => {
    if (view === "overview") {
      handleExecutiveClick(event);
      return;
    }
    if (view === "reliability" && outcomes) {
      handleAuditClick(event);
      return;
    }
    if (view === "subscribers") {
      handleProfileClick(event);
      return;
    }
    if (view === "budget") {
      handleExplorerClick(event);
      return;
    }
    const button = event.target.closest("[data-method]");
    if (!button) return;
    $("model").value = button.dataset.method;
    page = 0;
    render();
    document.querySelector('[data-method="' + model() + '"]').focus({ preventScroll: true });
  };
  for (const tab of Object.keys(views)) {
    $(tab + "Tab").onclick = () => {
      navigate(tab);
    };
  }
  window.addEventListener("hashchange", syncView);
  $("list").onclick = (event) => {
    if (event.target.id === "clearEmpty") {
      resetRanking();
      renderTable();
      $("search").focus();
      return;
    }
    const link = event.target.closest(".member a");
    if (link && link.hash === location.hash) window.scrollTo(0, 0);
  };
  $("reveal").onclick = () => {
    if (tourState && tourIndex === 1 && tourMatches()) return moveTour(2);
    return reveal();
  };
  $("clearSlice").onclick = () => {
    auditSlice = null;
    activitySlice = null;
    page = 0;
    renderTable();
    $("rankTitle").focus({ preventScroll: true });
  };
  $("filters").onclick = (event) => {
    if (event.target.tagName !== "BUTTON") return;
    filter = event.target.textContent;
    page = 0;
    renderTable();
    $("filters").querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
  };
  $("search").oninput = () => {
    page = 0;
    renderTable();
  };
  $("prevPage").onclick = () => {
    page--;
    renderTable();
  };
  $("nextPage").onclick = () => {
    page++;
    renderTable();
  };
  $("export").onclick = download;
  setupWorkspace();
}
init();
