const { before, after, test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright-core");
const baseURL = process.env.PENNANT_TEST_URL || "http://127.0.0.1:8501";
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge" });
});
after(async () => {
  await browser?.close();
});
async function open(t, url) {
  const p = await browser.newPage({ baseURL, reducedMotion: "reduce" });
  const errors = [];
  p.setDefaultTimeout(8000);
  p.on("pageerror", (e) => errors.push(e.message));
  t.after(async () => {
    await p.context().close();
    assert.deepEqual(errors, []);
  });
  await p.goto(url);
  await p.waitForSelector(url === "/model-lab" ? "#stats" : "#workspace");
  return p;
}
test("Late outcome responses cannot reveal or overwrite another week", async (t) => {
  const p = await open(t, "/");
  await p.evaluate(() => {
    const nativeFetch = window.fetch;
    window.fetch = async (url, options) => {
      if (!url.includes("outcomes/2026-09-04")) return nativeFetch(url, options);
      const reply = await nativeFetch(url);
      await new Promise((resolve) => (window.resumeFirst = resolve));
      return reply;
    };
  });
  await p.click("#reveal");
  await p.waitForFunction(() => window.resumeFirst !== undefined);
  await p.selectOption("#date", "2026-09-18");
  assert.match(await p.innerText("#status"), /hidden/);
  await p.click("#reveal");
  await p.waitForFunction(() => document.querySelector("#reveal").innerText.includes("Reset"));
  const visible = await p.innerText("#visuals");
  await p.evaluate(() => window.resumeFirst());
  await p.evaluate(
    () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  );
  assert.equal(await p.innerText("#visuals"), visible);
  assert.equal(await p.inputValue("#date"), "2026-09-18");
  await p.click("#reveal");
  assert.match(await p.innerText("#status"), /hidden/);
});
test("Out-of-range or malformed links fall back to the 25-contact plan", async (t) => {
  const p = await open(t, "/strategy?budget=oops#plan");
  for (const budget of ["oops", "0", "12.5", "101", "1", "100"]) {
    await p.goto("/strategy?budget=" + budget + "#plan");
    await p.waitForSelector("#workspace");
    assert.equal(await p.inputValue("#capacity"), ["1", "100"].includes(budget) ? budget : "25");
  }
});
test("A delayed import cannot replace a different tab or export assignments under a campaign name", async (t) => {
  const p = await open(t, "/experiments#design");
  await p.click("#lock");
  await p.waitForSelector("#upload");
  const line = await p.evaluate(() => {
    const prev = File.prototype.text;
    File.prototype.text = async function () {
      await new Promise((resolve) => (window.finishReading = resolve));
      return prev.call(this);
    };
    const account = document.body.dataset.account;
    const plan = JSON.parse(localStorage.getItem("pennant.experiment.v1" + (account ? "." + account : "")));
    const r = plan.rows[0];
    return (
      "plan_id,snapshot_date,subscriber_id,assignment,retained_30d\n" +
      [plan.key, plan.date, r.id, r.arm, 1].join(",")
    );
  });
  await p.setInputFiles("#upload", { name: "test.csv", mimeType: "text/csv", buffer: Buffer.from(line) });
  await p.click("[data-page=campaigns]");
  await p.waitForSelector("#timeline");
  await p.evaluate(() => window.finishReading());
  await p.waitForFunction(() => document.getElementById("message").textContent.includes("complete"));
  assert.equal(await p.locator("#timeline").count(), 1);
  const waiting = p.waitForEvent("download");
  await p.click("#download");
  const csv = fs.readFileSync(await (await waiting).path(), "utf8");
  assert.match(csv, /^source,synthetic_id,/);
  assert.doesNotMatch(csv, /plan_id/);
  await p.click("[data-page=design]");
  await p.waitForSelector("#locked");
  assert.match(await p.innerText("#results"), /1 of 58 complete/);
});
const areas = [
  ["/", ["overview", "replay", "compare", "budget", "subscribers", "reliability"]],
  ["/model-lab", ["results", "calibration", "drift", "validation"]],
  ["/strategy", ["explain", "simulate", "segments", "plan"]],
  ["/experiments", ["campaigns", "uplift", "optimize", "design"]],
  ["/ops", ["monitor", "drift", "registry", "service", "policy", "audit"]],
];
for (const [url, tabs] of areas) {
  test("Layout and accessibility · " + url, async (t) => {
    const p = await open(t, url);
    await p.evaluate(require("axe-core").source);
    await p.evaluate(() => document.fonts.ready);
    if (url === "/") {
      await p.click("#reveal");
      await p.waitForFunction(() => document.querySelector("#reveal").innerText.includes("Reset"));
    }
    for (const tab of tabs) {
      const btn =
        url === "/"
          ? "#" + tab + "Tab"
          : url === "/model-lab"
            ? "[data-tab=" + tab + "]"
            : "[data-page=" + tab + "]";
      await p.click(btn);
      await p.waitForSelector(btn + "[aria-pressed=true]");
      for (const width of [320, 375, 720, 721, 960, 961, 1101, 1440]) {
        await p.setViewportSize({ width, height: 870 });
        const issues = await p.evaluate(() =>
          [...document.querySelectorAll("body,nav,.top,.tools,.intro,.card,.stat,.matrix,.alertRow")]
            .filter((el) => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
            .map((el) => el.id || el.className || el.tagName),
        );
        assert.deepEqual(issues, [], tab + " at " + width + ": " + issues);
        if (width === 320 || width === 1440) {
          if (
            await p.locator("body").evaluate((b) => b.classList.contains("dark") !== (innerWidth === 320))
          )
            await p.click("#theme");
          const errors = await p.evaluate(async () =>
            (
              await axe.run(document, {
                runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
              })
            ).violations.map((v) => [v.id, v.nodes[0].target, v.nodes[0].failureSummary]),
          );
          assert.deepEqual(errors, [], tab + " at " + width + " " + JSON.stringify(errors));
        }
      }
    }
  });
}
test("Workspace search protects outcome prompts, keyboard navigation and mobile focus", async (t) => {
  const p = await open(t, "/");
  assert.equal(await p.locator("#pnPrimary > *").count(), 7);
  const responses = [];
  p.on("request", (req) => responses.push(new URL(req.url()).pathname));
  await p.keyboard.press("/");
  await p.fill("#query", "model lab");
  await p.keyboard.press("Enter");
  await p.waitForSelector("#labPrompt[open]");
  await p.click("#cancelLab");
  assert.ok(!responses.some((path) => path.startsWith("/api/outcomes") || path === "/model-lab"));
  await p.keyboard.press("?");
  await p.waitForSelector("#pnShortcuts[open]");
  await p.keyboard.press("Escape");
    await p.keyboard.press("Control+k");
    await p.fill("#query", "model");
    await p.keyboard.press("Escape");
    assert.ok(await p.isHidden("#finder"));
  await p.keyboard.press("Control+k");
  await p.fill("#query", "budget");
  await p.keyboard.press("ArrowDown");
  await p.keyboard.press("Enter");
  await p.waitForSelector("#budgetTab[aria-pressed=true]");
  await p.setViewportSize({ width: 320, height: 680 });
  await p.click("#pnOpen");
  await p.click('[aria-controls="pn-Analysis"]');
  assert.equal(await p.isVisible("#pn-Analysis"), false);
  await p.keyboard.press("Escape");
  await p.waitForFunction(() => document.activeElement.id === "pnOpen");
  await p.click("#pnOpen");
  await p.setViewportSize({ width: 1280, height: 800 });
  await p.waitForSelector("body > #pnRail");
  assert.ok(await p.isHidden("#pnDrawer"));
  await p.click("#overviewTab");
  await p.click("#theme");
  await p.reload();
  await p.waitForSelector("body.dark");
  await p.goto("/model-lab");
  await p.waitForSelector("body.dark #stats");
  await p.click("#theme");
  await p.goto("/strategy");
  await p.waitForSelector("body:not(.dark) #workspace");
});

test("Cross-page ID search shares pending requests, ignores stale results and retries", async (t) => {
  const p = await open(t, "/strategy");
  const urls = [];
  p.on("request", (req) => urls.push(new URL(req.url()).pathname));
  await p.route("**/api/weeks", (r) => r.fulfill({ status: 503, body: "{}" }), { times: 1 });
  await p.keyboard.press("Control+k");
  await p.fill("#query", "10164");
  await p.waitForFunction(() => document.querySelector("#matches").textContent.includes("unavailable"));
  let release;
  const delayed = new Promise((resolve) => {
    release = resolve;
  });
  await p.route(
    "**/api/weeks",
    async (r) => {
      await delayed;
      await r.continue();
    },
    { times: 1 },
  );
  await p.fill("#query", "10");
  await p.fill("#query", "101");
  await p.fill("#query", "budget");
  release();
  await p.waitForLoadState("networkidle");
  assert.equal(await p.locator("#matches button").count(), 1);
  assert.match(await p.innerText("#matches"), /Budget explorer/);
  await p.fill("#query", "10164");
  await p.waitForSelector("#matches button");
  assert.equal(urls.filter((u) => u === "/api/weeks").length, 2);
  assert.ok(!urls.some((path) => path.startsWith("/api/outcomes")));
  await p.keyboard.press("Enter");
  await p.waitForSelector("#subscriber");
  assert.equal(await p.inputValue("#subscriber"), "10164");
  assert.match(await p.innerText("#status"), /hidden/);
});
