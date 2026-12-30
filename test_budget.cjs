// Optional browser regression test. Start dashboard.py before running this script.
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { chromium } = require("playwright-core");

test("Budget explorer matches the saved weekly ranks and protects hidden outcomes", async (t) => {
  const browser = await chromium.launch({ channel: "msedge" });
  t.after(() => browser.close());
  const page = await browser.newPage({
    baseURL: process.env.PENNANT_TEST_URL || "http://127.0.0.1:8501",
  });
  page.setDefaultTimeout(5000);
  await page.goto("/#budget-explorer");
  await page.waitForSelector("#curve");
  const weeks = await (await page.request.get("/api/weeks")).json();
  const methods = ["boosted", "logistic", "baseline"];

  for (const [date, { rows }] of Object.entries(weeks)) {
    await page.selectOption("#date", date);
    assert.equal(await page.locator(".targetPanel").count(), 0);
    assert.equal(await page.locator(".curveLegend .boosted b").innerText(), "25");
    await page.click("#reveal");
    await page.waitForSelector(".targetPanel");
    const labels = await (await page.request.get("/api/outcomes/" + date)).json();

    for (const method of methods) {
      const churnRanks = rows
        .filter((r) => labels[r.id])
        .map((r) => r.rank[method])
        .sort((a, b) => a - b);
      const count = (limit) => churnRanks.filter((rank) => rank <= limit).length;
      for (const limit of [25, 50, 100]) {
        const card = page.locator('.checkpoint[data-limit="' + limit + '"]');
        const row = card.locator("." + method);
        assert.equal(Number(await row.locator("b").innerText()), count(limit));
        const precision = count(limit) / Math.min(rows.length, limit);
        assert(
          Math.abs(parseFloat(await row.locator("span:last-child").innerText()) - precision * 100) <
            0.051,
        );
      }
      const threshold = churnRanks[Math.ceil(churnRanks.length * 0.8) - 1];
      assert.equal(parseInt(await page.locator(".targetChoice." + method + " b").innerText()), threshold);
      assert.equal(
        Number(await page.locator(".gain." + method + " strong").innerText()),
        count(50) - count(25),
      );
    }
  }

  await page.selectOption("#date", "2026-09-18");
  await page.click("#reveal");
  await page.waitForSelector(".targetPanel");
  const targets = await page.locator(".targetChoice b").allTextContents();
  assert.deepEqual(targets, ["19 contacts", "21 contacts", "54 contacts"]);
  await page.click(".targetChoice.boosted");
  assert.equal(await page.inputValue("#budget"), "19");
  await page.click('[data-step="5"]');
  await page.click("#inspect");
  assert.equal(await page.innerText("#rankTitle"), "Next contacts · Ranks 20–24");
  assert.equal(await page.locator("tbody tr").count(), 5);
  await page.click('.checkpoint[data-limit="100"]');
  assert.equal(await page.locator("tbody tr").count(), 10);
  assert.equal(await page.locator(".exhausted").count(), 1);
  await page.click("#reveal");
  assert.equal(await page.locator(".targetPanel").count(), 0);
});
