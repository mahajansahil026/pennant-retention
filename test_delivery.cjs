const { before, after, test } = require("node:test");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { randomBytes } = require("node:crypto");
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright-core");
const axe = require("axe-core");
const password = randomBytes(22).toString("hex");
let baseURL, browser, child;
before(async () => {
  const python =
    process.env.PENNANT_PYTHON ||
    path.join(process.env.LOCALAPPDATA, "venvs", "pennant-churn", "Scripts", "python.exe");
  const code = `import delivery, production, sys, tempfile, threading, waitress
with tempfile.TemporaryDirectory() as tmp:
    password = sys.stdin.readline().strip()
    users = {}
    for role in delivery.ROLES:
        users.update(delivery.account(role,role,password))
    server = waitress.create_server(lambda e,s: app(e,s),host='127.0.0.1',port=0)
    origin = 'http://127.0.0.1:'+str(server.effective_port)
    app = production.create_app(tmp,users,origin)
    app.testing = True
    threading.Thread(target=server.run,daemon=True).start()
    print(origin,flush=True)
    sys.stdin.readline()
    server.close()`;
  child = spawn(python, ["-B", "-c", code], { cwd: __dirname, windowsHide: true });
  let errors = "";
  child.stderr.on("data", (v) => (errors += v));
  child.stdin.write(password + "\n");
  baseURL = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error("Gateway could not start. " + errors)), 45000);
    child.once("error", reject);
    child.stdout.on("data", (v) => {
      const match = String(v).match(/http:\/\/127\.0\.0\.1:\d+/);
      if (match) {
        clearTimeout(timer);
        resolve(match[0]);
      }
    });
  });
  browser = await chromium.launch({ channel: "msedge" });
});
after(async () => {
  await browser?.close();
  if (child && child.exitCode === null) {
    const done = once(child, "exit");
    child.stdin.end();
    const [code] = await done;
    assert.equal(code, 0);
  }
});
async function page(t, role = "operator") {
  const p = await browser.newPage({ baseURL, reducedMotion: "reduce" });
  p.setDefaultTimeout(10000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (e) => {
    if (e.type() === "error" && /Content Security Policy/i.test(e.text())) errors.push(e.text());
  });
  t.after(async () => {
    await p.context().close();
    assert.deepEqual(errors, []);
  });
  await p.goto("/deployment");
  assert.equal(p.url(), baseURL + "/login");
  await p.fill("#username", role);
  await p.fill("#password", password);
  await p.click("form button");
  await p.waitForSelector("#checks .row");
  return p;
}
async function accessible(p) {
  await p.evaluate(axe.source);
  const issues = await p.evaluate(async () =>
    (await axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa"] })).violations.map((v) => [
      v.id,
      v.nodes.map((n) => n.target),
    ]),
  );
  assert.deepEqual(issues, []);
}
test("Deployment console, audit filters, degraded status and logout", async (t) => {
  const p = await page(t);
  assert.equal(await p.innerText("#status"), "Service ready");
  assert.equal(await p.innerText("#ratio"), "8 / 8");
  await p.click("#plot button:last-child");
  assert.match(await p.innerText("#bucket"), /requests/);
  await p.selectOption("#filter", "Sign-ins");
  assert.match(await p.innerText("#activity"), /Sign in/);
  await accessible(p);
  for (const width of [320, 375, 768, 820, 1280]) {
    await p.setViewportSize({ width, height: 860 });
    assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), String(width));
  }
  await p.route("**/api/deployment", (r) => r.fulfill({ status: 503, body: "{}" }), { times: 1 });
  await p.click("#refresh");
  await p.waitForSelector("#problem");
  assert.equal(await p.innerText("#status"), "Status unavailable");
  await p.click("#refresh");
  await p.waitForSelector("#status.ok");
  await p.getByRole("button", { name: "Sign out" }).click();
  await p.waitForURL("**/login");
  await accessible(p);
  assert.equal((await p.request.get("/api/weeks")).status(), 401);
});
test("Authorized navigation, scoring and early outcome block", async (t) => {
  const p = await page(t);
  for (const [path, selector] of [
    ["/", ".executiveStats"],
    ["/model-lab", "#stats strong"],
    ["/strategy", "#workspace"],
    ["/experiments", "#workspace"],
    ["/ops#service", "#score"],
  ]) {
    await p.goto(path);
    await p.waitForSelector(selector);
    await p.waitForSelector("#accountBar");
  }
  await p.click("#score");
  await p.waitForSelector("#response pre", { state: "attached" });
  const trial = JSON.parse(await p.textContent("#response pre"));
  assert.equal(trial.simulation, true);
  assert.equal(trial.prediction_id, undefined);
  await p.check("#trackScore");
  await p.click("#score");
  await p.waitForFunction(() =>
    document.querySelector("#response pre")?.textContent.includes("prediction_id"),
  );
  const result = JSON.parse(await p.textContent("#response pre"));
  assert.equal(result.risk_30d, trial.risk_30d);
  assert.match(result.prediction_id, /^[a-f0-9]{32}$/);
  await p.click("#accountBar a");
  await p.waitForSelector("#checks .row");
  await p.locator("details").first().locator("summary").click();
  await p.fill("#key", result.prediction_id);
  await p.selectOption("#result", "1");
  await p.click("#record button");
  await p.waitForFunction(() => document.querySelector("#message").textContent.includes("incomplete"));
});
test("Viewer and analyst permissions carry through to the controls", async (t) => {
  for (const role of ["viewer", "analyst"]) {
    const p = await page(t, role);
    assert.equal(await p.locator("#activity,#record").count(), 0);
    await p.goto("/ops#service");
    await p.waitForSelector("#score");
    assert.equal(await p.isDisabled("#score"), role === "viewer");
    await p.click("[data-page=registry]");
    await p.waitForSelector("#train");
    assert.ok(await p.isDisabled("#train"));
    await p.click("[data-page=monitor]");
    const review = p.locator("[data-review]").first();
    await review.waitFor();
    assert.ok(await review.isDisabled());
    assert.equal(await review.innerText(), "Operator access required");
    assert.match(await review.getAttribute("aria-label"), /^Operator access required · Mark reviewed · .+/);
    await accessible(p);
    await p.click("#accountBar form button");
    await p.waitForURL("**/login");
  }
});

