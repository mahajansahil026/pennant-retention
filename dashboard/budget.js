// Contact budgets are integer cutoffs in the existing Phase 5 rankings.
let increment = 25;
let metric = "hits";
let recallTarget = 80;
const metrics = { hits: "Found", precision: "Precision", recall: "Recall" };
const methods = ["boosted", "logistic", "baseline"];

// Each member first belongs to both lists at the larger of their two ranks.
function budgetCurves(rows, reference, labels) {
  const total = labels ? rows.filter((r) => labels[r.id] === 1).length : null;
  const curves = {};
  for (const method of methods) {
    const starts = Array(rows.length + 1).fill(0);
    for (const row of rows) {
      if (labels) starts[row.rank[method]] += labels[row.id];
      else starts[Math.max(row.rank[method], row.rank[reference])]++;
    }
    let count = 0;
    curves[method] = starts.map((added, size) => {
      count += added;
      if (!labels) return { overlap: count };
      return { hits: count, precision: size ? count / size : null, recall: total ? count / total : null };
    });
  }
  return curves;
}

function metricValue(value, key) {
  if (value === null) return "—";
  return key === "precision" || key === "recall" ? percent(value) : String(value);
}

function segments(key, entries, active) {
  return `<div class="segments">${entries
    .map(
      ([value, label]) =>
        `<button data-${key}="${value}" aria-pressed="${value === active}">${label}</button>`,
    )
    .join("")}</div>`;
}

function budgetChart(curves, count, size) {
  const key = outcomes ? metric : "overlap";
  const rate = key === "precision" || key === "recall";
  const title = outcomes
    ? { hits: "Churners found", precision: "Precision", recall: "Recall" }[key]
    : "List overlap";
  const total = week().rows.filter(churned).length;
  // Round up to a multiple of four tick intervals across all three curves.
  const peak = Math.max(...methods.flatMap((m) => curves[m].map((point) => point[key] ?? 0)));
  const interval = rate ? 0.05 : 1;
  const max = 4 * interval * Math.max(1, Math.ceil(peak / (4 * interval)));
  const x = (n) => (n / size) * 100;
  const y = (value) => 100 - (value / max) * 100;
  const ticks = Array.from(
    { length: 5 },
    (_, i) => `<span style="bottom:${i * 25}%">${metricValue((i * max) / 4, key)}</span>`,
  ).join("");
  const labels = [0];
  for (let i = 10; i <= size - 5; i += 10) labels.push(i);
  labels.push(size);
  const paths = [...methods.filter((m) => m !== model()), model()]
    .map((method) => {
      const values = curves[method];
      let line = "";
      for (let i = 0; i <= size; i++) {
        const value = values[i][key];
        if (value === null) continue;
        if (!line) line = `M ${x(i)} ${y(value)}`;
        else if (key === "precision") line += ` L ${x(i)} ${y(value)}`;
        else line += ` H ${x(i)} V ${y(value)}`;
      }
      return `<path class="${method}" d="${line}" vector-effect="non-scaling-stroke"/>`;
    })
    .join("");
  const legend = methods
    .map(
      (method) => `<button data-focus="${method}" class="${method}" aria-pressed="${method === model()}">
    <i></i>${models[method]} <b>${metricValue(curves[method][count][key], key)}</b></button>`,
    )
    .join("");
  const dots = methods
    .map((method) => {
      const value = curves[method][count][key];
      return value === null ? "" : `<i class="marker ${method}" style="top:${y(value)}%"></i>`;
    })
    .join("");
  return `<section class="card curveCard">
    <div class="line"><h2>${title} by budget</h2>
      ${outcomes ? segments("metric", Object.entries(metrics), metric) : ""}
    </div>
    <p>${outcomes ? `${total} churners among ${size} ranked subscribers` : `Subscribers shared with ${models[model()]} at each budget`}</p>
    <div class="curveLegend">${legend}</div>
    <div class="curve" id="curve" style="--at:${x(count)}%" role="img"
      aria-label="${title} by contact budget. Use the contact budget slider to inspect each point.">
      <div class="gridlines">${ticks}</div>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${paths}</svg>
      <div class="guideLine"><b style="--shift:${count < 6 ? 0 : size - count < 6 ? -100 : -50}%">${count}</b>${dots}</div>
      ${labels.map((n) => `<small style="left:${x(n)}%">${n}</small>`).join("")}
      <div class="hoverLine" hidden></div><div id="curveTip" hidden></div>
    </div>
    <div class="axis">Contacts selected</div>
  </section>`;
}

function expansionCard(count, size) {
  const end = Math.min(size, count + increment);
  const extra = end - count;
  const heading = `<div class="line"><h2>Next contacts</h2>
    ${segments(
      "step",
      [5, 10, 25].map((n) => [n, "+" + n]),
      increment,
    )}</div>`;
  if (!extra)
    return `<section class="card expansion">${heading}
    <div class="exhausted">${icon("check")}<h3>Everyone is selected</h3>
    <p>All ${size} ranked subscribers are on the list. Lower the budget to compare smaller groups.</p>
    <button data-limit="25">Return to 25 contacts</button></div></section>`;
  const deltas = methods
    .map((method) => {
      const group = week().rows.filter((r) => r.rank[method] > count && r.rank[method] <= end);
      const value = group.filter(outcomes ? churned : inNextGroup).length;
      return `<div class="gain ${method}"><div class="line"><span>${models[method]}</span>
      <strong>${outcomes ? "+" : ""}${value}</strong></div>
      <div class="track"><i style="width:${(100 * value) / extra}%"></i></div></div>`;
    })
    .join("");
  return `<section class="card expansion">
    ${heading}
    <div class="jump">${count} <span>→</span> ${end} <small>contacts</small></div>
    <p>${outcomes ? "Additional churners found" : `New contacts shared with ${models[model()]}`}</p>
    <div class="gains">${deltas}</div>
    <div class="actions"><button id="inspect">View ${extra} ${extra === 1 ? "subscriber" : "subscribers"}</button>
      <button class="primary" data-limit="${end}">Set budget to ${end}</button></div>
  </section>`;
}

