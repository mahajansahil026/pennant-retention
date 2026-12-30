const { before, after, test } = require("node:test");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright-core");
let child, baseURL, browser;
before(async () => {
  const python =
    process.env.PENNANT_PYTHON ||
    path.join(process.env.LOCALAPPDATA, "venvs", "pennant-churn", "Scripts", "python.exe");
  const code = `import dashboard,mlops,sys,tempfile,threading
with tempfile.TemporaryDirectory() as tmp:
    threading.Thread(target=dashboard.serve,args=(0,tmp),daemon=True).start()
    sys.stdin.readline()`;
  child = spawn(python, ["-B", "-c", code], { cwd: __dirname, windowsHide: true });
  let errors = "";
  child.stderr.on("data", (v) => (errors += v));
  baseURL = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error("Startup failure " + errors)), 20000);
    child.once("error", reject);
    child.stdout.on("data", (v) => {
      const match = String(v).match(/http:\/\/127.0.0.1:\d+/);
      if (match) {
        clearTimeout(timer);
        resolve(match[0]);
      }
    });
  });
  browser = await chromium.launch({ channel: "msedge" });
});
after(async () => {
  if (browser) await browser.close();
  if (child && child.exitCode === null) {
    const done = once(child, "exit");
    child.stdin.end();
    await done;
  }
});
async function page(t, route = "/ops") {
  const p = await browser.newPage({ baseURL, reducedMotion: "reduce" });
  p.setDefaultTimeout(6500);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  t.after(async () => {
    await p.close();
    assert.deepEqual(errors, []);
  });
  await p.goto(route);
  await p.waitForSelector("#workspace");
  return p;
}
async function tab(p, id) {
  await p.click("[data-page=" + id + "]");
  await p.waitForSelector("[data-page=" + id + "][aria-pressed=true]");
}
async function csv(p) {
  const d = p.waitForEvent("download");
  await p.click("#download");
  return fs.readFileSync(await (await d).path(), "utf8").split(/\r?\n/);
}
const post = (url, payload, headers = {}) =>
  fetch(baseURL + url, {
    method: "POST",
    body: typeof payload === "string" ? payload : JSON.stringify(payload),
    headers: { "Content-Type": "application/json", ...headers },
  });
