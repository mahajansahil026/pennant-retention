// Optional integration tests. Start dashboard.py on port 8501 before running these.
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { chromium } = require("playwright-core");

async function setup(t) {
  const browser = await chromium.launch({ channel: "msedge" });
  const p = await browser.newPage({
    baseURL: process.env.PENNANT_TEST_URL || "http://127.0.0.1:8501",
    reducedMotion: "reduce",
  });
  p.setDefaultTimeout(5000);
  const errors = [];
  p.on("pageerror", (err) => errors.push(err.message));
  t.after(async () => {
    await browser.close();
    assert.deepEqual(errors, []);
  });
  return p;
}

test("Executive metrics and workout groups match the saved rankings", async (t) => {
  const p = await setup(t);
  await p.goto("/");
  await p.waitForSelector(".executiveStats");
  const weeks = await (await p.request.get("/api/weeks")).json();
  for (const [date, { rows, eligible }] of Object.entries(weeks)) {
    await p.selectOption("#date", date);
    const labels = await (await p.request.get("/api/outcomes/" + date)).json();
    for (const revealed of [false, true]) {
      if (revealed) {
        await p.click("#reveal");
        await p.waitForSelector("[data-display=capture]");
      }
      const checks = await p.evaluate(() => {
        const checks = [];
        for (const method of ["boosted", "logistic", "baseline"]) {
          const control = document.getElementById("model");
          control.value = method;
          control.dispatchEvent(new Event("change"));
          for (const limit of [1, 25, 50, 100]) {
            const slider = document.getElementById("budget");
            slider.value = limit;
            slider.dispatchEvent(new Event("input"));
            const values = (selector) =>
              Array.from(document.querySelectorAll(selector), (el) => el.textContent);
            checks.push({
              method,
              limit,
              kpis: values(".stat strong"),
              counts: values(".mixLegend b").map(Number),
              paths: values(".distribution .curveLegend b"),
              bad: document.querySelector(".rankSurface").innerHTML.includes("NaN"),
            });
          }
        }
        return checks;
      });
      for (const { method, limit, kpis, counts, paths, bad } of checks) {
        assert.equal(bad, false);
        const selected = rows.filter((r) => r.rank[method] <= limit);
        const n = selected.length;
        const hits = selected.filter((r) => labels[r.id]).length,
          total = Object.values(labels).filter(Boolean).length;
        assert.deepEqual(
          counts,
          [-1, 0, 1].map((i) => selected.filter((r) => Math.sign(r.change) === i).length),
        );
        const pc = (v) => (v * 100).toFixed(1).replace(/\.0$/, "") + "%";
        if (revealed) {
          assert.deepEqual(kpis, [
            String(rows.length),
            `${hits} / ${total}`,
            pc(hits / n),
            pc(hits / total),
          ]);
          assert.deepEqual(
            paths.map(Number),
            ["boosted", "logistic", "baseline"].map(
              (m) => rows.filter((r) => r.rank[m] <= limit && labels[r.id]).length,
            ),
          );
        } else {
          assert.deepEqual(kpis.slice(0, 3).map(Number), [eligible, rows.length, n]);
          const avg =
            selected.reduce((s, r) => s + (method === "baseline" ? -r.change : r.scores[method]), 0) / n;
          assert.ok(Math.abs(parseFloat(kpis[3]) - avg * (method === "baseline" ? 1 : 100)) < 0.051);
        }
      }
    }
  }
});

