// One navigation model for the local replay and authenticated console.
(() => {
  "use strict";
  const byId = (id) => document.getElementById(id);
  const body = document.body;
  const path = location.pathname.replace(/\.html$/, "").replace(/^\/index$/, "/");
  const home = path === "/";
  const signedIn = !!body.dataset.role;
  const privatePath = (route) => (signedIn ? route : "http://127.0.0.1:8515" + route);
  const glyph = (name) =>
    `<svg class="pn-icon" aria-hidden="true"><use href="/icons.svg?v=20#${name}"></use></svg>`;
  const action = (id, label, icon) =>
    `<button type="button" id="${id}" title="${label}" aria-label="${label}">${glyph(icon)}</button>`;
  const primary = [
    ["Overview", "layout-dashboard", "/#overview", "overview", "dashboard executive"],
    ["Predictions", "history", "/#replay", "replay", "rankings churn historical replay"],
    ["Subscribers", "users", "/#subscribers", "subscribers", "customer intelligence profiles"],
    ["Retention", "target", "/strategy", "", "strategy risk explanations scenarios ROI"],
    ["Experiments", "layers", "/experiments", "", "uplift campaigns trial A/B"],
    ["Decisions", "sparkles", privatePath("/automation"), "", "AI automation approval"],
    ["ML operations", "activity", "/ops", "", "monitoring drift registry prediction API mlops"],
  ];
  const analysis = [
    ["Budget explorer", "chart-no-axes-combined", "/#budget-explorer", "budget", "contacts capacity"],
    ["Model comparison", "chart-column", "/#compare", "compare", "accuracy"],
    ["Reliability", "crosshair", "/#reliability", "reliability", "errors calibration"],
    ["Model lab", "scan-line", "/model-lab", "", "validation research results"],
  ];
  const consoleLinks = [
    ["Intelligence", "panels-top-left", privatePath("/intelligence"), "", "executive reports assistant"],
    ["Campaign command", "user-check", privatePath("/command"), "", "orchestration consent investigations"],
    ["Live AI", "activity", privatePath("/live"), "", "real time stream"],
  ];
  function link([label, icon, href, tab]) {
    const content = glyph(icon) + "<span>" + label + "</span>";
    if (home && tab) return `<button id="${tab}Tab" aria-pressed="false">${content}</button>`;
    if (home && href === "/model-lab") return `<button id="lab" aria-haspopup="dialog">${content}</button>`;
    const current = href === path ? ' aria-current="page"' : "";
    const attrs =
      home && href === "/strategy"
        ? ' id="strategyLink" target="_blank" rel="noopener"'
        : home && href === "/ops"
          ? ' class="opsLink" aria-haspopup="dialog"'
          : "";
    return `<a href="${href}"${current}${attrs}>${content}${href.startsWith("http") ? glyph("arrow-up-right") : ""}</a>`;
  }
  function group(label, entries, expanded) {
    return `<button class="pn-group" aria-expanded="${expanded}" aria-controls="pn-${label}">${label}${glyph("chevron-down")}</button>
      <div id="pn-${label}" class="pn-links" ${expanded ? "" : "hidden"}>${entries.map(link).join("")}</div>`;
  }
  const title = document.title.split(" · ").at(-1);
  const account = byId("accountBar");
  const pageTools = byId("pageTools");
  const lab = path === "/model-lab";
  if (lab) document.querySelector("body > header")?.remove();
  const tour = home
    ? `<div class="pn-tour">
    <svg viewBox="0 0 200 48" preserveAspectRatio="none" aria-hidden="true">${Array.from({ length: 12 }, (_, i) => `<path d="M-10 ${2 + i * 3} C48 ${68 - i * 3} 125 ${-40 + i * 6} 210 ${18 + i * 3}"/>`).join("")}</svg>
    <b>Interview mode</b><span>7 steps · Guided replay</span>
    <button id="startTour" disabled>${glyph("play")}Start walkthrough</button></div>`
    : "";
  const mobile = matchMedia("(max-width: 1100px)");
  const activeConsole =
    consoleLinks.some(([, , url]) => url === path) || path === "/deployment" || path === "/automation";
  body.classList.add("pn-workspace");
  if (lab) body.classList.add("pn-lab");
  if (signedIn && activeConsole) body.classList.add("pn-console");
  body.insertAdjacentHTML(
    "afterbegin",
    `
    <button id="pnSkip">Skip to content</button>
    <aside id="pnRail" aria-label="Workspace sidebar">
      <div class="pn-brand"><a href="/" aria-label="Pennant home"><i aria-hidden="true"><i></i><i></i><i></i></i>Pennant</a>${action("pnClose", "Close menu", "x")}</div>
      <div role="navigation" aria-label="Workspace">
        <div class="pn-section">Workspace</div>
        <div class="pn-links" id="pnPrimary">${primary.map(link).join("")}</div>
        ${group("Analysis", analysis, home || lab)}
        ${signedIn ? group("Enterprise", consoleLinks, activeConsole) : ""}
      </div>
      <div class="pn-bottom">${tour}
        ${!signedIn ? '<a class="pn-console-link" href="' + privatePath("/deployment") + '">' + glyph("database") + "Private console" + glyph("arrow-up-right") + "</a>" : ""}
      </div>
    </aside>
    <header id="pnHeader"><div class="pn-inner">
      <button id="pnOpen" aria-label="Open menu" aria-haspopup="dialog"><svg class="pn-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M3 5h18M3 12h18M3 19h18"/></svg></button>
      <span class="pn-mobile-name">Pennant</span><div class="pn-crumb"><span>${home ? "Retention analytics" : title}</span>${pageTools ? glyph("chevron-right") : ""}<b id="${home ? "breadcrumb" : "crumb"}"></b></div>
      <span class="pn-dataset">Simulated data</span><div class="pn-tools">
        <button id="openFinder"  title="Search workspace" aria-keyshortcuts="Control+k Meta+k /">${glyph("search")}<span>Search workspace</span> <kbd aria-hidden="true">Ctrl K</kbd></button>
        ${action("pnKeys", "Keyboard shortcuts", "info")}
        ${action("theme", "Switch to dark mode", "moon")}
      </div>
    </div></header>`,
  );
  if (pageTools) byId("pnKeys").before(pageTools);
  if (account) {
    document.querySelector(".pn-bottom").append(account);
    if (path === "/deployment") account.querySelector("a").setAttribute("aria-current", "page");
  }
  body.insertAdjacentHTML(
    "beforeend",
    `
    <dialog id="pnDrawer" aria-label="Navigation"></dialog>
    <dialog id="finder" aria-labelledby="finderTitle">
      <div class="pn-dialog-title"><h2 id="finderTitle">Search workspace</h2>${action("closeFinder", "Close search", "x")}</div>
      <input id="query" type="search" aria-label="Page or subscriber ID" placeholder="Search pages or enter a subscriber ID" autocomplete="off">
      <p id="finderDate"></p><div id="matches"></div>
      <div class="pn-tips">↑ ↓ Move &nbsp; · &nbsp; Enter Open &nbsp; · &nbsp; Esc Close</div>
    </dialog>
    <dialog id="pnShortcuts" aria-labelledby="pnKeysTitle">
      <div class="pn-dialog-title"><h2 id="pnKeysTitle">Keyboard shortcuts</h2>${action("pnKeysClose", "Close shortcuts", "x")}</div>
      <p>Search pages and subscribers <kbd>Ctrl / ⌘ K</kbd></p>
      <p>Open search <kbd>/</kbd></p><p>Choose a result <kbd>↑ ↓ Enter</kbd></p>
      <p>Close a dialog or walkthrough <kbd>Esc</kbd></p><p>Show shortcuts <kbd>?</kbd></p>
    </dialog>`,
  );
  const rail = byId("pnRail"),
    drawer = byId("pnDrawer");
  const focusContent = () => {
    const main = document.querySelector("main");
    main.tabIndex = -1;
    main.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  };
  byId("pnSkip").onclick = focusContent;
  function placeRail() {
    drawer.close();
    if (mobile.matches) drawer.append(rail);
    else byId("pnHeader").before(rail);
  }
  placeRail();
  mobile.addEventListener("change", placeRail);
  byId("pnOpen").onclick = () => drawer.showModal();
  byId("pnClose").onclick = () => drawer.close();
  drawer.onclick = (e) => {
    if (e.target === drawer) drawer.close();
  };
  function expand(button, open) {
    button.setAttribute("aria-expanded", String(open));
    byId(button.getAttribute("aria-controls")).hidden = !open;
  }
  rail.addEventListener(
    "click",
    (event) => {
      const target = event.target.closest("button,a");
      if (!target) return;
      if (target.matches(".pn-group")) expand(target, target.getAttribute("aria-expanded") !== "true");
      else if (drawer.open) drawer.close();
    },
    true,
  );
  if (home) {
    const analysisPanel = byId("pn-Analysis");
    // Reveal a newly selected analysis page, but respect a manual collapse on rerender.
    new MutationObserver((changes) => {
      if (changes.some(({ target, oldValue }) => oldValue !== "true" && target.ariaPressed === "true"))
        expand(rail.querySelector('[aria-controls="pn-Analysis"]'), true);
    }).observe(analysisPanel, {
      subtree: true,
      attributes: true,
      attributeOldValue: true,
      attributeFilter: ["aria-pressed"],
    });
  }

  const key = "pennant.theme";
  function paint(dark) {
    body.classList.toggle("dark", dark);
    const label = dark ? "Switch to light mode" : "Switch to dark mode";
    byId("theme").title = label;
    byId("theme").setAttribute("aria-label", label);
    byId("theme").innerHTML = glyph(dark ? "sun" : "moon");
    window.dispatchEvent(new Event("pennant-theme"));
  }
  let preference;
  try {
    preference = localStorage.getItem(key);
  } catch {}
  paint(new URLSearchParams(location.search).get("theme") === "dark" || preference === "dark");
  byId("theme").onclick = () => {
    paint(!body.classList.contains("dark"));
    try {
      localStorage.setItem(key, body.classList.contains("dark") ? "dark" : "light");
    } catch {}
  };
  window.addEventListener("storage", (e) => {
    if (e.key === key) paint(e.newValue === "dark");
  });

  const finder = byId("finder"),
    input = byId("query"),
    results = byId("matches");
  const pages = [
    ...primary,
    ...analysis,
    ...consoleLinks,
    ["Deployment", "database", privatePath("/deployment"), "", "console"],
  ];
  let localPeople,
    remote,
    revision = 0;
  window.Pennant = {
    searchSubscribers(rows, description, choose) {
      localPeople = { rows, description, choose };
    },
  };
  function result(name, icon, detail, choose) {
    const b = document.createElement("button");
    b.innerHTML = glyph(icon) + "<span></span><small></small>";
    b.querySelector("span").textContent = name;
    b.querySelector("small").textContent = detail;
    b.onclick = () => {
      finder.close();
      choose();
    };
    results.append(b);
  }
  function message(t) {
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    status.textContent = t;
    results.replaceChildren(status);
  }
  async function search() {
    const current = ++revision;
    const term = input.value.trim().toLowerCase().replace(/^#/, "");
    results.replaceChildren();
    results.scrollTop = 0;
    const numeric = /^\d+$/.test(term);
    const hint = byId("finderDate");
    hint.textContent = "Pages";
    if (!numeric)
      for (const entry of pages) {
        const [name, icon, href, tab, tags] = entry;
        if (!term.split(/\s+/).every((word) => (name + " " + tags).toLowerCase().includes(word))) continue;
        const item =
          home && tab
            ? byId(tab + "Tab")
            : [...rail.querySelectorAll(".pn-links a,.pn-links button")].find(
                (n) => n.textContent.trim() === name,
              );
        const guard = home && (href === "/model-lab" || href === "/ops");
        result(name, icon, guard ? "Review outcomes" : href.startsWith("http") ? "Sign in" : "Page", () => {
          if (item && (!tab || localPeople)) item.click();
          else location.assign(href);
        });
      }
    if (localPeople && (numeric || !term)) {
      const rows = localPeople.rows().filter((r) => String(r.id).includes(term));
      const cohort = localPeople.description();
      if (numeric) hint.textContent = cohort;
      else {
        const label = document.createElement("p");
        label.textContent = cohort;
        results.append(label);
      }
      for (const r of rows)
        result("Subscriber " + r.id, "users", "Rank " + r.rank, () => localPeople.choose(r.id));
    } else if (numeric && !home) {
      hint.textContent = "Subscribers · latest ranked Friday per person";
      try {
        if (!remote) {
          message("Searching September rankings…");
          remote = fetch("/api/weeks")
            .then(async (response) => {
              if (!response.ok) throw Error();
              const weeks = await response.json(),
                people = new Map();
              for (const date of Object.keys(weeks).sort())
                for (const row of weeks[date].rows) people.set(row.id, date);
              return people;
            })
            .catch((error) => {
              remote = null;
              throw error;
            });
        }
        const people = await remote;
        if (current !== revision) return;
        results.replaceChildren();
        for (const [id, date] of people)
          if (String(id).includes(term))
            result("Subscriber " + id, "users", date, () =>
              location.assign("/#subscribers/" + date + "/" + id),
            );
      } catch {
        if (current === revision) message("Rankings unavailable. Edit your search to retry.");
        return;
      }
    }
    if (!results.querySelector("button"))
      message(
        numeric
          ? home
            ? localPeople
              ? "No matching subscriber this Friday. Try another ID or snapshot."
              : "Waiting for rankings. Retry after the dashboard loads."
            : "No September subscriber matches this ID."
          : "No matching pages. Try a page name or numeric ID.",
      );
  }
  function openSearch() {
    input.value = "";
    search();
    finder.showModal();
    input.focus();
  }
  byId("openFinder").onclick = openSearch;
  byId("closeFinder").onclick = () => finder.close();
  input.oninput = search;
  finder.onclose = () => {
    if (!finder.open) revision++;
  };
  finder.onkeydown = (e) => {
    if (e.isComposing) return;
    if (e.key === "Escape") {
      // Search inputs normally clear first. Close only this dialog, even during the tour.
      e.preventDefault();
      e.stopPropagation();
      finder.close();
      return;
    }
    if (e.key === "Enter" && e.target === input) {
      e.preventDefault();
      results.querySelector("button")?.click();
    }
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const items = [input, ...results.querySelectorAll("button")];
      items[items.indexOf(e.target) + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
    }
  };
  byId("pnKeys").onclick = () => byId("pnShortcuts").showModal();
  byId("pnKeysClose").onclick = () => byId("pnShortcuts").close();
  document.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || e.isComposing || document.querySelector("dialog[open]")) return;
    const shortcut = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k";
    if (
      !shortcut &&
      (e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input,select,textarea,[contenteditable]"))
    )
      return;
    if (shortcut || e.key === "/") {
      e.preventDefault();
      openSearch();
    } else if (e.key === "?") {
      e.preventDefault();
      byId("pnKeys").click();
    }
  });
})();
