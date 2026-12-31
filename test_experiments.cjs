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
const T = require("./dashboard/trial_math.js");
test("Sample size uses prospective rates and uneven control allocation", () => {
  for (const [share, total] of [
    [20, 2748],
    [30, 2116],
    [50, 1812],
  ]) {
    const n = T.sampleSize(0.8, 0.85, share);
    assert.equal(n.control + n.treatment, total);
  }
  assert.throws(() => T.sampleSize(0.9, 1, 50));
  assert.throws(() => T.sampleSize(0.9, 0.8, 50));
});
const { rows } = require("./data/phase13/experiment.json");
const close = (x, y, tol = 1e-9) => assert.ok(Math.abs(x - y) < tol, x + " vs " + y);

test("Daily retention, independent SciPy p-values, confidence intervals and small samples", () => {
  for (let d = 0; d <= 30; d++) {
    const groups = T.summarize(rows, d);
    groups.forEach((g) => {
      const arm = rows.filter((r) => r.arm === g.arm);
      assert.equal(g.n, 2000);
      assert.equal(g.kept, 2000 - arm.filter((r) => r.day > 0 && r.day <= d).length);
      assert.equal(g.history[d], g.rate);
      if (d < 30) assert.equal(g.test, undefined);
    });
  }
  const [c, a, b] = T.summarize(rows, 30);
  assert.deepEqual([c.kept, a.kept, b.kept], [1602, 1695, 1672]);
  close(a.test.diff, 0.0465);
  close(b.test.diff, 0.035);
  close(a.test.pvalue, 0.0002235893982, 4e-7);
  close(b.test.pvalue, 0.00816859872, 4e-7);
  close(a.test.low, 0.019535224);
  close(a.test.high, 0.073419947);
  assert.ok(a.test.clear && b.test.clear);
  const reverse = T.contrast(c, a);
  close(reverse.high, -a.test.low);
  close(T.contrast(a, c, 1).pvalue, a.test.pvalue / 2);
  assert.equal(T.contrast(c, c).pvalue, 1);
  assert.equal(T.contrast({ kept: 8, n: 8 }, { kept: 8, n: 8 }, 1).pvalue, null);
  assert.throws(() => T.contrast({ kept: 5, n: 4 }, c));
});

test("Selection ignores assigned arm and labels. Policy estimates and abstention reconcile", () => {
  const costs = [0, 3, 1.5];
  const rules = T.policies(rows, 1, 1500, 120, costs);
  const flipped = rows.map((r) => ({ ...r, day: r.day === 0 ? 1 : 0, arm: (r.arm + 1) % 3 }));
  const targets = (r) => r.map((s) => s.list.map((x) => [x.row.id, x.arm]));
  assert.deepEqual(targets(rules), targets(T.policies(flipped, 1, 1500, 120, costs)));
  const best = rules.at(-1);
  assert.equal(new Set(best.list.map((x) => x.row.id)).size, 1500);
  assert.equal(best.cost, 3894);
  const maxMargins = rows
    .map((r) => Math.max(0, ...[1, 2].map((a) => 120 * (r.p[a] - r.p[0]) - costs[a])))
    .sort((a, b) => b - a);
  close(
    best.net,
    maxMargins.slice(0, 1500).reduce((x, y) => x + y, 0),
    1e-6,
  );
  for (const arm of [1, 2]) {
    const all = T.policies(rows, arm, 6000, 120, costs);
    const total = rows.reduce(
      (sum, r) => sum + Number(!r.day) * 3 * ((r.arm === arm) - (r.arm === 0)),
      0,
    );
    // A constant prediction with complete balanced allocation cancels in the correction.
    const constant = rows.map((r) => ({ ...r, p: [0.81, 0.87, 0.82] }));
    close(T.policies(constant, arm, 6000, 120, costs)[1].measured, total, 1e-6);
    close(all[1].measured, all[3].measured);
  }
  assert.ok(T.policies(rows, 1, 0, 120, costs).every((s) => s.list.length === 0 && s.net === 0));
  assert.equal(T.policies(rows, 2, 6000, 0, costs).at(-1).list.length, 0);
});

