// Run with the optional Edge/Playwright setup documented in README.md.
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { chromium } = require("playwright-core");

async function openAudit(t) {
  const browser = await chromium.launch({ channel: "msedge" });
  t.after(() => browser.close());
  const p = await browser.newPage({ baseURL: process.env.PENNANT_TEST_URL || "http://127.0.0.1:8501" });
  p.setDefaultTimeout(5000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  t.after(() => assert.deepEqual(errors, []));
  await p.goto("/#reliability");
  await p.waitForSelector(".auditPreview");
  return p;
}
function near(a, b) {
  assert.ok(Math.abs(a - b) < 1e-12, `${a} differs from ${b}`);
}

test("Weekly thresholds, calibration and all 1,200 contact decisions", async (t) => {
  const p = await openAudit(t);
  const weeks = await (await p.request.get("/api/weeks")).json();
  for (const [date, { rows }] of Object.entries(weeks)) {
    await p.selectOption("#date", date);
    assert.equal(await p.locator(".matrix,.auditSummary,.calibration").count(), 0);
    await p.click("#reveal");
    await p.waitForSelector(".matrix");
    const labels = await (await p.request.get("/api/outcomes/" + date)).json();
    const positives = rows.filter((r) => labels[r.id]);
    const negatives = rows.filter((r) => !labels[r.id]);
    for (const m of ["boosted", "logistic", "baseline"]) {
      const score = (r) => (m === "baseline" ? -r.change : r.scores[m]);
      // Independent pair comparisons and precision at each positive's full score tie.
      let wins = 0,
        ap = 0;
      for (const r of positives) {
        for (const n of negatives) wins += score(r) > score(n) ? 1 : score(r) === score(n) ? 0.5 : 0;
        const atLeast = (s) => score(s) >= score(r);
        ap += positives.filter(atLeast).length / rows.filter(atLeast).length;
      }
      const { auc, average, cal, decisions } = await p.evaluate((m) => {
        const rows = week().rows;
        const { auc, ap } = thresholdStats(rows, m, outcomes);
        return {
          auc,
          average: ap,
          cal: calibrationStats(rows, m, outcomes),
          decisions: Array.from({ length: 100 }, (_, i) => decisionStats(rows, m, outcomes, i + 1)),
        };
      }, m);
      near(auc, wins / (positives.length * negatives.length));
      near(average, ap / positives.length);
      if (m === "baseline") assert.equal(cal, null);
      else {
        near(cal.brier, rows.reduce((sum, r) => sum + (score(r) - labels[r.id]) ** 2, 0) / rows.length);
        let weighted = 0;
        for (const [i, min] of [0, 0.1, 0.15, 0.2, 0.25].entries()) {
          const group = rows.filter(
            (r) => score(r) >= min && score(r) < [0.1, 0.15, 0.2, 0.25, Infinity][i],
          );
          assert.equal(cal.bands[i].rows.length, group.length);
          assert.equal(cal.bands[i].hits, group.filter((r) => labels[r.id]).length);
          weighted += Math.abs(group.reduce((sum, r) => sum + score(r) - labels[r.id], 0));
        }
        near(cal.ece, weighted / rows.length);
      }
      const sorted = rows.slice().sort((a, b) => score(b) - score(a) || a.id - b.id);
      for (const [index, d] of decisions.entries()) {
        const list = sorted.slice(0, index + 1),
          k = list.length;
        const hits = list.filter((r) => labels[r.id]).length;
        const correctStays = negatives.length - k + hits;
        assert.deepEqual(
          [d.tp, d.fp, d.fn, d.tn],
          [hits, k - hits, positives.length - hits, correctStays],
        );
        near(d.accuracy, (hits + correctStays) / rows.length);
        near(d.precision, hits / k);
        near(d.recall, hits / positives.length);
        near(d.f1, (2 * hits) / (k + positives.length));
      }
    }
  }
});

test("Decision drill-downs, curve hover, profile links, exports and reset", async (t) => {
  const p = await openAudit(t);
  await p.selectOption("#date", "2026-09-18");
  assert.equal(
    await p.evaluate(() =>
      performance.getEntriesByType("resource").some((e) => e.name.includes("/api/outcomes/")),
    ),
    false,
  );
  await p.click("#reveal");
  await p.waitForSelector(".matrix");
  assert.deepEqual(await p.locator(".auditSummary strong").allTextContents(), [
    "67.2%",
    "32%",
    "80%",
    "45.7%",
  ]);
  assert.deepEqual(await p.locator(".matrix strong").allTextContents(), ["8", "17", "2", "31"]);
  assert.deepEqual(await p.locator(".curveLegend b").allTextContents(), ["0.795", "0.759", "0.311"]);
  await p.click("[data-curve=pr]");
  assert.deepEqual(await p.locator(".curveLegend b").allTextContents(), ["0.424", "0.434", "0.137"]);
  const at = await p.getAttribute("#auditPoint", "style");
  await p.hover(".auditPlot");
  assert.ok(await p.isVisible("#auditTip"));
  assert.equal(await p.getAttribute("#auditPoint", "style"), at);
  for (const [cell, count] of Object.entries({
    Found: 8,
    "False alarms": 17,
    "Correct stays": 31,
    Missed: 2,
  })) {
    await p.click(`.matrix [data-cell="${cell}"]`);
    assert.match(await p.innerText("#count"), new RegExp("of " + count + " subscribers"));
  }
  const download = p.waitForEvent("download");
  await p.click("#export");
  const lines = require("node:fs")
    .readFileSync(await (await download).path(), "utf8")
    .trim()
    .split(/\r?\n/);
  assert.equal(lines.length, 3);
  for (const line of lines.slice(1)) assert.match(line, /,0,25,false_negative,1$/);
  await p.click("[data-band='4']");
  await p.click("[data-curve=roc]");
  assert.match(await p.innerText("#count"), /of 11 subscribers/);
  await p.click("#filters button:text('Found')");
  assert.match(await p.innerText("#count"), /of 6 subscribers/);
  await p.click("#clearSlice");
  assert.match(await p.innerText("#count"), /of 8 subscribers/);
  for (const dim of ["region", "channel", "activity", "plan", "tenure"]) {
    await p.selectOption("#auditGroup", dim);
    const counts = await p
      .locator("[data-group]")
      .evaluateAll((nodes) =>
        nodes.map((n) => [...n.querySelectorAll("span")].slice(0, 4).map((s) => Number(s.textContent))),
      );
    assert.deepEqual(
      [0, 1, 2, 3].map((i) => counts.reduce((s, r) => s + r[i], 0)),
      [58, 10, 25, 2],
    );
  }
  await p.click("[data-group='0']");
  assert.match(await p.innerText("#count"), /of 25 subscribers/);
  await p.click(".curveLegend .baseline");
  assert.ok(await p.isVisible(".noRisk"));
  assert.equal(await p.isVisible("#clearSlice"), false);
  await p.click(".noRisk [data-focusmodel=boosted]");
  await p.click(".casePair a:first-of-type >> nth=0");
  await p.waitForSelector(".profileStats .incorrect");
  assert.equal(await p.inputValue("#subscriber"), "10150");
  await p.click("#reliabilityTab");
  await p.click("#presets button:text('100')");
  assert.deepEqual(await p.locator(".matrix strong").allTextContents(), ["10", "48", "0", "0"]);
  await p.click(".matrix [data-cell=Missed]");
  assert.equal(await p.innerText("#count"), "0 subscribers");
  assert.ok(await p.isDisabled("#export"));
  await p.click("#reveal");
  assert.equal(await p.locator(".matrix,.casePair,.bandGrid").count(), 0);
  assert.equal(await p.innerText("#filters button[aria-pressed=true]"), "All");
  await p.click("#reveal");
  await p.waitForSelector(".matrix");
  await p.click("#next");
  assert.equal(await p.locator(".auditSummary").count(), 0);
  assert.equal(await p.innerText("#reveal"), "Reveal next 30 days");
});

test("Single-class samples, ties and exact band edges", async (t) => {
  const p = await openAudit(t);
  const result = await p.evaluate(() => {
    const rows = [0, 0.1, 0.15, 0.2, 0.25, 1].map((s, id) => ({
      id,
      change: 0,
      scores: { boosted: s },
      rank: { baseline: id + 1 },
    }));
    const empty = rows.map(() => 0),
      mixed = [1, 0, 0, 0, 0, 0];
    return {
      bins: calibrationStats(rows, "boosted", mixed).bands.map((b) => b.rows.length),
      allTied: thresholdStats(rows, "baseline", mixed),
      single: thresholdStats(rows, "baseline", empty),
      group: decisionStats(rows.slice(1), "baseline", empty, 1),
    };
  });
  assert.deepEqual(result.bins, [1, 1, 1, 1, 2]);
  assert.equal(result.allTied.auc, 0.5);
  assert.equal(result.allTied.ap, 1 / 6);
  assert.equal(result.single.auc, null);
  assert.equal(result.single.ap, null);
  for (const k of ["precision", "recall", "f1"]) assert.equal(result.group[k], null);
});