test("Live AI refresh, event contract, rehearsal and mobile review", async (t) => {
  const p = await page(t);
  await p.click('[href="/live"]');
  await p.waitForSelector("#tiles article");
  await accessible(p);
  const evt = {
    event_id: "edge-001",
    subject: "test-001",
    type: "snapshot",
    observed_at: Math.floor(Date.now() / 1000) - 1,
    tenure_days: 41,
    workouts: [2, 3, 2, 3, 1, 0],
  };
  const send = () =>
    p.evaluate(
      async (e) =>
        (
          await fetch("/api/v1/events", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(e),
          })
        ).status,
      evt,
    );
  assert.equal(await send(), 201);
  assert.equal(await send(), 200);
  await p.waitForFunction(() => document.querySelector("#events").textContent.includes("snapshot"));
  await p.selectOption("#measure", "risk");
  await p.click("#bars button:has(i:not(.empty))");
  assert.match(await p.innerText("#detail"), /%/);
  await p.click("#pause");
  await p.click("#demo");
  await p.waitForSelector("#simulation", { timeout: 35000 });
  assert.match(await p.innerText("#comparison"), /Quality gate passed/);
  assert.match(await p.innerText("#history"), /Restored/);
  for (const view of ["release", "pulse", "quality"]) {
    await p.click("[data-view=" + view + "]");
    await accessible(p);
    for (const width of [320, 375, 768, 820, 1280]) {
      await p.setViewportSize({ width, height: 860 });
      assert.ok(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        view + " " + width,
      );
    }
  }
  await p.click("#signals summary >> nth=0");
  assert.match(await p.innerText("#signals"), /Cumulative distance/);
  await p.click("#back");
  await p.waitForSelector("#tiles article");
  assert.equal(await p.innerText("#tiles article:nth-child(2) strong"), "1");
});
test("Read-only live views cannot edit the registry", async (t) => {
  const p = await page(t, "viewer");
  await p.goto("/live");
  await p.waitForSelector("#tiles article");
  assert.equal(await p.locator("#demo").count(), 0);
  await p.click("[data-view=release]");
  assert.equal(await p.locator("#comparison button").count(), 0);
});