function checkpoints(curves, size) {
  const budgets = [...new Set([25, 50, 100, budget()])].sort((a, b) => a - b);
  const key = outcomes ? "hits" : "overlap";
  const max = outcomes ? Math.max(1, week().rows.filter(churned).length) : size;
  const groups = budgets
    .map((limit) => {
      const actual = Math.min(limit, size);
      return `<button class="checkpoint" data-limit="${limit}" aria-pressed="${budget() === limit}">
      <span class="line"><strong>Top ${limit}</strong><span>${actual} selected</span></span>
      ${methods
        .map((method) => {
          const point = curves[method][actual];
          return `<span class="checkpointRow ${method}">
          <span>${models[method]}</span>
          <span class="track"><i style="width:${(point[key] * 100) / max}%"></i></span>
          <b>${point[key]}</b>
          <span>${percent(outcomes ? point.precision : point.overlap / actual)}</span>
        </span>`;
        })
        .join("")}
    </button>`;
    })
    .join("");
  return `<section class="card checkpoints">
    <h2>Budget comparison</h2>
    <p>${
      outcomes
        ? "Churners found and precision at each contact budget."
        : `Shared contacts and overlap with ${models[model()]} at each budget.`
    }</p>
    <div class="checkpointGrid">${groups}</div>
  </section>`;
}

function targetBudgets(curves, size) {
  const total = curves[model()][size].hits;
  if (!total) return "";
  const minimumHits = Math.ceil((total * recallTarget) / 100);
  const choices = methods
    .map((method) => {
      const limit = curves[method].findIndex((value) => value.hits >= minimumHits);
      const difference = limit - budget();
      const change =
        difference === 0
          ? "At budget"
          : difference < 0
            ? `${-difference} below budget`
            : `${difference} above budget`;
      return `<button class="targetChoice ${method}" data-target-model="${method}" data-limit="${limit}">
      <span>${models[method]}</span>
      <b>${limit} <small>contacts</small></b>
      <span>${change} ${icon("chevron-right")}</span>
    </button>`;
    })
    .join("");
  return `<section class="card targetPanel">
    <div><h2>Minimum contacts for recall</h2>
      <p>Find at least ${minimumHits} of ${total} churners.</p>
      ${segments(
        "target",
        [50, 80, 90, 100].map((n) => [n, n + "%"]),
        recallTarget,
      )}
    </div>
    ${choices}
  </section>`;
}

function bindCurve(curves, size) {
  const plot = $("curve");
  const tip = $("curveTip");
  const line = plot.querySelector(".hoverLine");
  const key = outcomes ? metric : "overlap";
  function point(event) {
    const bounds = plot.getBoundingClientRect();
    const position = (event.clientX - bounds.left) / bounds.width;
    return Math.min(size, Math.max(1, Math.round(position * size)));
  }
  plot.onpointermove = (event) => {
    const index = point(event);
    const x = (plot.clientWidth * index) / size;
    line.hidden = tip.hidden = false;
    line.style.left = x + "px";
    tip.innerHTML =
      `<b>${index} contact${index === 1 ? "" : "s"}</b>` +
      methods
        .map(
          (m) =>
            `<div class="line ${m}"><span>${models[m]}</span><strong>${metricValue(curves[m][index][key], key)}</strong></div>`,
        )
        .join("");
    const left = x + tip.offsetWidth + 10 <= plot.clientWidth ? x + 10 : x - tip.offsetWidth - 10;
    tip.style.left = Math.max(0, left) + "px";
  };
  plot.onpointerleave = () => {
    line.hidden = tip.hidden = true;
  };
  plot.onclick = (event) => setBudget(point(event));
}

function renderExplorer() {
  const size = week().rows.length;
  const count = Math.min(budget(), size);
  const curves = budgetCurves(week().rows, model(), outcomes);
  $("visuals").innerHTML =
    budgetChart(curves, count, size) +
    expansionCard(count, size) +
    checkpoints(curves, size) +
    (outcomes ? targetBudgets(curves, size) : "");
  bindCurve(curves, size);
}

function handleExplorerClick(event) {
  const control = event.target.closest("button");
  if (!control) return;
  const { limit, step, focus, metric: chosenMetric, target, targetModel } = control.dataset;
  if (control.id === "inspect") {
    filter = "Next";
    $("search").value = "";
    page = 0;
    renderTable();
    $("filters").querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
    document.querySelector(".rankings").scrollIntoView({ block: "start" });
    return;
  }
  if (step) increment = Number(step);
  if (target) recallTarget = Number(target);
  if (chosenMetric) metric = chosenMetric;
  if (focus || targetModel) $("model").value = focus || targetModel;
  if (limit) {
    $("budget").value = limit;
    filter = "All";
  }
  page = 0;
  render();
  if (targetModel) {
    $("budget").focus({ preventScroll: true });
    document.querySelector(".controls").scrollIntoView({ block: "start" });
    return;
  }
  const attribute = Object.keys(control.dataset)[0];
  const selector = limit
    ? `.checkpoint[data-limit="${limit}"]`
    : `[data-${attribute}="${control.dataset[attribute]}"]`;
  $("visuals").querySelector(selector)?.focus({ preventScroll: true });
}
