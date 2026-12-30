// Budget decisions follow the saved ranks. Threshold curves treat a score tie as one step.
let auditCurve = "roc";
let auditGroup = "tenure";
let auditSlice = null;
const auditRate = (n, d) => (d ? n / d : null);
const showRate = (value) => (value === null ? "—" : percent(value));
const scoreOf = (r, method) => (method === "baseline" ? -r.change : r.scores[method]);

function auditPreview(rows, count) {
  const value = (r) => (baseline() ? signed(-r.change) + " drop" : percent(r.scores[model()]));
  const cutoff = scoreOf(rows[count - 1], model());
  const tied = rows.filter((r) => scoreOf(r, model()) === cutoff);
  const tieCount = tied.filter(selected).length;
  const split = tieCount < tied.length;
  return `<section class="card auditPreview">
    <div><h2>Decision cutoff</h2><p>${split ? "Subscriber ID breaks the tie at rank " + count + "." : "Reveal outcomes to evaluate this contact list."}</p></div>
    <div>Last selected<strong>${value(rows[count - 1])}</strong></div>
    <div>First outside<strong>${rows[count] ? value(rows[count]) : "None"}</strong></div>
    <div>At cutoff score<strong>${tieCount} of ${tied.length} selected</strong></div>
  </section>`;
}

function decisionResult(row) {
  if (selected(row)) return churned(row) ? "true_positive" : "false_positive";
  return churned(row) ? "false_negative" : "true_negative";
}

function decisionStats(rows, method, labels, k) {
  let tp = 0,
    fp = 0,
    fn = 0,
    tn = 0;
  for (const row of rows) {
    if (row.rank[method] <= k) labels[row.id] ? tp++ : fp++;
    else labels[row.id] ? fn++ : tn++;
  }
  return {
    tp,
    fp,
    fn,
    tn,
    n: rows.length,
    picked: tp + fp,
    positives: tp + fn,
    accuracy: auditRate(tp + tn, rows.length),
    precision: auditRate(tp, tp + fp),
    recall: auditRate(tp, tp + fn),
    f1: auditRate(2 * tp, 2 * tp + fp + fn),
  };
}

function thresholdStats(rows, method, labels) {
  const groups = new Map();
  let positives = 0;
  for (const row of rows) {
    const score = scoreOf(row, method);
    const group = groups.get(score) ?? { score, hits: 0, count: 0 };
    group.hits += labels[row.id];
    positives += labels[row.id];
    group.count++;
    groups.set(score, group);
  }
  const negatives = rows.length - positives;
  const points = [{ count: 0, recall: 0, fpr: 0, precision: 1 }];
  let hits = 0,
    count = 0,
    auc = 0,
    ap = 0;
  for (const g of [...groups.values()].sort((a, b) => b.score - a.score)) {
    const prev = points.at(-1);
    hits += g.hits;
    count += g.count;
    const recall = positives ? hits / positives : 0;
    const fpr = negatives ? (count - hits) / negatives : 0;
    const precision = hits / count;
    auc += ((fpr - prev.fpr) * (recall + prev.recall)) / 2;
    ap += (recall - prev.recall) * precision;
    points.push({ count, recall, fpr, precision });
  }
  return { points, auc: positives && negatives ? auc : null, ap: positives ? ap : null };
}

function calibrationStats(rows, method, labels) {
  if (method === "baseline") return null;
  const bands = [0, 0.1, 0.15, 0.2, 0.25].map((low) => ({ low, rows: [], sum: 0, hits: 0 }));
  let squared = 0,
    gap = 0;
  for (const row of rows) {
    const risk = scoreOf(row, method);
    const band = bands.findLast((b) => risk >= b.low);
    band.rows.push(row);
    band.sum += risk;
    band.hits += labels[row.id];
    squared += (risk - labels[row.id]) ** 2;
  }
  for (const band of bands) {
    band.expected = auditRate(band.sum, band.rows.length);
    band.actual = auditRate(band.hits, band.rows.length);
    gap += Math.abs(band.sum - band.hits);
  }
  return { bands, brier: auditRate(squared, rows.length), ece: auditRate(gap, rows.length) };
}

function auditSummary(d) {
  const stats = [
    ["Accuracy", d.accuracy, `${d.tp + d.tn} of ${d.n} correct`],
    ["Precision", d.precision, `${d.tp} of ${d.picked} selected churned`],
    ["Recall", d.recall, `${d.tp} of ${d.positives} churners found`],
    ["F1 score", d.f1, "Balances precision and recall"],
  ];
  return `<section class="card auditSummary" aria-label="Contact list performance">${stats.map(([label, val, note]) => `<div><span>${label}</span><strong>${showRate(val)}</strong><small>${note}</small><div class="track"><i style="width:${percent(val ?? 0)}"></i></div></div>`).join("")}</section>`;
}