test("Intelligence charts, explanations, assistant, comparison and downloads", async (t) => {
  const p = await page(t, "viewer");
  await p.click('a[href="/intelligence"]');
  await p.waitForSelector("#kpis article");
  assert.match(await p.innerText("#kpis"), /312\.88/);
  await p.selectOption("#measure", "gain");
  await p.focus("#period");
  await p.keyboard.press("End");
  assert.match(await p.innerText("#readout"), /12/);
  await p.click("#prompts button:nth-child(2)");
  await p.waitForSelector("#answer .fact");
  assert.match(await p.innerText("#answer"), /CLV/);
  await p.click("#prompts button:last-child");
  await p.click("#answer button");
  await p.waitForFunction(() =>
    document.querySelector("#assumptions").textContent.includes("10 contacts max"),
  );
  assert.match(await p.innerText("#comparison"), /25/);
  await p.click("#pin");
  await p.click("#tune");
  await p.fill("#v-effect", "0");
  await p.fill("#v-horizon", "1");
  await p.click("#inputs button.primary");
  await p.waitForFunction(() => document.querySelector("#assumptions").textContent.includes(" 0% assumed"));
  assert.match(await p.innerText("#kpis"), /0 contacts/);
  await p.click("#restore");
  await p.waitForFunction(() => document.querySelector("#period").max === "12");
  assert.match(await p.innerText("#assumptions"), /10 contacts max/);
  await p.click("#reset");
  await p.waitForFunction(() =>
    document.querySelector("#assumptions").textContent.includes("25 contacts max"),
  );
  await p.click('[data-page="members"]');
  await p.selectOption("#include", "yes");
  assert.equal(await p.locator("#ranks tr").count(), 25);
  const pick = p.locator("#ranks button").nth(1);
  const id = await pick.innerText();
  await pick.click();
  assert.ok((await p.innerText("#profile")).includes(id));
  const link = await p.getAttribute("#profile a", "href");
  assert.ok(link.includes("id=" + id.slice(1)));
  await p.fill("#search", "9999999");
  assert.equal(await p.locator("#ranks tr").count(), 0);
  for (const button of ["csv", "brief"]) {
    const [dl] = await Promise.all([p.waitForEvent("download"), p.click("#" + button)]);
    assert.equal(await dl.failure(), null);
    assert.ok(dl.suggestedFilename().endsWith(button === "csv" ? ".csv" : ".html"));
  }
  await p.click('[data-page="governance"]');
  assert.equal(await p.locator("#review").count(), 0);
  await p.selectOption("#group", "region");
  assert.equal(await p.locator("#fairness tr").count(), 6);
  await p.goto(await p.getAttribute("#archives a", "href"));
  assert.match(await p.innerText("body"), /Live operations at generation time/);
});
test("Intelligence accessible views, narrow screens and operator review", async (t) => {
  const p = await page(t);
  await p.goto("/intelligence");
  await p.waitForSelector("#kpis article");
  for (const view of ["outlook", "members", "scenarios", "governance"]) {
    await p.click('[data-page="' + view + '"]');
    for (const width of [320, 375, 768, 1024, 1360]) {
      await p.setViewportSize({ width, height: 890 });
      assert.ok(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        view + " " + width,
      );
    }
    await accessible(p);
  }
  await p.fill("#note", "Review small groups <test>");
  p.once("dialog", (d) => d.accept());
  await p.click("#review button");
  await p.waitForSelector("#record strong");
  await p.reload();
  await p.click('[data-page="governance"]');
  assert.match(await p.innerText("#record"), /<test>/);
  await p.click("#edit");
  await accessible(p);
  await p.keyboard.press("Escape");
  await p.click('[data-page="outlook"]');
  await p.click("#split button:first-child");
  await p.waitForFunction(() => document.querySelector("#region").value === "London");
  assert.match(await p.innerText("#assumptions"), /14 eligible/);
});