test("Reproducible randomization and strict atomic assignment imports", () => {
  const ids = Array.from({ length: 57 }, (_, i) => i + 1);
  const original = T.assignment(ids, 30, 13);
  assert.equal(original.filter((r) => r.arm === "control").length, 17);
  assert.deepEqual(original, T.assignment([...ids].reverse(), 30, 13));
  assert.notDeepEqual(original, T.assignment(ids, 30, 14));
  assert.throws(() => T.assignment([...ids, 1], 30, 13));
  assert.throws(() => T.assignment(ids, 30, 0));
  const plan = { rows: original, key: "X", date: "2026-09-04" };
  const line = "X,2026-09-04," + original[0].id + ",control,0";
  const csv = (x) => T.header + "\r\n" + x;
  const result = T.parseOutcomes(csv(line), plan);
  assert.equal(result[0].retained, 0);
  assert.ok(original.every((r) => r.retained === null));
  for (const invalid of [
    line + "\n" + line,
    line.replace("control", "treatment"),
    line.replace("04", "11"),
    line.replace("X", "Y"),
    line.slice(0, -1),
    line + "2",
  ]) {
    assert.throws(() => T.parseOutcomes(csv(invalid), plan));
  }
  assert.throws(
    () => T.parseOutcomes(csv(line.slice(0, -1) + "1"), { ...plan, rows: result }),
    /Conflicting/,
  );
});

async function csv(p) {
  const waiting = p.waitForEvent("download");
  await p.click("#download");
  const result = await waiting;
  return fs
    .readFileSync(await result.path(), "utf8")
    .trim()
    .split(/\r?\n/);
}
async function gotoTab(p, name) {
  const selector = "[data-page=" + name + "]";
  await p.click(selector);
  await p.waitForSelector(selector + '[aria-pressed="true"]');
}
const metrics = (p) => p.locator(".stat strong").allTextContents();
test("Campaign timeline, interim exports, uplift and allocation controls", async (t) => {
  const p = await page(t);
  await p.goto("/experiments");
  await p.waitForSelector("#timeline");
  assert.deepEqual(await metrics(p), ["84.8%", "80.1%", "+4.65 pp", "93"]);
  assert.match(await p.innerText("#results"), /£5,160.00/);
  assert.match(await p.innerText("#results"), /£5,400.00/);
  await p.hover("#timeline");
  await p.waitForSelector("#hover");
  await p.click("#timeline");
  assert.equal(await p.inputValue("#day"), "15");
  await p.press("#timeline", "ArrowLeft");
  assert.equal(await p.inputValue("#day"), "14");
  await p.press("#timeline", "Home");
  assert.equal(await p.locator(".estimate").count(), 0);
  const interim = await csv(p);
  assert.equal(interim.length, 6001);
  assert.ok(interim.slice(1).every((line) => line.split(",").slice(4, 6).join() === "0,1"));
  await p.click("#finish");
  await p.selectOption("#arm", "2");
  assert.deepEqual(await metrics(p), ["83.6%", "80.1%", "+3.50 pp", "70"]);
  await gotoTab(p, "uplift");
  await p.selectOption("#bins", "10");
  assert.equal(await p.locator(".pairRow").count(), 10);
  const ordered = (await csv(p)).slice(1).map((l) => Number(l.split(",").at(-1)));
  assert.equal(ordered.length, 6000);
  assert.ok(ordered.every((v, i) => !i || ordered[i - 1] >= v));
  await gotoTab(p, "optimize");
  assert.deepEqual(await metrics(p), ["1,500", "230", "£3,894.00", "£23,708.61"]);
  const full = await csv(p);
  assert.equal(full.filter((l) => l.includes(",No contact,")).length, 4500);
  await p.click("#economics summary");
  await p.fill("#value", "-4");
  await slide(p, "cap", 1000);
  assert.match(await p.innerText("#summary"), /Last valid/);
  await p.fill("#value", "0");
  assert.equal((await metrics(p))[0], "0");
  await p.click("#resetCosts");
  assert.equal((await metrics(p))[0], "1,000");
  await slide(p, "cap", 0);
  assert.deepEqual(await metrics(p), ["0", "0", "£0.00", "£0.00"]);
  await p.click("#theme");
  await p.click("#guide");
  await p.waitForSelector("#methods[open]");
  await p.keyboard.press("Escape");
});

