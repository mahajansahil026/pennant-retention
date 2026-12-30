// Pure functions shared by the local UI and independent regression checks.
const TrialMath = (() => {
  const mean = (values) => values.reduce((s, v) => s + v, 0) / values.length;
  const lift = (r, a) => r.p[a] - r.p[0];
  // Two-sided normal tail approximation (maximum absolute error below 2e-7).
  function tail(z) {
    z = Math.abs(z);
    if (z === 0) return 1;
    const t = 1 / (1 + 0.2316419 * z);
    return Math.min(
      1,
      ((2 * Math.exp((-z * z) / 2)) / Math.sqrt(2 * Math.PI)) *
        t *
        (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429)))),
    );
  }
  function wilson(p, n, z) {
    const s = 1 + (z * z) / n,
      center = (p + (z * z) / (2 * n)) / s;
    const d = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / s;
    return [center - d, center + d];
  }
  // Bonferroni covers the two comparisons against a shared control. A single A/B
  // design uses ordinary 95% intervals. Never infer from pending follow-up.
  function contrast(a, c, comparisons = 2) {
    if (![1, 2].includes(comparisons)) throw Error("Invalid comparison count");
    for (const group of [a, c]) {
      if (
        !Number.isInteger(group.n) ||
        !Number.isInteger(group.kept) ||
        group.n <= 0 ||
        group.kept < 0 ||
        group.kept > group.n
      )
        throw Error("Invalid retention counts");
    }
    const p = a.kept / a.n,
      q = c.kept / c.n,
      diff = p - q;
    const z = comparisons === 2 ? 2.241402727604947 : 1.959963984540054;
    const [l1, u1] = wilson(p, a.n, z),
      [l0, u0] = wilson(q, c.n, z);
    const low = diff - Math.hypot(p - l1, u0 - q),
      high = diff + Math.hypot(u1 - p, q - l0);
    const pooled = (a.kept + c.kept) / (a.n + c.n);
    const se = Math.sqrt(pooled * (1 - pooled) * (1 / a.n + 1 / c.n));
    const small = [a, c].some((g) => g.n * Math.min(pooled, 1 - pooled) < 5);
    const pvalue = small ? null : Math.min(1, comparisons * tail(diff / se));
    return {
      diff,
      low,
      high,
      pvalue,
      small,
      clear: pvalue !== null && pvalue < 0.05 && (low > 0 || high < 0),
    };
  }
  function summarize(rows, day) {
    const groups = [0, 1, 2].map((arm) => ({ arm, n: 0, kept: 0, history: Array(31).fill(0), risk: 0 }));
    for (const row of rows) {
      const g = groups[row.arm];
      g.n++;
      g.risk += row.risk;
      if (!row.day || row.day > day) g.kept++;
      for (let t = 0; t <= 30; t++) if (!row.day || t < row.day) g.history[t]++;
    }
    for (const g of groups) {
      g.rate = g.kept / g.n;
      g.risk /= g.n;
      g.history = g.history.map((n) => n / g.n);
      if (g.arm && day === 30) g.test = contrast(g, groups[0]);
    }
    return groups;
  }
  function shuffle(items, seed) {
    const out = [...items];
    let s = seed;
    for (let i = out.length - 1; i > 0; i--) {
      // Seeded Fisher-Yates for reproducible allocation of simulated IDs.
      s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
      const j = Math.floor((s / 4294967296) * (i + 1));
      [out[j], out[i]] = [out[i], out[j]];
    }
    return out;
  }
  function assignment(ids, share, seed) {
    if (
      ![20, 30, 50].includes(share) ||
      !Number.isInteger(seed) ||
      seed < 1 ||
      seed > 999999 ||
      ids.length < 10 ||
      new Set(ids).size !== ids.length ||
      !ids.every(Number.isSafeInteger)
    )
      throw Error("Invalid experiment design");
    const n = Math.round((ids.length * share) / 100);
    return shuffle(
      [...ids].sort((a, b) => a - b),
      seed,
    ).map((id, i) => ({ id, arm: i < n ? "control" : "treatment", retained: null }));
  }
  // Augmented inverse-propensity estimate on evaluation rows only. Each assigned
  // arm has probability 1/3. Never use held-out outcomes when choosing targets.
  function estimate(r, a) {
    const y = Number(r.day === 0);
    return lift(r, a) + (r.arm === a ? 3 * (y - r.p[a]) : r.arm === 0 ? -3 * (y - r.p[0]) : 0);
  }
  function rank(rows, fn) {
    return [...rows].sort((a, b) => fn(b) - fn(a) || a.id.localeCompare(b.id));
  }
  function policies(rows, arm, cap, value, costs) {
    const fixed = (order) => order.slice(0, cap).map((row) => ({ row, arm }));
    const best = rows
      .map((row) => {
        const net = (a) => lift(row, a) * value - costs[a];
        const arm = net(1) >= net(2) ? 1 : 2;
        return { row, arm, margin: net(arm) };
      })
      .filter((x) => x.margin > 0)
      .sort((a, b) => b.margin - a.margin || a.row.id.localeCompare(b.row.id))
      .slice(0, cap);
    const lists = [
      ["No contact", []],
      ["Random selection", fixed(shuffle(rows, 1313))],
      ["Churn risk", fixed(rank(rows, (r) => r.risk))],
      ["Predicted uplift", fixed(rank(rows, (r) => lift(r, arm)))],
      ["Best positive value", best],
    ];
    return lists.map(([name, list]) => {
      const cost = list.reduce((s, x) => s + costs[x.arm], 0);
      const expected = list.reduce((s, x) => s + lift(x.row, x.arm), 0);
      const measured = list.reduce((s, x) => s + estimate(x.row, x.arm), 0);
      return {
        name,
        list,
        cost,
        expected,
        measured,
        net: expected * value - cost,
        estimatedNet: measured * value - cost,
      };
    });
  }
  const header = "plan_id,snapshot_date,subscriber_id,assignment,retained_30d";
  function parseOutcomes(text, plan) {
    const lines = text
      .replace(/^\uFEFF/, "")
      .trim()
      .split(/\r?\n/);
    if (lines.shift() !== header) throw Error("Use the original template header and column order.");
    const known = new Map(plan.rows.map((r) => [r.id, r]));
    const seen = new Set(),
      updates = new Map();
    for (const [i, line] of lines.entries()) {
      const fields = line.split(","),
        [key, date, id, arm, value] = fields;
      const row = known.get(Number(id));
      if (
        fields.length !== 5 ||
        key !== plan.key ||
        date !== plan.date ||
        !row ||
        String(row.id) !== id ||
        arm !== row.arm ||
        seen.has(id) ||
        !["", "0", "1"].includes(value)
      )
        throw Error("Invalid, duplicate or mismatched assignment on line " + (i + 2) + ".");
      seen.add(id);
      if (value === "") continue;
      if (row.retained !== null && row.retained !== Number(value))
        throw Error("Conflicting outcome on line " + (i + 2) + ".");
      updates.set(row.id, Number(value));
    }
    if (!updates.size) throw Error("No outcomes supplied. Enter 1 for retained or 0 for cancelled.");
    return plan.rows.map((r) => ({ ...r, retained: updates.get(r.id) ?? r.retained }));
  }
  // Two-sided alpha .05, 80% power. Use the pooled variance under the null
  // and the arm-specific variances at the planned alternative.
  function sampleSize(control, target, share) {
    if (!(0 < control && control < target && target < 1 && [20, 30, 50].includes(share)))
      throw Error("Invalid planning assumptions");
    const ratio = (100 - share) / share;
    const pooled = (control + ratio * target) / (1 + ratio);
    const nullSD = Math.sqrt(pooled * (1 - pooled) * (1 + 1 / ratio));
    const altSD = Math.sqrt(control * (1 - control) + (target * (1 - target)) / ratio);
    const n = ((1.95996398454 * nullSD + 0.84162123357 * altSD) / (target - control)) ** 2;
    return { control: Math.ceil(n), treatment: Math.ceil(ratio * n) };
  }
  return {
    mean,
    lift,
    contrast,
    summarize,
    assignment,
    estimate,
    policies,
    rank,
    parseOutcomes,
    header,
    sampleSize,
  };
})();
if (typeof module !== "undefined") module.exports = TrialMath;