test("Decision studio · controls, charts, member choices, narrow layouts and accessibility", async (t) => {
  const p = await page(t, "viewer");
  await p.click('a[href="/automation"]');
  await p.waitForSelector("#metrics strong");
  assert.match(await p.innerText("#metrics"), /9,870/);
  assert.match(await p.innerText("#insights"), /Progress check-in.*interval includes zero/);
  assert.match(await p.innerText("#mix"), /1,049/);
  assert.ok((await p.locator("#plot svg").boundingBox()).height > 210);
  assert.equal(
    await p.locator("#metrics article").evaluateAll((nodes) => new Set(nodes.map((n) => n.offsetTop)).size),
    1,
  );
  await p.selectOption("#measure", "forecast");
  assert.match(await p.innerText("#readout"), /14,228/);
  await p.focus("#cap");
  await p.keyboard.press("Home");
  await p.click("#applyCap");
  await p.waitForFunction(() => document.querySelector("#ratio").textContent === "0.0%");
  await p.click("#edit");
  await accessible(p);
  await p.fill("#v-capacity", "850");
  await p.selectOption("#mode", "restart");
  await p.selectOption("#caution", "0");
  await p.click("#inputs button.primary");
  await p.waitForFunction(() =>
    document.querySelector("#assumptions").textContent.includes("850 contacts"),
  );
  assert.match(await p.innerText("#mix"), /850/);
  await p.click("#reset");
  await p.waitForFunction(() => document.querySelector("#ratio").textContent === "25.0%");
  const [download] = await Promise.all([p.waitForEvent("download"), p.click("#brief")]);
  assert.equal(await download.failure(), null);
  for (const name of ["overview", "recommendations", "trial", "approval", "monitor"]) {
    await p.click('[data-view="' + name + '"]');
    if (name === "recommendations") {
      await p.waitForSelector("#rows button");
      await p.click("#rows tr:nth-child(2) button");
      assert.ok((await p.innerText("#detail")).includes(await p.innerText("#rows tr:nth-child(2) button")));
      await p.click("#next");
      await p.waitForFunction(() => document.querySelector("#total").textContent.startsWith("11"));
      await p.selectOption("#group", "hold");
      await p.waitForFunction(() => document.querySelector("#rows").textContent.includes("No contact"));
      await p.selectOption("#group", "all");
      await p.fill("#search", "E00825");
      await p.waitForFunction(() => document.querySelector("#total").textContent === "1–1 of 1");
      assert.match(await p.innerText("#detail"), /Inactivity/);
    }
    for (const width of [320, 375, 768, 1024, 1440]) {
      await p.setViewportSize({ width, height: 910 });
      assert.ok(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        `${name} ${width}`,
      );
    }
    await accessible(p);
  }
  assert.equal(await p.locator("#rehearse").count(), 0);
  assert.equal(await p.locator("#note").count(), 0);
  assert.match(await p.innerText("#gates"), /Mature subscribers/);
});
test("Decision studio · isolated rehearsal and dual approval across sessions", async (t) => {
  const op = await page(t),
    planner = await page(t, "analyst");
  for (const p of [op, planner]) {
    await p.goto("/automation");
    await p.click('[data-view="approval"]');
  }
  await op.click("#rehearse");
  await op.waitForSelector("#steps .pair");
  assert.equal(await op.locator("#steps .pair").count(), 5);
  assert.match(await op.innerText("#history"), /No recorded/);
  const decide = async (p, label) => {
    await p.locator("#workflow").getByRole("button", { name: label, exact: true }).waitFor();
    await p.fill("#note", "Check <small> segments");
    p.once("dialog", (d) => d.accept());
    await p.locator("#workflow").getByRole("button", { name: label, exact: true }).click();
    await p.waitForFunction(() => !document.querySelector("#app").inert);
  };
  await decide(planner, "Submit");
  await planner.waitForSelector("#history article");
  assert.match(await planner.innerText("#history"), /<small>/);
  assert.equal(await planner.locator("#workflow").getByText("Approve", { exact: true }).count(), 0);
  await op.click("#approval .refresh");
  await decide(op, "Approve");
  await op.waitForSelector("#workflow a");
  const [download] = await Promise.all([op.waitForEvent("download"), op.click("#workflow a")]);
  assert.equal(await download.failure(), null);
  assert.match(download.suggestedFilename(), /^simulation-/);
  await decide(op, "Pause");
  await op.locator("#workflow").getByText("Resume", { exact: true }).waitFor();
  assert.equal(await op.locator("#workflow a").count(), 0);
  await decide(op, "Retire");
  await op.reload();
  await op.click('[data-view="approval"]');
  assert.match(await op.innerText("#history"), /Retired/);
});

