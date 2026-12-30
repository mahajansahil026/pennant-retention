let profileID = null;

function replaceProfileRoute() {
  const route = `#subscribers/${day()}/${profileID}`;
  if (location.hash !== route) history.replaceState(null, "", route);
}

function escapeText(text) {
  const span = document.createElement("span");
  span.textContent = text;
  return span.innerHTML;
}

function caseLabel(row, method) {
  const picked = row.rank[method] <= budget();
  if (!outcomes) return picked ? "Selected" : "Outside list";
  if (churned(row)) return picked ? "Churner found" : "Missed churner";
  return picked ? "False alarm" : "Stayed outside list";
}

function profileBadge(row, method) {
  const error = outcomes && row.rank[method] <= budget() !== churned(row);
  const tone = outcomes ? (error ? "incorrect" : "correct") : "";
  return `<span class="tag ${tone}">${caseLabel(row, method)}</span>`;
}

function profileHeader(rows, row, profile) {
  const index = rows.indexOf(row);
  const options = rows.map(
    (r) => `<option value="${r.id}" ${row === r ? "selected" : ""}>Subscriber #${r.id}</option>`,
  );
  if (!row) options.unshift(`<option selected disabled>Subscriber #${profileID}</option>`);
  const score = row && (baseline() ? signed(-row.change) : percent(row.scores[model()]));
  return `<section class="card identity">
    <div class="person">
      <div class="avatar">${icon("users")}</div>
      <div class="identityText">
        <div class="pickID"><select id="subscriber" aria-label="Subscriber by rank">${options.join("")}</select>${icon("chevron-down")}</div>
        <div class="details">${
          profile
            ? `${escapeText(profile.plan)} plan · ${escapeText(profile.region)} · ${escapeText(profile.channel)}`
            : "No ranking on this Friday"
        }</div>
      </div>
      <div class="steps">
        <button id="previousMember" aria-label="Previous rank" ${index <= 0 ? "disabled" : ""}>${icon("chevron-left")}</button>
        <button id="nextMember" aria-label="Next rank" ${index === rows.length - 1 ? "disabled" : ""}>${icon("chevron-right")}</button>
      </div>
    </div>
    ${
      row
        ? `<div class="profileStats">
      <div><small>${baseline() ? "Workout drop" : "Risk score"}</small><strong>${score}</strong></div>
      <div><small>Rank</small><strong>#${index + 1} <em>/ ${rows.length}</em></strong></div>
      <div><small>Tenure</small><strong>${row.tenure} <em>days</em></strong></div>
      <div><small>${outcomes ? "30-day outcome" : "Contact list"}</small>${profileBadge(row, model())}</div>
    </div>`
        : `<p>Choose another subscriber or change the snapshot date.</p>`
    }
  </section>`;
}

function riskHistory(row) {
  const history = dates
    .filter((d) => d <= day())
    .map((d) => ({
      date: d,
      row: weeks[d].rows.find((r) => r.id === row.id),
    }))
    .filter((item) => item.row);
  const x = (i) => (history.length === 1 ? 50 : (i * 100) / (history.length - 1));
  const highest = Math.max(...history.flatMap((item) => Object.values(item.row.scores)));
  const step = Math.max(10, Math.ceil((highest * 100) / 3));
  const y = (score) => (1 - (score * 100) / (step * 3)) * 100;
  const lines = ["boosted", "logistic"]
    .map((method) => {
      const points = history.map((h, i) => `${x(i)},${y(h.row.scores[method])}`).join(" ");
      return `<polyline class="${method}" points="${points}" vector-effect="non-scaling-stroke"/>`;
    })
    .join("");
  const points = history
    .map(
      ({ date, row: r }, i) => `<button data-week="${date}" style="left:${x(i)}%"
      aria-label="${formatDay(date)}. Boosted trees ${percent(r.scores.boosted)}. Logistic regression ${percent(r.scores.logistic)}."
      aria-pressed="${date === day()}">
      <i class="boosted" style="top:${y(r.scores.boosted)}%"></i>
      <i class="logistic" style="top:${y(r.scores.logistic)}%"></i>
      <span>${formatDay(date)}</span>
    </button>`,
    )
    .join("");
  return `<section class="card riskHistory">
    <div class="line"><h2>Risk history</h2><span>${history.length === 1 ? "First saved score" : history.length + " snapshots"}</span></div>
    <div class="historyLegend">${["boosted", "logistic"]
      .map(
        (method) =>
          `<span class="${method}">${models[method]} <b>${percent(row.scores[method])}</b></span>`,
      )
      .join("")}</div>
    <div class="trend">
      <div class="gridlines">${[0, 1, 2, 3].map((n) => `<span style="bottom:${(n * 100) / 3}%">${n * step}%</span>`).join("")}</div>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${lines}</svg>
      ${points}
    </div>
    <p id="historyHint">${history.length > 1 ? "Select a Friday to review its snapshot." : "No earlier September score is available for this subscriber."}</p>
  </section>`;
}

