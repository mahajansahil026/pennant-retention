let activitySlice = null;
let mixScope = "selected";
let showCapture = true;
const activityNames = ["Declining", "Unchanged", "Increasing"];
const activityIndex = (row) => 1 + Math.sign(row.change);
const inActivityGroup = (row) =>
  activityIndex(row) === activitySlice.index && (!activitySlice.selected || selected(row));

function executiveStats(rows, d) {
  const average = rows.slice(0, d.picked).reduce((s, r) => s + scoreOf(r, model()), 0) / d.picked;
  const coverage = percent(rows.length / week().eligible);
  const cards = outcomes
    ? [
        ["users", "Ranked subscribers", rows.length, coverage + " of active subscribers"],
        ["user-check", "Churners found", d.tp + " / " + d.positives, d.fn + " missed outside list"],
        ["target", "Precision", showRate(d.precision), d.picked + " contacts selected"],
        ["activity", "Recall", showRate(d.recall), d.positives + " cancellations in 30 days"],
      ]
    : [
        ["users", "Active subscribers", week().eligible, "On " + formatDay(day(), true)],
        ["scan-line", "Ranked subscribers", rows.length, coverage + " of active subscribers"],
        [
          "user-check",
          "Selected contacts",
          d.picked,
          percent(d.picked / rows.length) + " of ranked subscribers",
        ],
        [
          "activity",
          baseline() ? "Average workout drop" : "Average risk score",
          baseline() ? average.toFixed(1) : percent(average),
          "Across selected contacts",
        ],
      ];
  return `<section class="executiveStats" aria-label="Weekly metrics">${cards
    .map(
      ([glyph, label, val, detail]) =>
        `<div class="card stat"><div class="line">${label}${icon(glyph)}</div><strong>${val}</strong><small>${detail}</small></div>`,
    )
    .join("")}</section>`;
}

