/* apicost.js: what the Claude Code tokens would cost at API prices, and how many dollars one point of the weekly quota
   is worth, per model (no dependency; also loaded by the VS Code view and the tests).

   1. Price of each token type, per model, in $ per million tokens: the public API list prices (December 2026).
      Cache writes cost 1.25x the input price (5-minute cache) or 2x (1-hour cache), as for every model.
   2. The rate: each active day gives one equation, points = sum over Opus, Sonnet, Fable and Haiku of $ / ($ per point).
      The points are Claude Code's own (product breakdown) when the tracker has them, otherwise the whole week's, which
      also count Cowork and the chats: those can only add points, so the days with clearly more points than the fit
      predicts are left out and the fit is made again. Days under 3 points (integer rounding) are left out too, and a
      model is measured only if it made at least a quarter of one day's cost (otherwise it has no rate, why = "usage"). Weighted least squares (weight 1 / points: the error of a day grows with its size).
      Points are BASE points: during a promotion (plans.py) a displayed point pays for more work, so it is counted
      `mult` times; the rates are therefore those without an offer. Days on a former plan are left out.
   3. The interval is the 95 % confidence interval of the fit (Student t on the days kept), turned into $ per point;
      it does not include the error of the 5h -> week ratio, which rests on far more readings. */
window.CU = window.CU || {};