function workoutTimeline(row, profile) {
  const data = profile.activity;
  const ceiling = Math.max(1, ...data.map((w) => w.count));
  const columns = data
    .map(({ start, count }, i) => {
      const period = i >= data.length - 2 ? "recent" : i >= data.length - 4 ? "prior" : "older";
      const end = new Date(start + "T00:00:00Z");
      end.setUTCDate(end.getUTCDate() + 6);
      const label = `${formatDay(start)} – ${formatDay(end.toISOString().slice(0, 10))} · ${count} logged workout${count === 1 ? "" : "s"}`;
      return `<button data-activity="${i}" data-hint="${label}" class="${period}">
      <span style="height:${(100 * count) / ceiling}%"><b>${count}</b></span>
      <em class="visuallyHidden">workouts for the week starting</em><small>${formatDay(start)}</small></button>`;
    })
    .join("");
  return `<section class="card workoutHistory">
    <div class="line"><h2>Workout timeline</h2><span>Joined ${formatDay(profile.signup, true)}</span></div>
    <div class="historyLegend"><span class="prior">Previous 2 weeks <b>${row.previous}</b></span>
      <span class="recent">Recent 2 weeks <b>${row.recent}</b></span>
      <b class="changeChip">${signed(row.change)} change</b>
    </div>
    <div class="workoutBars">${columns}</div>
    <p id="workoutHint" aria-live="polite">Dates mark the start of each completed week.</p>
  </section>`;
}

function explanation(row, profile) {
  if (baseline())
    return `<section class="card why">
    <h2>Why this rank?</h2>
    <div class="dropFormula">
      <div><strong>${row.previous}</strong>Previous two weeks</div> −
      <div><strong>${row.recent}</strong>Recent two weeks</div> =
      <div><strong>${signed(-row.change)}</strong>Workout drop</div>
    </div>
    <p>${row.change === 0 ? "Activity was flat." : `Workouts ${row.change > 0 ? "rose" : "fell"} by ${Math.abs(row.change)}.`}
    Larger drops rank first. Lower subscriber IDs come first when changes tie.</p>
  </section>`;
  const factors = profile.factors[model()];
  const inputs = [
    ["Tenure", row.tenure + " days"],
    ["Previous 2 weeks", row.previous + (row.previous === 1 ? " workout" : " workouts")],
    ["Recent 2 weeks", row.recent + (row.recent === 1 ? " workout" : " workouts")],
  ];
  const items = factors.impacts
    .map((effect, i) => ({ effect, label: inputs[i][0], value: inputs[i][1] }))
    .sort((a, b) => Math.abs(b.effect) - Math.abs(a.effect));
  const scale = Math.max(...items.map((item) => Math.abs(item.effect)), 0.001);
  const drivers = items
    .map(({ label, value, effect }) => {
      const rounded = Number((effect * 100).toFixed(2));
      return `<div class="driver ${rounded > 0 ? "raises" : "lowers"}">
      <span>${label}<small>${value}</small></span>
      <div class="effectTrack"><i style="width:${(Math.abs(effect) * 50) / scale}%"></i></div>
      <b>${signed(rounded)} pp</b>
    </div>`;
    })
    .join("");
  const top = items[0];
  const direction = top.effect > 0 ? "raised" : "lowered";
  const description =
    top.label === "Tenure"
      ? `A tenure of ${top.value}`
      : `Logging ${top.value} in the ${top.label.toLowerCase()}`;
  return `<section class="card why">
    <div class="line"><h2>What shaped the score?</h2><span>${models[model()]}</span></div>
    <div class="scoreSummary">Training average <b>${percent(factors.reference)}</b> <span>→</span> Subscriber <b>${percent(row.scores[model()])}</b></div>
    ${drivers}
    <p>${description} ${direction} the model score by ${Math.abs(top.effect * 100).toFixed(2)} percentage points (pp) relative to the training average. Workout contributions include the change in activity.</p>
  </section>`;
}