const api = async () => (await fetch(baseURL + "/api/ops")).json();
test("Local HTTP service validates requests and hides model files", async () => {
  const url = "/api/v1/predict",
    valid = { tenure_days: 27, workouts: [2, 1, 0, 3] };
  assert.equal((await fetch(baseURL + "/api/v1/health")).status, 200);
  assert.equal((await fetch(baseURL + "/data/phase14/operations.sqlite")).status, 404);
  assert.equal((await post(url, valid, { Origin: "https://example.com" })).status, 403);
  assert.equal((await post(url, valid, { "Content-Type": "text/plain" })).status, 415);
  assert.equal((await post(url, "[")).status, 400);
  assert.equal((await post(url, "x".repeat(4097))).status, 413);
  assert.equal((await post(url, { ...valid, label: 1 })).status, 422);
  assert.equal((await post("/api/ops/retrain", { day: "2030-01-01" })).status, 422);
  assert.equal((await post("/api/ops/review", { alert: "unknown" })).status, 422);
  const score = await (await post(url, valid)).json();
  assert.equal(score.version, (await api()).release.version);
  assert.equal(score.features.recent_2w_workouts, 3);
  assert.equal(score.features.previous_2w_workouts, 3);
});
test("Replay reveal prompt keeps blind replay intact", async (t) => {
  const p = await page(t, "/");
  await p.click(".opsLink");
  await p.waitForSelector("#labPrompt[open]");
  assert.equal(await p.getAttribute("#labPrompt a", "href"), "/ops");
  await p.click("#cancelLab");
  await p.click("#lab");
  assert.equal(await p.getAttribute("#labPrompt a", "href"), "/model-lab");
  assert.equal(await p.innerText("#reveal"), "Reveal next 30 days");
});
test("Alerts, chart controls, weekly heatmap, exports and review persistence", async (t) => {
  const p = await page(t);
  assert.equal((await csv(p)).length, 5);
  await p.click('.point[data-day="2026-09-04"]');
  assert.equal(await p.inputValue("#week"), "2026-09-04");
  assert.deepEqual(await p.locator(".stat strong").allTextContents(), ["58", "70.0%", "0.139", "0.134"]);
  await p.selectOption("#metric", "brier");
  assert.equal(await p.innerText(".point[aria-pressed=true] span"), "0.139");
  await p.selectOption("#alertFilter", "High");
  assert.equal(await p.locator(".alertRow").count(), 2);
  await p.click('[data-review="2026-09-04/recall"]');
  await p.waitForSelector(".alertRow .win");
  await p.reload();
  await p.waitForSelector("#week");
  await p.selectOption("#week", "2026-09-04");
  assert.equal(await p.locator(".alertRow .win").count(), 1);
  await tab(p, "drift");
  assert.equal(await p.locator(".cell").count(), 56);
  assert.equal((await csv(p)).length, 57);
  await p.click('[data-field="last_week"][data-day="2026-09-11"]');
  assert.equal(await p.inputValue("#week"), "2026-09-11");
  assert.match(await p.innerText("#results .panel:last-child"), /Latest workouts/);
  await p.click("#theme");
  await p.click("#guide");
  await p.waitForSelector("#methods[open]");
  await p.keyboard.press("Escape");
  await p.setViewportSize({ width: 320, height: 780 });
  for (const id of ["drift", "registry", "monitor", "policy", "audit", "service"]) {
    await tab(p, id);
    assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), id);
  }
});
test("Refit and audit history maintain frozen predictions and all 24 experiments", async (t) => {
  const p = await page(t, "/ops#registry");
  const before = await api();
  assert.equal(await p.locator(".panel:last-child tbody tr").count(), 24);
  await p.selectOption("#family", "forest");
  assert.equal(await p.locator(".panel:last-child tbody tr").count(), 6);
  await p.click("#train");
  await p.waitForFunction(() => document.querySelector("#message").textContent.includes("verified"));
  const after = await api();
  assert.deepEqual(after.fits, before.fits);
  assert.deepEqual(after.release, before.release);
  assert.equal(after.events[0].kind, "Refit");
  await tab(p, "audit");
  await p.selectOption("#eventType", "Refit");
  assert.equal((await csv(p)).length, 2);
  await tab(p, "policy");
  assert.match(await p.innerText("#results"), /£21,720/);
  assert.equal((await csv(p)).length, 4);
});
test("API editor clears stale results, handles invalid inputs and recovers from unavailable data", async (t) => {
  const p = await page(t, "/ops#service");
  await p.click("#score");
  await p.waitForSelector("#response pre", { state: "attached" });
  const result = JSON.parse(await p.textContent("#response pre"));
  assert.equal(result.features.activity_change_2w, -4);
  await p.fill("#input", '{"tenure_days":27,"workouts":[3]}');
  assert.equal(await p.textContent("#response"), "");
  await p.click("#score");
  await p.waitForSelector("#message.error");
  assert.match(await p.innerText("#message"), /completed membership week/);
  await p.click("#sample");
  await p.click("#score");
  await p.waitForSelector(".prediction");
  await p.route("**/api/ops", (r) => r.fulfill({ status: 503, body: "{}" }), { times: 1 });
  await p.click("#refresh");
  await p.waitForSelector("#retry");
  await p.click("#retry");
  await p.waitForSelector("#score");
  await p.evaluate(() => heartbeat());
  assert.equal(await p.innerText("#status"), "API healthy");
  const request = { tenure_days: 27, workouts: [0, 0, 0, 0] };
  for (let i = 0; i < 30; i++) assert.equal((await post("/api/v1/predict", request)).status, 200);
  await p.click("#refresh");
  await p.waitForSelector("#results .panel:last-child tbody");
  assert.equal(await p.locator("#results .panel:last-child tbody tr").count(), 14);
  assert.ok((await api()).events.some((e) => e.kind === "Request drift"));
});
