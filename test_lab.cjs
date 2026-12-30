const assert = require("node:assert/strict");
const { test } = require("node:test");
const { chromium } = require("playwright-core");

test("Model lab opens separately with explicit reveal and filters all four reports", async (t) => {
  const browser = await chromium.launch({ channel: "msedge" });
  t.after(() => browser.close());
  const replay = await browser.newPage({
    baseURL: process.env.PENNANT_TEST_URL || "http://127.0.0.1:8501",
  });
  const errors = [];
  const requests = [];
  replay.on("pageerror", (e) => errors.push(e.message));
  replay.on("request", (r) => requests.push(r.url()));
  replay.setDefaultTimeout(5000);
  await replay.goto("/");
  await replay.waitForSelector(".executiveStats");
  await replay.click("#lab");
  await replay.click("#cancelLab");
  assert.equal(
    requests.some((url) => url.includes("model-lab") || url.includes("/outcomes/")),
    false,
  );
  await replay.click("#lab");
  const opened = replay.waitForEvent("popup");
  await replay.click("#labPrompt a");
  const p = await opened;
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(5000);
  await p.waitForSelector(".table");
  assert.equal(await replay.innerText("#reveal"), "Reveal next 30 days");
  assert.deepEqual(await p.locator("#stats strong").allTextContents(), [
    "234",
    "29 / 39",
    "29.0%",
    "74.4%",
  ]);
  for (const period of ["September", "2026-09-04", "2026-09-11", "2026-09-18", "2026-09-25"]) {
    await p.selectOption("#period", period);
    for (const segment of ["all", "unseen"]) {
      await p.selectOption("#segment", segment);
      for (const budget of ["25", "50", "100"]) {
        await p.selectOption("#limit", budget);
        const current = await p.locator(".table").first().locator("tbody tr").allTextContents();
        assert.equal(current.length, 8);
        assert.ok(current.every((r) => !r.includes("NaN") && !r.includes("undefined")));
        if (budget === "100") assert.equal(await p.innerText("#stats div:last-child strong"), "100.0%");
      }
    }
  }
  await p.setViewportSize({ width: 360, height: 800 });
  await p.click("[data-tab=calibration]");
  assert.equal(await p.locator("tbody tr").count(), 12);
  await p.click("[data-tab=drift]");
  assert.equal(await p.locator("tbody tr").count(), 14);
  await p.selectOption("#period", "September");
  assert.equal(await p.locator("tbody tr").count(), 56);
  await p.click("[data-tab=validation]");
  assert.equal(await p.locator("tbody tr").count(), 29);
  assert.equal(await p.locator("tr.selected").count(), 4);
  assert.ok(await p.evaluate(() => document.body.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
});