function matrixCard(d) {
  const cell = (name, count, kind, description) =>
    `<button data-cell="${name}" class="${kind}" aria-label="${count} ${name}, ${description}"><strong>${count}</strong> ${name}</button>`;
  return `<section class="card auditCard confusion">
    <div class="line"><h2>Confusion matrix</h2><span class="tag">${d.picked} selected</span></div>
    <p>Choose a cell to inspect its subscribers.</p>
    <div class="matrix">
    <span></span><b>Churned</b><b>Stayed</b>
    <b>Selected</b>${cell("Found", d.tp, "right", "true positives")}${cell("False alarms", d.fp, "wrong", "false positives")}
    <b>Outside list</b>${cell("Missed", d.fn, "wrong", "false negatives")}${cell("Correct stays", d.tn, "right", "true negatives")}
    </div><div class="line matrixFoot"><span>${d.n} ranked · ${d.positives} churned</span><b>${d.fp + d.fn} errors</b></div>
    </section>`;
}

function rankingCard(d, curves) {
  const split = !curves[model()].points.some((pt) => pt.count === d.picked);
  const roc = auditCurve === "roc";
  const field = roc ? "auc" : "ap";
  const x = roc ? "fpr" : "recall",
    y = roc ? "recall" : "precision";
  const xLabel = roc ? "False positive rate" : "Recall";
  const yLabel = roc ? "Recall" : "Precision";
  const ref = d.positives / d.n;
  const legend = methods
    .map(
      (m) =>
        `<button class="${m}" data-focusmodel="${m}" aria-pressed="${model() === m}"><i></i>${models[m]} <b>${curves[m][field]?.toFixed(3) ?? "—"}</b></button>`,
    )
    .join("");
  const ticks = [0, 25, 50, 75, 100];
  const paths = [...methods]
    .sort((a, b) => Number(a === model()) - Number(b === model()))
    .map((m) => {
      const path = curves[m].points
        .map((pt, i) => {
          if (!i) return roc ? "M0 100" : "M0 0";
          const px = pt[x] * 100,
            py = 100 - pt[y] * 100;
          return roc ? `L${px} ${py}` : `V${py}H${px}`;
        })
        .join("");
      return `<path class="${m}" d="${path}" stroke="var(--series)" stroke-width="${m === model() ? 3 : 2}" opacity="${m === model() ? 1 : 0.78}"/>`;
    })
    .join("");
  return `<section class="card auditCard rankingCurve">
    <div class="line"><h2>Ranking quality</h2>${segments(
      "curve",
      [
        ["roc", "ROC"],
        ["pr", "Precision–recall"],
      ],
      auditCurve,
    )}</div>
    <p>${roc ? "Area under the ROC curve (AUC)" : "Average precision (AP)"} · All score thresholds</p>
    <div class="curveLegend">${legend}</div>
    ${
      curves[model()][field] === null
        ? '<p class="undefinedCurve">Too few outcome classes to draw this curve.</p>'
        : `
    <div class="auditPlot" role="img" aria-label="${yLabel} versus ${xLabel}. Dashed line shows random ranking.">
      <span class="yCaption">${yLabel}</span>
      <div class="gridlines">${ticks.map((t) => `<span style="bottom:${t}%">${t}%</span>`).join("")}</div>
      ${ticks.map((t) => `<span class="auditTick" style="left:${t}%">${t}%</span>`).join("")}
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" fill="none">
        <path stroke="var(--muted)" opacity=".6" stroke-dasharray="5 5" d="${roc ? "M0 100L100 0" : `M0 ${100 - 100 * ref}H100`}"/>
        ${paths}
      </svg>
      <i id="auditPoint" class="${model()}"></i>
      <i id="hoverPoint" class="${model()}" hidden></i>
      <div id="auditTip" hidden></div>
    </div>
    <div class="auditAxis">${xLabel}</div>
    <div class="auditKey"><span>Random ranking</span><b class="${model()}">Top ${d.picked}${split ? " · Tie split by ID" : " decision"}</b></div>`
    }
  </section>`;
}