(function (CU) {
  /* $ per million tokens: input, output, cache read, cache write 5 min, cache write 1 h */
  const P = (input, output, read) => ({ input, output, read, write5: input * 1.25, write1: input * 2 });
  const PRICES = {
    "claude-fable-5-2": P(8, 40, 0.2), "claude-fable-5-1": P(10, 50, 0.25), "claude-fable-5": P(10, 50, 1),
    "claude-opus-5-6": P(4, 20, 0.2), "claude-opus-5-5": P(4, 20, 0.2), "claude-opus-5": P(5, 25, 0.5), "claude-opus-4-8": P(5, 25, 0.5),
    "claude-opus-4-7": P(5, 25, 0.5), "claude-opus-4-6": P(5, 25, 0.5),
    "claude-sonnet-5-6": P(2, 10, 0.1), "claude-sonnet-5-5": P(2, 10, 0.1), "claude-sonnet-5": P(2, 10, 0.2), "claude-sonnet-4-6": P(3, 15, 0.3),
    "claude-haiku-5-5": P(0.1, 0.5, 0.01), "claude-haiku-4-5": P(1, 5, 0.1),   // Haiku 5.5: prompts up to 100k tokens
  };
  /* an unknown version: the current price of its family */
  const FAMILY_PRICE = { fable: "claude-fable-5-2", opus: "claude-opus-5-6", sonnet: "claude-sonnet-5-6", haiku: "claude-haiku-5-5" };
  const family = id => ["fable", "opus", "sonnet", "haiku"].find(f => String(id).includes(f)) || "other";
  const priceOf = id => PRICES[id] || PRICES[FAMILY_PRICE[family(id)]] || null;

  /* one model's counters in tokens.days[].models: [input, output, cache read, cache write, messages, thinking, cache write 1 h] */
  function usd(id, v) {
    const p = priceOf(id), a = Array.isArray(v) ? v.map(x => +x || 0) : [];
    if (!p) return 0;
    const w = a[3] || 0, w1 = Math.min(a[6] || 0, w);
    return ((a[0] || 0) * p.input + (a[1] || 0) * p.output + (a[2] || 0) * p.read + (w - w1) * p.write5 + w1 * p.write1) / 1e6;
  }

  /* $ per family over some days: { opus, sonnet, haiku, fable, other, total, byModel: { id: { usd, tokens } } } */
  function cost(days) {
    const out = { opus: 0, sonnet: 0, haiku: 0, fable: 0, other: 0, total: 0, byModel: {} };
    for (const d of days || []) for (const [id, v] of Object.entries(d.models || {})) {
      const c = usd(id, v), f = family(id), a = Array.isArray(v) ? v : [];
      out[f] += c; out.total += c;
      const row = out.byModel[id] || (out.byModel[id] = { usd: 0, tokens: 0, output: 0 });
      row.usd += c; row.tokens += (+a[0] || 0) + (+a[1] || 0) + (+a[2] || 0) + (+a[3] || 0); row.output += +a[1] || 0;
    }
    return out;
  }

  /* two-sided 95 % Student t, by degrees of freedom */
  const T95 = [12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20, 2.18, 2.16, 2.14, 2.13, 2.12, 2.11, 2.10, 2.09, 2.09];
  const t95 = dof => dof < 1 ? Infinity : T95[dof - 1] || 1.96 + 2.4 / dof;

  /* inverse of a small square matrix (Gauss-Jordan, partial pivot); null when singular */
  function invert(M) {
    const n = M.length, A = M.map((row, i) => [...row, ...row.map((_, j) => (i === j ? 1 : 0))]);
    for (let c = 0; c < n; c++) {
      let p = c;
      for (let r = c + 1; r < n; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
      if (Math.abs(A[p][c]) < 1e-12) return null;
      [A[c], A[p]] = [A[p], A[c]];
      const d = A[c][c];
      for (let j = 0; j < 2 * n; j++) A[c][j] /= d;
      for (let r = 0; r < n; r++) if (r !== c) { const k = A[r][c]; for (let j = 0; j < 2 * n; j++) A[r][j] -= k * A[c][j]; }
    }
    return A.map(row => row.slice(n));
  }

  /* the four families the fit tells apart; a family is measured only if it is at least SHARE of one day's cost */
  const FAMS = ["opus", "sonnet", "fable", "haiku"], SHARE = 0.25;

  /* { opus, sonnet, fable, haiku: Rate|null, why: { family: "usage"|"fit" }, days, kept },
     Rate = { usd, lo, hi, days } ($ per point; hi may be Infinity) */
  function rates(tokens, breakdown) {
    const cc = new Map();
    for (const r of breakdown || []) if (r.key === "claude_code" || r.name === "Claude Code") for (const x of r.days || []) cc.set(x.day, +x.pts);
    const rows = [];
    for (const d of (tokens && tokens.days) || []) {
      const shown = d.d7_code != null ? d.d7_code : cc.has(d.day) ? cc.get(d.day) : d.d7, c = cost([d]);
      const pts = d.d7_code != null && d.d7_code_base != null ? d.d7_code_base : shown * (d.d7 > 0 && d.d7_base > 0 ? d.d7_base / d.d7 : 1);
      if (d.old_plan || !(shown >= 3) || !(c.total > 0) || c.other > c.total * 0.05) continue;
      rows.push({ day: d.day, pts, x: FAMS.map(f => c[f]), total: c.total });
    }
    const out = { days: rows.length, kept: 0, why: {} };
    FAMS.forEach(f => { out[f] = null; out.why[f] = "usage"; });
    const has = FAMS.map((_, j) => j).filter(j => rows.some(r => r.x[j] >= SHARE * r.total));
    const fitted = r => has.reduce((s, j, i) => s + fit.coef[i] * r.x[j], 0);
    const solve = kept => {
      const M = has.map(() => has.map(() => 0)), b = has.map(() => 0);
      for (const r of kept) { const w = 1 / r.pts; has.forEach((a, i) => { b[i] += w * r.x[a] * r.pts; has.forEach((c, j) => { M[i][j] += w * r.x[a] * r.x[c]; }); }); }
      const inv = invert(M);
      return inv && { inv, coef: inv.map(row => row.reduce((s, v, j) => s + v * b[j], 0)) };
    };
    if (!has.length || rows.length <= has.length) return out;
    let kept = rows, fit = solve(kept);
    for (let i = 0; i < 5 && fit; i++) {
      const next = rows.filter(r => { const p = fitted(r); return p > 0 && (r.pts - p) / p < 0.6; });
      if (next.length === kept.length || next.length <= has.length) break;
      kept = next; fit = solve(kept);
    }
    if (!fit) return out;
    const dof = kept.length - has.length;
    const s2 = dof > 0 ? kept.reduce((s, r) => s + (r.pts - fitted(r)) ** 2 / r.pts, 0) / dof : NaN;
    has.forEach((a, i) => {
      const c = fit.coef[i], f = FAMS[a];
      if (!(c > 0)) { out.why[f] = "fit"; return; }
      const se = Math.sqrt(s2 * fit.inv[i][i]), t = t95(dof), up = c + t * se, down = c - t * se;
      // points per $ c +- t se, turned into $ per point (so the interval is not symmetric)
      out[f] = { usd: 1 / c, lo: isFinite(se) ? 1 / up : 0, hi: isFinite(se) && down > 0 ? 1 / down : Infinity,
        days: kept.filter(r => r.x[a] >= SHARE * r.total).length };
      delete out.why[f];
    });
    out.kept = kept.length;
    return out;
  }

  CU.api = { PRICES, FAMS, priceOf, family, usd, cost, rates };
})(window.CU);
