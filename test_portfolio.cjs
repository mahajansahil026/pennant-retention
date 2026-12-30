const { test } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright-core");
const axe = require("axe-core");

test("Offline portfolio supports three budgets, accessible layouts, video and standalone diagrams", async t => {
  const browser = await chromium.launch({ channel: "msedge" });
  t.after(() => browser.close());
  const p = await browser.newPage({ offline: true });
  const errors = [];
  p.on("pageerror", e => errors.push(e.message));
  p.setDefaultTimeout(10000);
  const file = name => pathToFileURL(path.join(__dirname, "portfolio", name)).href;
  await p.goto(file("index.html"));
  await p.evaluate(axe.source);
  for (const width of [320, 390, 768, 920, 1440]) {
    await p.setViewportSize({ width, height: 900 });
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    if (width === 320 || width === 1440) {
      const issues = await p.evaluate(async () => {
        const results = await axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21aa"] });
        return results.violations.map(x => [x.id, x.nodes.map(n => n.target)]);
      });
      assert.deepEqual(issues, []);
    }
  }
  for (const [k, hits, precision] of [[50, [30, 39, 39], "19.5%"], [100, [39, 39, 39], "16.7%"], [25, [12, 29, 30], "29%"]]) {
    await p.getByRole("button", { name: String(k), exact: true }).press("Enter");
    assert.deepEqual(await p.locator(".bar strong").allTextContents(), hits.map(h => h + " / 39"));
    assert.ok((await p.innerText("#precision")).includes(precision));
    assert.equal(await p.innerText("button[aria-pressed=true]"), String(k));
  }
  await p.locator("summary").press("Enter");
  assert.ok(await p.locator("details p").first().isVisible());
  assert.ok(await p.evaluate(() => [...document.images].every(i => i.naturalWidth > 0)));
  await p.waitForFunction(() => document.querySelector("video").readyState >= 1);
  const duration = await p.locator("video").evaluate(v => v.duration);
  assert.ok(Math.abs(duration - 78) < 0.1);
  for (const second of [1, 20, 50, 64, 74]) {
    await p.locator("video").evaluate((v, s) => { v.currentTime = s; }, second);
    await p.waitForFunction(() => {
      const v = document.querySelector("video");
      return v.readyState >= 2 && !v.seeking && v.videoWidth === 1600 && v.videoHeight === 900;
    });
  }
  for (const name of ["architecture.svg", "pipeline.svg"]) {
    await p.goto(file(name));
    const overflow = await p.evaluate(() => [...document.querySelectorAll("text")].filter(el => {
      const r = el.getBBox();
      const box = [...document.querySelectorAll("rect")].reverse().find(b => {
        const a = b.getBBox();
        return r.x >= a.x && r.x < a.x + a.width && r.y >= a.y && r.y < a.y + a.height;
      }).getBBox();
      return r.x + r.width > box.x + box.width - 7 || r.y + r.height > box.y + box.height;
    }).map(el => el.textContent));
    assert.deepEqual(overflow, []);
  }
  assert.deepEqual(errors, []);
});