function bindAuditPlot(d, curves) {
  const plot = document.querySelector(".auditPlot");
  if (!plot) return;
  const roc = auditCurve === "roc";
  const x = roc ? "fpr" : "recall",
    y = roc ? "recall" : "precision";
  const hover = $("hoverPoint"),
    tip = $("auditTip");
  const position = (point, pt) => {
    point.style.left = 100 * pt[x] + "%";
    point.style.bottom = 100 * pt[y] + "%";
  };
  position($("auditPoint"), { ...d, fpr: auditRate(d.fp, d.fp + d.tn) });
  plot.onpointerleave = () => {
    hover.hidden = true;
    tip.hidden = true;
  };
  plot.onpointermove = (e) => {
    const box = plot.getBoundingClientRect();
    const distance = (pt) =>
      Math.hypot(e.clientX - box.left - box.width * pt[x], box.bottom - e.clientY - box.height * pt[y]);
    const closest = curves[model()].points.slice(1).reduce((a, b) => (distance(a) < distance(b) ? a : b));
    position(hover, closest);
    hover.hidden = false;
    tip.hidden = false;
    tip.textContent = `${models[model()]} · ${closest.count} selected\n${roc ? "FPR" : "Recall"} ${percent(closest[x])} · ${roc ? "Recall" : "Precision"} ${percent(closest[y])}`;
    tip.style.left =
      Math.max(
        -14,
        Math.min(box.width - tip.offsetWidth + 10, closest[x] * box.width - tip.offsetWidth / 2),
      ) + "px";
    tip.style.top = (1 - closest[y]) * box.height + (closest[y] > 0.6 ? 14 : -70) + "px";
  };
}

const bandNames = ["Under 10%", "10–<15%", "15–<20%", "20–<25%", "25%+"];
function calibrationCard(report) {
  const heading = "<h2>Probability calibration</h2>";
  if (!report)
    return `<section class="card auditCard calibration">${heading}
  <div class="noRisk">${icon("layers")}<h3>Workout drop is a count</h3>
  <p>Choose a probability model to compare predicted risk with observed churn.</p>
  <div>${methods
    .slice(0, 2)
    .map((m) => `<button data-focusmodel="${m}">${models[m]}</button>`)
    .join("")}</div></div></section>`;
  return `<section class="card auditCard calibration">${heading}
  <p>Compare average predicted risk with the share who churned.</p>
  <div class="bandGrid bandHeader"><span>Risk band</span><span>Churned</span><span>Predicted</span><span>Observed</span></div>
  ${report.bands
    .map(
      (b, i) => `<button class="bandGrid" data-band="${i}" ${b.rows.length ? "" : "disabled"}>
    <b>${bandNames[i]}</b><span>${b.hits} / ${b.rows.length}</span>
    ${[b.expected, b.actual].map((v) => `<span>${showRate(v)}<i style="--size:${percent(v ?? 0)}"></i></span>`).join("")}
    </button>`,
    )
    .join("")}
  <div class="bandStats"><span>Brier score <b>${report.brier.toFixed(4)}</b></span><span>ECE <b>${(report.ece * 100).toFixed(1)} pp</b></span></div></section>`;
}

const auditDimensions = {
  tenure: "Tenure",
  plan: "Plan",
  channel: "Channel",
  region: "Region",
  activity: "Activity",
};
function splitAuditRows() {
  const groups = new Map();
  for (const row of week().rows) {
    let name;
    if (auditGroup === "tenure") name = row.tenure < 49 ? "New · <49 days" : "Established · 49+ days";
    else if (auditGroup === "activity")
      name = row.change < 0 ? "Fewer workouts" : row.change > 0 ? "More workouts" : "No change";
    else name = week().profiles[row.id][auditGroup];
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(row);
  }
  return [...groups].sort(([a], [b]) =>
    auditGroup === "tenure" ? b.localeCompare(a) : a.localeCompare(b),
  );
}