function decisionCard(row) {
  const methods = Object.keys(models)
    .map(
      (
        method,
      ) => `<button class="decision ${method}" data-decision="${method}" aria-pressed="${method === model()}">
    <span>${models[method]}</span><b>#${row.rank[method]}</b>${profileBadge(row, method)}</button>`,
    )
    .join("");
  const gap = row.rank[model()] - budget();
  const result = outcomes
    ? churned(row)
      ? "Cancelled within 30 days."
      : "Stayed through " + formatDay(week().end) + "."
    : "";
  return `<section class="card decisions">
    <div class="line"><h2>Ranking by model</h2><span>Top ${Math.min(budget(), week().rows.length)}</span></div>
    <div class="decisionRows">${methods}</div>
    <p>${result} ${gap > 0 ? `Add ${gap} contact${gap === 1 ? "" : "s"} to include this subscriber.` : "This subscriber is on the selected model’s contact list."}</p>
    ${gap > 0 ? `<button id="include">Set budget to ${row.rank[model()]} ${icon("chevron-right")}</button>` : ""}
  </section>`;
}

function renderProfile() {
  const rows = ordered();
  if (profileID === null) profileID = rows[0].id;
  replaceProfileRoute();
  const row = rows.find((r) => r.id === profileID);
  const profile = week().profiles[profileID];
  $("visuals").innerHTML =
    profileHeader(rows, row, profile) +
    (row
      ? riskHistory(row) + workoutTimeline(row, profile) + explanation(row, profile) + decisionCard(row)
      : "");
  $("subscriber").onchange = (event) => showSubscriber(Number(event.target.value), "subscriber");
  $("previousMember").onclick = () => showSubscriber(rows[rows.indexOf(row) - 1].id, "previousMember");
  $("nextMember").onclick = () => showSubscriber(rows[rows.indexOf(row) + 1].id, "nextMember");
  if (!row) return;
  for (const button of document.querySelectorAll("[data-week], [data-activity]")) {
    const hint = $(button.dataset.week ? "historyHint" : "workoutHint");
    const original = hint.textContent;
    button.onpointerenter = button.onfocus = () => {
      hint.textContent = button.dataset.hint || button.getAttribute("aria-label");
    };
    button.onpointerleave = button.onblur = () => {
      hint.textContent = original;
    };
  }
}

function showSubscriber(id, focus) {
  profileID = id;
  renderProfile();
  updateStrategyLink();
  updateTour();
  $(focus).focus({ preventScroll: true });
}

function handleProfileClick(event) {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.week && button.dataset.week !== day()) {
    changeWeek(dates.indexOf(button.dataset.week));
    document.querySelector('[data-week][aria-pressed="true"]').focus({ preventScroll: true });
  }
  if (button.dataset.activity) {
    $("workoutHint").textContent = button.dataset.hint;
  }
  if (button.dataset.decision) {
    $("model").value = button.dataset.decision;
    page = 0;
    render();
    document.querySelector('[data-decision][aria-pressed="true"]').focus({ preventScroll: true });
  }
  if (button.id === "include") {
    setBudget(week().rows.find((row) => row.id === profileID).rank[model()]);
    $("budget").focus();
  }
}
