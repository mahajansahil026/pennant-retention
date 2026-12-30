const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const { chromium } = require("playwright-core");

async function page(t) {
  const browser = await chromium.launch({ channel: "msedge" });
  const p = await browser.newPage({
    baseURL: process.env.PENNANT_TEST_URL || "http://127.0.0.1:8501",
    reducedMotion: "reduce",
  });
  p.setDefaultTimeout(6000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  t.after(async () => {
    await browser.close();
    assert.deepEqual(errors, []);
  });
  return p;
}
async function slide(p, id, value) {
  await p.locator("#" + id).evaluate((el, v) => {
    el.value = String(v);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }, value);
}
const pct = (v) => (v * 100).toFixed(1) + "%";
const pounds = (v) =>
  v.toLocaleString("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 2 });

test("Strategy deep link, global SHAP, model switching and refit stability", async (t) => {
  const replay = await page(t);
  await replay.goto("/#subscribers/2026-09-18/10150");
  await replay.waitForSelector("#subscriber");
  await replay.click("#theme");
  const popup = replay.waitForEvent("popup");
  await replay.click("#strategyLink");
  const p = await popup;
  p.setDefaultTimeout(6000);
  await p.waitForSelector(".impactRow");
  assert.ok(await p.isVisible("body.dark"));
  assert.equal(await p.inputValue("#person"), "10150");
  assert.equal(await p.inputValue("#date"), "2026-09-18");
  assert.equal(await replay.innerText("#reveal"), "Reveal next 30 days");
  const data = await (await p.request.get("/api/strategy")).json();
  await p.click("[data-expand=features]");
  for (const m of Object.keys(data.methods)) {
    await p.click("[data-method=" + m + "]");
    const group = data.weeks["2026-09-18"];
    const subscriber = group.find((r) => r.id === 10150);
    assert.equal(await p.innerText(".identity strong"), pct(subscriber.scores[m].risk));
    const selected = subscriber.scores[m].boot.filter(
      (v, i) =>
        group.filter((r) => {
          const other = r.scores[m].boot[i];
          return other > v || (other === v && r.id < 10150);
        }).length < 25,
    ).length;
    assert.equal(await p.innerText("#stability"), "In " + pct(selected / 80) + " of refit lists");
    await p.click("[data-scope=global]");
    const names = await p
      .locator("[data-feature]")
      .evaluateAll((buttons) => buttons.map((b) => b.dataset.feature));
    assert.equal(names.length, 13);
    const importance = data.fields.map((key, i) => [
      key,
      group.reduce((a, r) => a + Math.abs(r.scores[m].shap[i]), 0) / group.length,
    ]);
    const maximum = Math.max(...importance.map((v) => v[1]));
    assert.ok(Math.abs(importance.find((v) => v[0] === names[0])[1] - maximum) < 1e-10);
    await p.click("[data-scope=local]");
    await p.locator("[data-feature]").last().click();
    assert.equal(await p.locator("[data-feature][aria-pressed=true]").count(), 1);
  }
  await slide(p, "capacity", 100);
  assert.equal(await p.innerText("#stability"), "In 100.0% of refit lists");
  assert.ok(
    await p.evaluate(() =>
      performance.getEntriesByType("resource").every((e) => !e.name.includes("/outcomes/")),
    ),
  );
});

test("Scenario edits recompute ranks, preserve the original plan and reset", async (t) => {
  const p = await page(t);
  await p.goto("/strategy?date=2026-09-18&id=10150&budget=25#simulate");
  await p.waitForSelector(".heat");
  const data = await (await p.request.get("/api/strategy")).json();
  const group = data.weeks["2026-09-18"];
  const r = group.find((r) => r.id === 10150);
  for (const m of Object.keys(data.methods)) {
    await p.selectOption("#model", m);
    for (const i of [0, 5, 14, 35]) {
      await p.click('[data-pair="' + i + '"]');
      const score = r.scores[m].grid[i];
      const expected =
        group.filter(
          (x) => x !== r && (x.scores[m].risk > score || (x.scores[m].risk === score && x.id < r.id)),
        ).length + 1;
      assert.deepEqual(await p.locator(".stat strong").allTextContents(), [
        pct(r.scores[m].risk),
        pct(score),
        "#" + expected,
        expected <= 25 ? "In" : "Out",
      ]);
    }
    await p.click("[data-reset=scenario]");
    assert.equal(await p.getAttribute(".actual", "aria-pressed"), "true");
  }
  await p.selectOption("[data-edit='1']", "4");
  await p.reload();
  assert.equal(await p.inputValue("[data-edit='1']"), "4");
  await p.click("[data-page=explain]");
  assert.equal(await p.innerText(".identity strong"), pct(r.scores.boosted.risk));
  await p.click("[data-page=segments]");
  for (const tier of [0, 1, 2]) {
    await p.click('[data-tier="' + tier + '"]');
    const count = group.filter((r) => {
      const v = r.scores.boosted.risk;
      return (v >= 0.25 ? 0 : v >= 0.1 ? 1 : 2) === tier;
    }).length;
    assert.equal(await p.locator("[data-member]").count(), count);
  }
  const link = p.locator("[data-member]").first();
  const id = await link.innerText();
  await link.click();
  assert.equal(await p.inputValue("#person"), id.trim());
});

test("ROI, break-even boundaries, export, responsive views and failed-load recovery", async (t) => {
  const p = await page(t);
  await p.route("**/api/strategy", (route) => route.fulfill({ status: 503 }), { times: 1 });
  await p.goto("/strategy#plan");
  await p.click("#retry");
  await p.waitForSelector("#profit");
  await p.goto(p.url().replace("#plan", "#explain"));
  await p.waitForSelector(".identity");
  await p.click("[data-page=plan]");
  const data = await (await p.request.get("/api/strategy")).json();
  for (const [day, rows] of Object.entries(data.weeks)) {
    await p.selectOption("#date", day);
    for (const m of Object.keys(data.methods)) {
      await p.selectOption("#model", m);
      for (const limit of [1, 25, 100]) {
        await slide(p, "capacity", limit);
        const selected = rows
          .map((r) => r.scores[m].risk)
          .sort((a, b) => b - a)
          .slice(0, limit);
        const risk = selected.reduce((v, p) => v + p, 0),
          cost = 3 * selected.length,
          net = risk * 0.15 * 120 - cost;
        assert.deepEqual(await p.locator(".stat strong").allTextContents(), [
          pounds(cost),
          (risk * 0.15).toFixed(2),
          pounds(net),
          pct(net / cost),
        ]);
      }
    }
  }
  await slide(p, "cost", 0);
  assert.equal(await p.innerText(".stat:last-child strong"), "—");
  await slide(p, "cost", 5);
  await slide(p, "value", 0);
  assert.equal(await p.innerText(".big"), "Unreachable");
  await p.reload();
  assert.equal(await p.inputValue("#value"), "0");
  assert.equal(await p.inputValue("#cost"), "5");
  await p.click("[data-save='0']");
  assert.equal(await p.innerText(".stat:last-child strong"), "-100.0%");
  await p.click("[data-reset=finance]");
  const file = p.waitForEvent("download");
  await p.click("#download");
  const lines = fs
    .readFileSync(await (await file).path(), "utf8")
    .trim()
    .split(/\r?\n/);
  assert.equal(lines.length, 58);
  const net = lines.slice(1).reduce((s, row) => s + Number(row.split(",").at(-1)), 0);
  assert.equal(pounds(net), await p.innerText(".stat:nth-child(3) strong"));
  for (const width of [320, 768, 1101, 1440]) {
    await p.setViewportSize({ width, height: 830 });
    for (const tab of ["explain", "simulate", "segments", "plan"]) {
      await p.click("[data-page=" + tab + "]");
      assert.ok(await p.evaluate(() => document.body.scrollWidth <= innerWidth + 1));
    }
  }
});