// Compare identical rank positions, which can refer to different people across models.
function rankDistribution(rows, count) {
  const capture = outcomes && showCapture;
  const drop = baseline() && !capture;
  const series = capture ? methods : drop ? ["baseline"] : ["boosted", "logistic"];
  const n = rows.length;
  const display = (v) => (capture ? String(v) : drop ? signed(v) : percent(v));
  const values = {};
  for (const m of series) {
    let hits = 0;
    values[m] = [...rows]
      .sort((a, b) => a.rank[m] - b.rank[m])
      .map((r) => (capture ? (hits += Number(churned(r))) : scoreOf(r, m)));
  }
  const all = Object.values(values).flat();
  const min = Math.min(0, ...all);
  const scale = capture || drop ? 1 : 0.01;
  const step = Math.max(1, Math.ceil((Math.max(0, ...all) - min) / (4 * scale))) * scale;
  const x = (i) => (100 * i) / (n - 1);
  const y = (v) => 100 - ((v - min) * 25) / step;
  const title = capture
    ? "Churners found by budget"
    : drop
      ? "Workout drop by rank"
      : "Risk score by rank";
  const ticks = [0, 1, 2, 3, 4]
    .map((i) => `<span style="bottom:${i * 25}%">${display(min + i * step)}</span>`)
    .join("");
  const tickIndices = [0];
  for (let i = 10; i <= n - 6; i += 10) tickIndices.push(i - 1);
  tickIndices.push(n - 1);
  const paths = [...series.filter((m) => m !== model()), model()]
    .map((m) => {
      const line = values[m]
        .map((v, i) => (!i ? `M0 ${y(v)}` : capture ? `H${x(i)}V${y(v)}` : `L${x(i)} ${y(v)}`))
        .join("");
      return `<g class="${m}">
    ${m === model() ? `<defs><linearGradient id="scoreFill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="var(--series)" stop-opacity=".27"/><stop offset="1" stop-color="var(--series)" stop-opacity=".02"/></linearGradient></defs><path fill="url(#scoreFill)" d="${line}L100 100H0Z"/>` : ""}
    <path vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke="var(--series)" stroke-width="${m === model() ? 2.8 : 2}" d="${line}"/></g>`;
    })
    .join("");
  const pos = x(count - 1);
  const legend = series
    .map(
      (m) =>
        `<button class="${m}" data-series="${m}" aria-pressed="${m === model()}"><i></i>${models[m]} <b>${display(values[m][count - 1])}</b></button>`,
    )
    .join("");
  const html = `<section class="card distribution">
   <div class="line"><h2>${title}</h2>${
     outcomes
       ? segments(
           "display",
           [
             ["scores", baseline() ? "Drop" : "Scores"],
             ["capture", "Found"],
           ],
           capture ? "capture" : "scores",
         )
       : `<span class="tag">${n} ranked</span>`
   }</div>
   <div class="curveLegend">${legend}</div>
   <div class="rankSurface" id="distribution" role="slider" tabindex="0" aria-label="Set contact cutoff by rank" aria-valuemin="1" aria-valuemax="${n}" aria-valuenow="${count}" style="--cut:${pos}%;--dot:${y(values[model()][count - 1])}%">
    <div class="gridlines">${ticks}</div>
    <svg viewBox="0 0 100 100" fill="none" preserveAspectRatio="none" aria-hidden="true">${paths}</svg>
    ${tickIndices.map((i) => `<span class="rankTick" style="left:${x(i)}%">${i + 1}</span>`).join("")}
    <div class="cutoff ${model()}"><b style="--offset:${pos < 10 ? 0 : pos > 90 ? -100 : -50}%">Top ${count}</b><i></i></div>
    <div id="cross" hidden></div><div id="rankTip" hidden></div>
   </div>
   <div class="plotHint">${icon("crosshair")} Click a rank or use the arrow keys to set the budget</div>
  </section>`;
  function bind() {
    const plot = $("distribution");
    const index = (e) => {
      const rect = plot.getBoundingClientRect();
      return Math.max(0, Math.min(n - 1, Math.round(((e.clientX - rect.left) * (n - 1)) / rect.width)));
    };
    plot.onpointermove = (e) => {
      const i = index(e),
        tip = $("rankTip");
      $("cross").hidden = tip.hidden = false;
      $("cross").style.left = x(i) + "%";
      tip.innerHTML =
        `<b>Rank ${i + 1}</b>` +
        series
          .map((m) => `<div class="line">${models[m]} <b>${display(values[m][i])}</b></div>`)
          .join("");
      const left = (plot.clientWidth * x(i)) / 100;
      tip.style.left =
        Math.max(
          0,
          left + 12 + tip.offsetWidth > plot.clientWidth ? left - tip.offsetWidth - 12 : left + 12,
        ) + "px";
    };
    plot.onpointerleave = () => {
      $("cross").hidden = $("rankTip").hidden = true;
    };
    plot.onclick = (e) => setBudget(index(e) + 1);
    plot.onkeydown = (e) => {
      const next = {
        ArrowRight: count + 1,
        ArrowUp: count + 1,
        ArrowLeft: count - 1,
        ArrowDown: count - 1,
        Home: 1,
        End: n,
      }[e.key];
      if (next === undefined) return;
      e.preventDefault();
      setBudget(Math.max(1, Math.min(n, next)));
      $("distribution").focus({ preventScroll: true });
    };
  }
  return { html, bind };
}

function movement(rows) {
  const group = mixScope === "selected" ? rows.filter(selected) : rows;
  let start = 0;
  const arcs = [],
    buttons = [];
  activityNames.forEach((name, i) => {
    const n = group.filter((r) => activityIndex(r) === i).length;
    const share = (n * 100) / group.length;
    if (n)
      arcs.push(
        `<circle class="mix${i}" cx="60" cy="60" r="51" pathLength="100" stroke-dasharray="${share === 100 ? 100 : share - 0.65} 100" stroke-dashoffset="${-start}"/>`,
      );
    start += share;
    buttons.push(
      `<button class="mix${i}" data-mix="${i}" ${!n ? "disabled" : ""}><i></i>${name}<b>${n}</b><span>${percent(n / group.length)}</span>${icon("chevron-right")}</button>`,
    );
  });
  return `<section class="card movement"><div class="line"><h2>Workout activity</h2>${segments(
    "scope",
    [
      ["selected", "Selected"],
      ["ranked", "All"],
    ],
    mixScope,
  )}</div>
   <p>Last two weeks vs. previous two</p>
   <div class="mixBody"><div class="mixRing"><svg viewBox="0 0 120 120" aria-hidden="true">${arcs.join("")}</svg><strong>${group.length}</strong><small>${mixScope === "selected" ? "Selected" : "Ranked"}</small></div>
   <div class="mixLegend">${buttons.join("")}</div></div>
  </section>`;
}

function brief(rows, d) {
  const choices = [];
  if (outcomes) {
    const next = rows.find((r) => !selected(r) && churned(r));
    const best = Math.max(...methods.map((m) => summary(m).hits));
    const winners = methods.filter((m) => summary(m).hits === best);
    const leaders = winners.length === 3 ? "All methods" : winners.map((m) => models[m]).join(" and ");
    choices.push([
      "compare",
      "Compare rankings",
      `${leaders} found ${best} of ${d.positives} churners at this budget.`,
    ]);
    choices.push([
      "budget",
      "Review the cutoff",
      next
        ? `The next missed churner ranked ${next.rank[model()]}. Reaching that rank took ${next.rank[model()] - d.picked} more contacts.`
        : d.tp
          ? `A list of ${rows.findLast(churned).rank[model()]} covered all ranked churners this week.`
          : "No ranked subscribers churned this week.",
    ]);
    choices.push([
      "reliability",
      "Investigate errors",
      `${d.fp} false alarms and ${d.fn} missed churners. Inspect the decisions by segment.`,
    ]);
  } else {
    const outside = rows.filter((r) => !selected(r) && r.change < 0).length;
    const agree = rows.filter((r) => methods.every((m) => r.rank[m] <= budget())).length;
    choices.push([
      "compare",
      "Check agreement",
      `All three methods picked ${agree} of the ${d.picked} selected contacts.`,
    ]);
    choices.push([
      "budget",
      "Explore the budget",
      d.picked === rows.length
        ? "Everyone ranked is selected. Try a smaller list to compare coverage."
        : `${outside} subscribers outside the list logged fewer workouts. Compare larger lists.`,
    ]);
    choices.push([
      "subscribers",
      "Inspect the top rank",
      `See how tenure and workout history relate to subscriber ${rows[0].id}’s rank.`,
    ]);
  }
  return `<section class="card insights"><h2>${icon("sparkles")} ${outcomes ? "Results to investigate" : "Suggested next steps"}</h2><div>${choices.map(([route, label, text]) => `<button data-go="${route}"><strong>${label} ${icon("arrow-right")}</strong><span>${text}</span></button>`).join("")}</div></section>`;
}

function renderExecutive() {
  const rows = ordered();
  const d = outcomes
    ? decisionStats(rows, model(), outcomes, budget())
    : { picked: Math.min(rows.length, budget()) };
  const chart = rankDistribution(rows, d.picked);
  $("visuals").innerHTML = executiveStats(rows, d) + chart.html + movement(rows) + brief(rows, d);
  chart.bind();
}
function handleExecutiveClick(e) {
  const button = e.target.closest("button");
  if (!button) return;
  const { go, mix, scope, series, display } = button.dataset;
  if (go) {
    if (go === "subscribers") profileID = ordered()[0].id;
    navigate(go);
    return;
  }
  if (mix !== undefined) {
    resetRanking();
    activitySlice = {
      name: activityNames[mix] + " · " + (mixScope === "selected" ? "Selected" : "All ranked"),
      index: Number(mix),
      selected: mixScope === "selected",
    };
    renderTable();
    document.querySelector(".rankings").scrollIntoView();
    $("rankTitle").focus({ preventScroll: true });
    return;
  }
  if (scope) mixScope = scope;
  if (series) $("model").value = series;
  if (display) showCapture = display === "capture";
  page = 0;
  render();
  const key = Object.keys(button.dataset)[0];
  document.querySelector(`[data-${key}="${button.dataset[key]}"]`)?.focus({ preventScroll: true });
}
