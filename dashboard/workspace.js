let tourState = null;
let tourIndex = 0;
function resetRanking() {
  filter = "All";
  page = 0;
  $("search").value = "";
  activitySlice = auditSlice = null;
}

function navigate(tab) {
  if (view === tab) {
    window.scrollTo(0, 0);
    return;
  }
  const route = tab === "budget" ? "budget-explorer" : tab;
  history[tourState ? "replaceState" : "pushState"](null, "", "#" + route);
  resetRanking();
  syncView();
  document.querySelector("h1").focus({ preventScroll: true });
}

const tourSteps = [
  [
    "overview",
    "Define the decision",
    "Who should receive the 25 available contacts? Only subscribers with comparable workout histories can be ranked.",
  ],
  [
    "replay",
    "Freeze the contact list",
    "Scores use completed weeks through September 18. Reveal the following 30 days to measure the list against cancellations.",
  ],
  [
    "compare",
    "Benchmark the models",
    () =>
      `Boosted trees found ${summary("boosted").hits}, logistic regression found ${summary("logistic").hits} and workout drop found ${summary("baseline").hits}. Each had the same 25 slots.`,
  ],
  [
    "budget",
    "Test the trade-off",
    () =>
      `Expanding to 50 contacts added ${summary("boosted", 50).hits - summary("boosted").hits} churners. The recall curve shows where each extra contact helped.`,
  ],
  [
    "reliability",
    "Check the errors",
    () => {
      const d = decisionStats(week().rows, model(), outcomes, budget());
      return `${d.tp} hits, ${d.fp} false alarms and ${d.fn} misses. Inspect the matrix, then compare predicted risk with observed churn below.`;
    },
  ],
  [
    "subscribers",
    "Explain one decision",
    () => {
      const row = week().rows.find((r) => r.id === profileID);
      const alternative = methods.find((m) => row.rank[m] <= budget());
      const comparison = alternative
        ? `${models[alternative]} put this subscriber at rank ${row.rank[alternative]}.`
        : "All three methods left this subscriber outside the list.";
      return `Subscriber ${profileID} ranked ${row.rank.boosted} for boosted trees. ${caseLabel(row, "boosted")}. ${comparison} Review the score explanation below.`;
    },
  ],
  [
    "overview",
    "Close with the limitation",
    "This is one simulated week. Compare the other Fridays before choosing a model. A controlled outreach experiment would be needed to estimate retention impact.",
  ],
];
const demoDate = "2026-09-18";
function startWalkthrough() {
  if (tourState || request) return;
  tourState = {
    url: location.href,
    day: day(),
    model: model(),
    budget: budget(),
    outcomes,
    profileID,
    filter,
    page,
    search: $("search").value,
    metric,
    increment,
    recallTarget,
    auditCurve,
    auditGroup,
    auditSlice,
    activitySlice,
    mixScope,
    showCapture,
    scroll: scrollY,
  };
  $("tour").hidden = false;
  moveTour(0);
}
function exitWalkthrough() {
  const saved = tourState;
  if (!saved) return;
  tourState = null;
  request?.abort();
  request = null;
  $("tour").hidden = true;
  $("error").hidden = true;
  history.replaceState(null, "", saved.url);
  $("date").value = saved.day;
  $("model").value = saved.model;
  $("budget").value = saved.budget;
  $("search").value = saved.search;
  ({
    outcomes,
    profileID,
    filter,
    metric,
    increment,
    recallTarget,
    auditCurve,
    auditGroup,
    mixScope,
    showCapture,
  } = saved);
  syncView();
  ({ auditSlice, activitySlice, page } = saved);
  renderTable();
  $("startTour").focus({ preventScroll: true });
  window.scrollTo(0, saved.scroll);
}
function tourMatches() {
  return (
    view === tourSteps[tourIndex][0] &&
    day() === demoDate &&
    model() === "boosted" &&
    budget() === 25 &&
    Boolean(outcomes) === tourIndex >= 2 &&
    (view !== "subscribers" || profileID === tourState.example)
  );
}
function updateTour() {
  $("startTour").disabled = !!(request || tourState) || !dates.includes(demoDate);
  if (!tourState) return;
  const [, title, note] = tourSteps[tourIndex];
  const match = tourMatches();
  const text = match
    ? typeof note === "function"
      ? note()
      : note
    : "You’re exploring another setting. Resume to return to this example.";
  $("script").innerHTML =
    `<div><span>${tourIndex + 1} / ${tourSteps.length}</span> ${title}</div><p>${text}</p>`;
  $("tour").style.setProperty("--progress", (100 * (tourIndex + 1)) / tourSteps.length + "%");
  $("tourBack").disabled = !!request || !tourIndex;
  $("tourNext").disabled = !!request;
  const next = request
    ? "Loading…"
    : !match
      ? "Resume"
      : tourIndex === 1
        ? "Reveal & compare"
        : tourIndex === tourSteps.length - 1
          ? "Finish"
          : "Next";
  $("tourNext").innerHTML = next + icon("chevron-right");
}
async function moveTour(index) {
  if (!tourState || request) return;
  if (index === tourSteps.length) {
    exitWalkthrough();
    return;
  }
  if (index < 0) return;
  if (index >= 2 && (!outcomes || day() !== demoDate)) {
    // A changed week or reset must never silently reveal a fresh outcome window.
    if (tourIndex !== 1 || !tourMatches()) {
      moveTour(1);
      return;
    }
    const active = tourState;
    await reveal();
    if (!outcomes || tourState !== active || day() !== demoDate) return;
  }
  if (index < 2) outcomes = null;
  $("error").hidden = true;
  $("date").value = demoDate;
  $("budget").value = 25;
  $("model").value = "boosted";
  metric = index === 3 ? "recall" : "hits";
  increment = 25;
  recallTarget = 80;
  auditCurve = "roc";
  auditGroup = "tenure";
  mixScope = "selected";
  showCapture = true;
  const [tab] = tourSteps[index];
  if (tab === "subscribers") {
    const rows = ordered();
    profileID = (rows.findLast((r) => !selected(r) && churned(r)) ?? rows[0]).id;
    tourState.example = profileID;
  }
  resetRanking();
  tourIndex = index;
  history.replaceState(null, "", "#" + (tab === "budget" ? "budget-explorer" : tab));
  syncView();
  $("tourNext").focus({ preventScroll: true });
  // Bring the example into view below the sticky narration on smaller displays.
  if (innerWidth <= 720 || innerHeight < 760) {
    const target = index === 1 ? document.querySelector(".intro") : $("visuals");
    window.scrollBy(0, target.getBoundingClientRect().top - $("tour").offsetHeight - 12);
  }
}

function setupWorkspace() {
  $("startTour").onclick = startWalkthrough;
  $("tourNext").onclick = () => moveTour(tourIndex + (tourMatches() ? 1 : 0));
  $("tourBack").onclick = () => moveTour(tourIndex - 1);
  $("tourExit").onclick = exitWalkthrough;
  window.Pennant.searchSubscribers(
    () => ordered().map((r) => ({ id: r.id, rank: r.rank[model()] })),
    () => formatDay(day(), true) + " · " + models[model()],
    (id) => {
      profileID = id;
      if (view !== "subscribers") navigate("subscribers");
      else {
        render();
        window.scrollTo(0, 0);
        $("subscriber").focus({ preventScroll: true });
      }
    },
  );
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && tourState && !document.querySelector("dialog[open]")) exitWalkthrough();
  });
  new ResizeObserver(
    () => (document.documentElement.style.scrollPaddingTop = $("tour").offsetHeight + 12 + "px"),
  ).observe($("tour"));
}