test("Interview waits for reveal, handles a failed reveal, and restores state", async (t) => {
  const p = await setup(t);
  let calls = 0;
  await p.route("**/api/outcomes/*", (route) =>
    ++calls === 1 ? route.fulfill({ status: 503 }) : route.continue(),
  );
  await p.goto("/#budget-explorer");
  await p.selectOption("#date", "2026-09-25");
  await p.selectOption("#model", "logistic");
  await p.click("#presets button:text('50')");
  await p.fill("#search", "100");
  await p.click("#startTour");
  assert.equal(await p.inputValue("#date"), "2026-09-18");
  await p.click("#tourNext");
  await p.waitForSelector(".plot");
  assert.equal(calls, 0);
  await p.click("#tourNext");
  await p.waitForSelector("#error");
  assert.equal(await p.isVisible(".compare"), false);
  await p.click("#tourNext");
  await p.waitForSelector("#compareTab[aria-pressed=true]");
  assert.match(await p.innerText("#script"), /Boosted trees found 8/);
  await p.click("#tourNext");
  await p.waitForSelector("[data-metric=recall][aria-pressed=true]");
  await p.click("#tourNext");
  assert.deepEqual(await p.locator(".matrix strong").allTextContents(), ["8", "17", "2", "31"]);
  await p.click("#tourNext");
  assert.equal(await p.inputValue("#subscriber"), "10150");
  await p.click("#nextMember");
  assert.equal(await p.innerText("#tourNext"), "Resume");
  await p.click("#tourNext");
  assert.equal(await p.inputValue("#subscriber"), "10150");
  await p.click("#tourBack");
  await p.waitForSelector(".matrix");
  await p.click("#tourNext");
  await p.click("#tourNext");
  await p.waitForSelector(".executiveStats");
  assert.equal(await p.innerText("#tourNext"), "Finish");
  await p.click("#tourNext");
  assert.equal(await p.isVisible("#tour"), false);
  assert.match(p.url(), /#budget-explorer$/);
  assert.equal(await p.inputValue("#date"), "2026-09-25");
  assert.equal(await p.inputValue("#model"), "logistic");
  assert.equal(await p.inputValue("#budget"), "50");
  assert.equal(await p.inputValue("#search"), "100");
  assert.equal(await p.innerText("#reveal"), "Reveal next 30 days");
  assert.equal(calls, 2);
  await p.click("#reveal");
  await p.waitForSelector(".targetPanel");
  await p.click("#startTour");
  await p.keyboard.press("Escape");
  assert.ok(await p.isVisible(".targetPanel"));
});

test("Startup recovery, keyboard navigation, filters, search and mobile layout", async (t) => {
  const p = await setup(t);
  await p.route("**/api/weeks", (route) => route.fulfill({ json: {} }), { times: 1 });
  await p.goto("/");
  await p.click("#retry");
  await p.waitForSelector("#distribution");
  await p.focus("#distribution");
  await p.keyboard.press("ArrowRight");
  assert.equal(await p.inputValue("#budget"), "26");
  await p.keyboard.press("End");
  assert.equal(await p.inputValue("#budget"), "58");
  await p.hover("#distribution");
  assert.ok(await p.isVisible("#rankTip"));
  const chart = await p.locator("#distribution").boundingBox();
  await p.mouse.click(chart.x + (chart.width * 29) / 57, chart.y + 30);
  assert.equal(await p.inputValue("#budget"), "30");
  await p.click("[data-scope=ranked]");
  await p.click("[data-mix='0']");
  assert.match(await p.innerText("#count"), /of 23 subscribers/);
  await p.fill("#search", "none");
  await p.click("#clearEmpty");
  assert.match(await p.innerText("#count"), /of 58 subscribers/);
  await p.keyboard.press("Control+k");
  await p.fill("#query", "999999");
  assert.ok(await p.isVisible("#matches [role=status]"));
  await p.fill("#query", "10164");
  await p.keyboard.press("Enter");
  await p.waitForSelector("#subscriber");
  assert.equal(await p.inputValue("#subscriber"), "10164");
  await p.click("#theme");
  for (const width of [320, 768, 1101, 1440]) {
    await p.setViewportSize({ width, height: 810 });
    for (const view of ["overview", "replay", "compare", "budget", "subscribers", "reliability"]) {
      if (await p.isVisible("#pnOpen")) await p.click("#pnOpen");
      await p.click("#" + view + "Tab");
      assert.ok(await p.isHidden("#pnDrawer"));
      assert.equal(await p.getAttribute("#" + view + "Tab", "aria-pressed"), "true");
      const spills = await p.evaluate(() =>
        Array.from(document.querySelectorAll("body,nav,.card,.controls,.intro,.tableTools"))
          .filter((e) => e.scrollWidth > e.clientWidth + 2)
          .map((e) => e.className),
      );
      assert.deepEqual(spills, [], view + " at " + width);
    }
  }
});