test("Command center · adaptive waves, disturbance investigation and narrow screens", async (t) => {
  const p = await page(t, "viewer");
  await p.click('a[href="/command"]');
  await p.waitForSelector("#cards strong");
  assert.match(await p.innerText("#cards"), /10,576/);
  assert.equal(await p.locator("#waveButtons button").count(), 8);
  await p.selectOption("#metric", "net");
  await p.click("#waveButtons button:first-child");
  assert.match(await p.innerText("#waveReading"), /Wave 1/);
  await p.keyboard.press("ArrowRight");
  assert.match(await p.innerText("#waveReading"), /Wave 2/);
  await p.keyboard.press("End");
  assert.match(await p.innerText("#waveReading"), /Wave 8/);
  await p.locator("#chart circle").nth(2).click();
  assert.match(await p.innerText("#waveReading"), /Wave 3/);
  await p.click("#notice button");
  await p.waitForFunction(() => document.querySelector("#health").textContent === "Review required");
  assert.equal(await p.locator("#waveButtons button").count(), 3);
  await p.click("#investigateBtn");
  assert.match(await p.innerText("#analysis"), /Inactive/);
  await p.selectOption("#inspect", "0");
  assert.match(await p.innerText("#analysis"), /No shortfall/);
  await p.click("#configure");
  await accessible(p);
  await p.fill("#budget", "0");
  await p.click("#submit");
  await p.waitForFunction(() => document.querySelector("#scope").textContent.includes("£0 budget"));
  await p.click('[data-page="overview"]');
  assert.match(await p.innerText("#chart"), /No completed/);
  const [empty] = await Promise.all([p.waitForEvent("download"), p.click("#download")]);
  const brief = require("node:fs").readFileSync(await empty.path(), "utf8");
  assert.match(brief, /Estimated incremental net unavailable/);
  assert.doesNotMatch(brief, /Estimated incremental net £0/);
  assert.match(await p.innerText("#nextStep"), /budget/i);
  await p.click("#configure");
  await p.fill("#budget", "3500");
  await p.selectOption("#shock", "no");
  await p.click("#submit");
  await p.waitForSelector("#chart svg");
  for (const tab of ["overview", "experiment", "members", "investigate", "governance"]) {
    await p.click('[data-page="' + tab + '"]');
    if (tab === "members") {
      await p.click("#next");
      await p.waitForFunction(() => document.querySelector("#range").textContent.startsWith("16"));
      await p.selectOption("#group", "unknown");
      await p.waitForFunction(() => document.querySelector("#ledger").textContent.includes("Unknown"));
      await p.selectOption("#group", "all");
      await p.fill("#search", "E00825");
      await p.waitForFunction(() => document.querySelectorAll("#ledger button").length === 1);
      assert.match(await p.innerText("#detail"), /E00825/);
    }
    for (const width of [320, 375, 768, 1024, 1440]) {
      await p.setViewportSize({ width, height: 880 });
      assert.ok(
        await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        tab + " " + width,
      );
    }
    await accessible(p);
  }
  await p.click("#saved");
  await p.waitForFunction(() => document.querySelector("#saved").getAttribute("aria-pressed") === "true");
  assert.ok(await p.isDisabled("#configure"));
  assert.equal(await p.locator("#reference").count(), 0);
});
test("Command center · approved campaign, permission, assignment and audit", async (t) => {
  const p = await page(t),
    analyst = await page(t, "analyst");
  const sign = async (page, action) => {
    await page.goto("/automation");
    await page.click('[data-view="approval"]');
    await page.fill("#note", "Campaign review test");
    page.once("dialog", (d) => d.accept());
    await page.getByRole("button", { name: action, exact: true }).click();
    await page.waitForFunction(() => !document.querySelector("#app").inert);
  };
  await sign(analyst, "Submit");
  await sign(p, "Approve");
  await p.goto("/command");
  await p.click("#saved");
  await p.waitForFunction(() => document.querySelector("#configure").textContent === "Create campaign");
  const change = async (sel, revision) => {
    p.once("dialog", (d) => d.accept());
    await p.click(sel);
    await p.waitForFunction(
      (n) => document.querySelector("#notice").textContent.includes("Revision " + n),
      revision,
    );
  };
  await p.click("#configure");
  await change("#submit", 1);
  await p.click('[data-page="members"]');
  await p.selectOption("#permission", "grant");
  await p.fill("#reference", "sample_19");
  await change("#detail button", 2);
  assert.match(await p.innerText("#detail"), /Granted/);
  const reviewer = await page(t);
  await sign(reviewer, "Pause");
  await p.fill("#search", "E00825");
  await p.waitForFunction(() => document.querySelector("#health").textContent === "Policy paused");
  assert.equal(await p.locator("#notice button.primary").count(), 0);
  await sign(reviewer, "Resume");
  await p.fill("#search", "");
  await change("#notice button.primary", 3);
  assert.match(await p.innerText("#detail"), /Pending/);
  await p.click('[data-page="governance"]');
  const [download] = await Promise.all([p.waitForEvent("download"), p.click("#events a")]);
  assert.equal(await download.failure(), null);
  await p.reload();
  await p.click("#saved");
  await p.waitForFunction(() => document.querySelector("#notice").textContent.includes("Revision 3"));
  assert.match(await p.innerText("#nextStep"), /1 pending/);
  await sign(reviewer, "Retire");
  await reviewer.waitForSelector("#error");
  assert.match(await reviewer.innerText("#error"), /feedback/);
});
test("Direct console login, persistent display mode and signed-in mobile navigation", async (t) => {
  const p = await browser.newPage({
    baseURL,
    reducedMotion: "reduce",
    viewport: { width: 375, height: 810 },
  });
  p.setDefaultTimeout(8000);
  t.after(() => p.context().close());
  await p.goto("/command");
  assert.equal(p.url(), baseURL + "/login?view=command");
  await p.click("#loginTheme");
  await accessible(p);
  await p.fill("#username", "viewer");
  await p.fill("#password", password);
  await p.click("form button");
  await p.waitForSelector("body.dark #cards strong");
  assert.equal(p.url(), baseURL + "/command");
  await p.click("#pnOpen");
  await accessible(p);
  await p.click('#pn-Enterprise a[href="/intelligence"]');
  await p.waitForSelector("body.dark #kpis");
  await p.keyboard.press("Control+k");
  await p.fill("#query", "live ai");
  await p.keyboard.press("Enter");
  await p.waitForSelector("body.dark #pulse");
  assert.equal(p.url(), baseURL + "/live");
  await p.click("#pnOpen");
  await p.click("#accountBar form button");
  await p.waitForURL("**/login");
  await p.waitForSelector("body.dark");
});