function segmentCard() {
  const groups = splitAuditRows().map(([name, rows]) => ({
    name,
    d: decisionStats(rows, model(), outcomes, budget()),
  }));
  return `<section class="card auditCard segmentCard">
  <div class="line"><h2>Segment performance</h2>
    <select id="auditGroup" aria-label="Group subscribers by">${Object.entries(auditDimensions)
      .map(
        ([key, name]) =>
          `<option value="${key}" ${key === auditGroup ? "selected" : ""}>${name}</option>`,
      )
      .join("")}</select></div>
  <p>Each group uses the same weekly contact list. Select a row to inspect it.</p>
  <div class="groupGrid groupHead">${["Segment", "Ranked", "Churned", "Selected", "Missed", "Precision", "Recall"].map((h) => `<span>${h}</span>`).join("")}</div>
  ${groups
    .map(({ name, d }, i) => {
      return `<button class="groupGrid" data-group="${i}"><b>${escapeText(name)}</b>
    ${[
      ["Ranked", d.n],
      ["Churned", d.positives],
      ["Selected", d.picked],
      ["Missed", d.fn],
      ["Precision", showRate(d.precision)],
      ["Recall", showRate(d.recall)],
    ]
      .map(([label, value]) => `<span data-label="${label}">${value}</span>`)
      .join("")}</button>`;
    })
    .join("")}
  <div class="segmentBars"><h3>Churners found</h3>
  ${groups
    .map(
      ({ name, d }) => `<div><span>${escapeText(name)}</span>
    <div class="track"><i style="width:${percent(d.recall ?? 0)}"></i></div>
    <b>${d.positives ? d.tp + " of " + d.positives : "—"}</b></div>`,
    )
    .join("")}</div>
  <p class="auditNote">One cancellation can change a small group’s rate sharply. A dash means there were no contacts or churners to measure.</p>
  </section>`;
}

function failureCases(rows, d) {
  const example = (title, filterName, count, r) => {
    if (!r) return `<div><h3>${title}</h3><p>No matching errors at this budget.</p></div>`;
    const alternatives = methods
      .filter((m) => {
        const onList = r.rank[m] <= budget();
        return m !== model() && onList === churned(r);
      })
      .map((m) => models[m]);
    const value = baseline() ? `${signed(-r.change)} workout drop` : `${percent(r.scores[model()])} risk`;
    return `<div><div class="line"><h3>${title}</h3><button data-cell="${filterName}">View all (${count}) ${icon("chevron-right")}</button></div>
      <a href="#subscribers/${day()}/${r.id}">${icon("users")} Subscriber ${r.id} ${icon("arrow-up-right")}</a>
      <p>Rank ${r.rank[model()]} · ${value} · Workouts ${r.previous} → ${r.recent}</p>
      <p>${alternatives.length ? "Correct at this budget · " + alternatives.join(" and ") : "All three rankings made the same error."}</p></div>`;
  };
  return `<section class="card auditCard caseReview"><h2>Error analysis</h2><div class="casePair">
  ${example(
    "Lowest-ranked missed churner",
    "Missed",
    d.fn,
    rows.findLast((r) => !selected(r) && churned(r)),
  )}
  ${example(
    "Highest-ranked false alarm",
    "False alarms",
    d.fp,
    rows.find((r) => selected(r) && !churned(r)),
  )}
  </div></section>`;
}

function renderReliability() {
  const rows = ordered();
  const d = decisionStats(rows, model(), outcomes, budget());
  const curves = Object.fromEntries(methods.map((m) => [m, thresholdStats(rows, m, outcomes)]));
  $("visuals").innerHTML =
    auditSummary(d) +
    rankingCard(d, curves) +
    matrixCard(d) +
    calibrationCard(calibrationStats(rows, model(), outcomes)) +
    segmentCard() +
    failureCases(rows, d);
  bindAuditPlot(d, curves);
  $("auditGroup").onchange = (e) => {
    auditGroup = e.target.value;
    page = 0;
    render();
    $("auditGroup").focus({ preventScroll: true });
  };
}

function handleAuditClick(event) {
  const button = event.target.closest("button");
  if (!button) return;
  const { cell, group, band, curve, focusmodel } = button.dataset;
  if (curve || focusmodel) {
    if (curve) {
      auditCurve = curve;
      renderReliability();
    } else {
      $("model").value = focusmodel;
      page = 0;
      render();
    }
    const selector = curve ? `[data-curve="${curve}"]` : `[data-focusmodel="${focusmodel}"]`;
    document.querySelector(selector).focus({ preventScroll: true });
    return;
  }
  let slice;
  if (group !== undefined) slice = splitAuditRows()[group];
  if (band !== undefined)
    slice = [
      models[model()] + " · " + bandNames[band],
      calibrationStats(week().rows, model(), outcomes).bands[band].rows,
    ];
  auditSlice = slice ? { name: slice[0], ids: new Set(slice[1].map((r) => r.id)) } : null;
  filter = cell ?? "All";
  page = 0;
  $("search").value = "";
  renderTable();
  document.querySelector(".rankings").scrollIntoView({ block: "start" });
  $("rankTitle").focus({ preventScroll: true });
}