test("Local A/B plan lock, CSV import, reload, final results and verified clearing", async (t) => {
  const p = await page(t);
  await p.goto("/experiments#design");
  await p.waitForSelector("#lock");
  assert.ok(await p.isDisabled("#download"));
  await p.selectOption("#snapshot", "2026-09-18");
  await p.selectOption("#share", "30");
  await p.click("#power summary");
  assert.match(await p.innerText("#powerLabel"), /2,116 needed/);
  await p.fill("#targetLift", "20");
  assert.match(await p.innerText("#powerLabel"), /less than 100/);
  await p.fill("#targetLift", "5");
  await p.selectOption("#campaign", "2");
  await p.fill("#seed", "0");
  await p.click("#lock");
  assert.ok(await p.isVisible("#lock"));
  await p.fill("#seed", "751");
  await p.click("#lock");
  await p.waitForSelector("#locked");
  const lines = await csv(p);
  assert.equal(lines[0], T.header);
  assert.equal(lines.length, 59);
  assert.equal(lines.filter((line) => line.endsWith(",control,")).length, 17);
  const send = async (lines, pattern) => {
    await p.setInputFiles("#upload", {
      name: "outcomes.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(lines.join("\r\n")),
    });
    await p.waitForFunction((s) => document.getElementById("message").textContent.includes(s), pattern);
  };
  await send([lines[0], lines[1] + "0", lines[2].replace("control", "treatment") + "1"], "mismatched");
  assert.equal((await metrics(p))[3], "0.0%");
  await send([lines[0], lines[1] + "0"], "1 of 58 outcomes complete");
  await send([lines[0], lines[1] + "1"], "Conflicting");
  await p.reload();
  await p.waitForSelector("#locked");
  assert.equal(await p.locator(".estimate").count(), 0);
  assert.equal((await csv(p))[1], lines[1] + "0");
  const completed = lines.map((l, i) => (i ? l + Number(i % 2 === 0) : l));
  await send(completed, "58 of 58 outcomes complete");
  await p.waitForSelector(".estimate");
  assert.deepEqual(await csv(p), completed);
  await p.click("#clearPlan");
  await p.click("#cancel");
  assert.ok(await p.isVisible("#locked"));
  await p.click("#clearPlan");
  await p.click("#erase");
  assert.ok(await p.isVisible("#lock"));
  assert.ok(await p.isDisabled("#download"));
});

test("Unavailable trial retries and damaged local storage cannot silently replace assignments", async (t) => {
  const p = await page(t);
  await p.route("**/api/experiments", (r) => r.fulfill({ status: 503 }), { times: 1 });
  await p.goto("/experiments#design");
  await p.waitForSelector("#retry");
  await p.evaluate(() => {
    const account = document.body.dataset.account;
    localStorage.setItem("pennant.experiment.v1" + (account ? "." + account : ""), '{"arm":9}');
  });
  await p.click("#retry");
  await p.waitForSelector("#clearPlan");
  assert.ok(await p.isHidden("#lock"));
  assert.ok(await p.isHidden("#upload"));
  assert.ok(await p.isDisabled("#download"));
  await p.click("#clearPlan");
  await p.click("#erase");
  await p.click("#lock");
  await p.waitForSelector("#upload");
});
