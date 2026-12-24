/* charts.js: the history charts (plain SVG, no dependency).
     1. usage per hour, in % of the 5-hour window, against the pace you can afford;
     2. evolution of the 5h -> week ratio (how many % of the week one full 5-hour window costs), day by day;
     3. tokens by type (fresh input, cache write, cache read, output) and their relative cost, from the local transcripts.
   Each chart has a range: preset buttons, and (charts 1 and 2) a small overview below it, like a market chart:
   drag the window to move it, drag its edges to zoom, click outside to jump there. The range is kept in
   localStorage. While a drag is going on, CU.dragging is true and the page does not re-render.
   Compactness level: below 6 a chart is a small always-open card (no range buttons, no overview, lighter axes);
   6 = the full chart, and the full tokens panel (summary, tables, per-day). Levels 2 to 4 do not draw these charts:
   CU.minis (end of this file) gives each panel a one-line version instead. */
window.CU = window.CU || {};

(function (CU) {
  const t = (k, v) => CU.t(k, v);
  const H = 3600e3, DAY = 24 * H;
  const W = 640, HT = 210, L = 38, R = 12, T = 12, B = 26, MH = 46;      // viewBox, margins, overview height
  const f = n => n.toFixed(1);
  const loc = () => CU.lang === "fr" ? "fr-FR" : "en-GB";
  /* withYear adds the 2-digit year (range labels only; axis ticks stay short) */
  const dm = (ms, withYear) => new Date(ms).toLocaleDateString(loc(), { day: "2-digit", month: "2-digit", ...(withYear ? { year: "2-digit" } : {}) });
  const dmh = (ms, withYear) => new Date(ms).toLocaleString(loc(), { day: "2-digit", month: "2-digit", ...(withYear ? { year: "2-digit" } : {}), hour: "2-digit", minute: "2-digit", hour12: false });
  /* a range label needs the year when its two ends are in different years, or when either end is not in the current year */
  const rangeYear = (a, b) => { const y = ms => new Date(ms).getFullYear(), now = new Date().getFullYear();
    return y(a) !== y(b) || y(a) !== now || y(b) !== now; };
  const niceStep = max => { const raw = max / 4, p = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / p;
    return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p; };
  const k = v => v == null ? "—" : v >= 1e9 ? CU.fmt.num(v / 1e9, 1) + (CU.lang === "fr" ? " Md" : " B") : v >= 1e6 ? CU.fmt.num(v / 1e6, 1) + " M" : v >= 1e3 ? CU.fmt.num(v / 1e3, v >= 1e5 ? 0 : 1) + " k" : String(v);
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

  /* ---------- range state (per chart): span in ms (0 = everything), end in ms (null = follows the present) ---------- */
  const STORE = "cu.ranges";
  let RS = {};
  try { RS = JSON.parse(localStorage.getItem(STORE)) || {}; } catch (e) { /* storage unavailable */ }
  const save = () => { try { localStorage.setItem(STORE, JSON.stringify(RS)); } catch (e) { /* ignore */ } };
  const state = def => RS[def.key] || (RS[def.key] = { span: def.span, end: null });
  function win(s, lo, hi, minSpan) {
    const span = Math.min(s.span ? Math.max(s.span, minSpan) : hi - lo, hi - lo);
    const b = s.end == null ? hi : clamp(s.end, lo + span, hi);
    return [b - span, b];
  }

  /* ---------- 1. usage per hour ---------- */
  const bucketHours = n => n <= 48 ? 1 : n <= 96 ? 3 : n <= 240 ? 6 : n <= 24 * 400 ? 24 : 168;   // never more than ~400 bars
  function bucketStart(ms, bh) {
    const d = new Date(ms);
    if (bh >= 24) d.setHours(0, 0, 0, 0); else d.setHours(Math.floor(d.getHours() / bh) * bh, 0, 0, 0);
    return d.getTime();
  }
  function nextStart(s, bh) {
    const n = bucketStart(s + (bh >= 24 ? bh * H + 6 * H : bh * H + H / 2), bh);
    return n > s ? n : s + bh * H;                                     // DST: never loop
  }
  const hourlyDomain = m => {
    const hi = Math.ceil(Date.now() / H) * H, first = m.firstAt ? Date.parse(m.firstAt) : hi - DAY;
    return [Math.min(Math.floor(first / H) * H, hi - DAY), hi];
  };
  function hourlyBuckets(m, a, b) {
    const bh = bucketHours((b - a) / H), out = [];
    for (let s = bucketStart(a, bh); s < b && out.length < 1200; ) { const e = nextStart(s, bh); out.push({ t: s, e, v: 0 }); s = e; }
    let j = 0;                                                         // hourly5 is sorted by time: one pass
    for (const [iso, v] of m.hourly5) {
      const ts = Date.parse(iso);
      while (j < out.length && ts >= out[j].e) j++;
      if (j < out.length && ts >= out[j].t) out[j].v += v;
    }
    return { bh, bars: out };
  }
  function hourlyPlot(m, a, b, s, lvl = 6) {
    const lite = lvl < 6;
    const { bh, bars } = hourlyBuckets(m, a, b), rate = bh <= 6 ? m.five.paceRate * bh : null;
    const peak = Math.max(...bars.map(d => d.v), rate || 0, 1), step = niceStep(peak * 1.1), max = Math.ceil(peak * 1.1 / step) * step;
    const y = v => HT - B - (HT - B - T) * v / max, bw = (W - L - R) / bars.length, stride = Math.max(1, Math.ceil(bars.length / (lite ? 5 : 9)));
    let grid = "";
    for (let v = 0; v <= max + 1e-9; v += step)
      grid += `<line x1="${L}" x2="${W - R}" y1="${f(y(v))}" y2="${f(y(v))}" stroke="var(--line)"/>`
        + (lite ? "" : `<text x="${L - 6}" y="${f(y(v) + 4)}" text-anchor="end" class="ax">${Math.round(v * 10) / 10}</text>`);
    const body = bars.map((d, i) => {
      const x = L + i * bw, hr = new Date(d.t).getHours(), over = rate != null && d.v > rate;
      const show = bh === 1 || bh >= 24 ? i % stride === 0 : hr === 0;             // 3 h / 6 h bars: label each midnight
      const lbl = !show ? "" : `<text x="${f(x + bw / 2)}" y="${HT - 8}" text-anchor="middle" class="ax">${bh < 24 && hr !== 0 ? hr + " h" : dm(d.t)}</text>`;
      return `<rect x="${f(x + 1.5)}" y="${f(y(d.v))}" width="${f(Math.max(bw - 3, 1))}" height="${f(Math.max(HT - B - y(d.v), 0))}" rx="2" fill="${over ? "var(--clay)" : "var(--blue)"}">`
        + `<title>${bh < 24 ? dmh(d.t) : dm(d.t)} · ${CU.fmt.pct(d.v, 1, 5)}</title></rect>${lbl}`;
    }).join("");
    const line = rate == null ? "" : `<line x1="${L}" x2="${W - R}" y1="${f(y(rate))}" y2="${f(y(rate))}" stroke="var(--clay-ink)" stroke-width="1.5" stroke-dasharray="5 4"/>`;
    return { svg: grid + body + line, bh, total: bars.reduce((s, d) => s + d.v, 0) };
  }
  function hourlyMini(m, lo, hi) {                                      // <= 160 bars over the whole history
    const bin = Math.max(H, Math.ceil((hi - lo) / 160 / H) * H), n = Math.ceil((hi - lo) / bin), v = new Array(n).fill(0);
    for (const [iso, x] of m.hourly5) { const i = Math.floor((Date.parse(iso) - lo) / bin); if (i >= 0 && i < n) v[i] += x; }
    return { kind: "bars", v };
  }

  /* ---------- 2. ratio over time ---------- */
  const ratioDays = m => m.ratioDaily.map(d => Object.assign({ ms: Date.parse(d.day + "T00:00:00Z") + DAY / 2 }, d));
  const ratioDomain = m => { const d = ratioDays(m); return [d[0].ms - DAY / 2, d[d.length - 1].ms + DAY / 2]; };
  function ratioPlot(m, a, b, s, lvl = 6) {
    const lite = lvl < 6;
    const days = ratioDays(m).filter(d => d.ms >= a && d.ms <= b);
    const vals = days.flatMap(d => [d.ratio, d.cum]).filter(v => v != null).concat(m.ratio);
    const lo = Math.floor(Math.min(...vals) - 1), hi = Math.ceil(Math.max(...vals) + 1), step = niceStep(hi - lo);
    const y = v => HT - B - (HT - B - T) * (v - lo) / (hi - lo), x = ms => L + (W - L - R) * (ms - a) / (b - a);
    let grid = "";
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step)
      grid += `<line x1="${L}" x2="${W - R}" y1="${f(y(v))}" y2="${f(y(v))}" stroke="var(--line)"/>`
        + (lite ? "" : `<text x="${L - 6}" y="${f(y(v) + 4)}" text-anchor="end" class="ax">${Math.round(v * 10) / 10}</text>`);
    const path = days.filter(d => d.cum != null).map((d, i) => (i ? "L" : "M") + f(x(d.ms)) + " " + f(y(d.cum))).join(" ");
    const dots = days.map(d => d.ratio == null ? "" :
      `<circle cx="${f(x(d.ms))}" cy="${f(y(d.ratio))}" r="3.5" fill="var(--blue)"><title>${d.day} · ${CU.fmt.pct(d.ratio, 1, 7)} (${t("chart.ratio.tip", { a: CU.fmt.num(d.d5), b: CU.fmt.num(d.d7) })})</title></circle>`).join("");
    const stride = Math.max(1, Math.ceil(days.length / (lite ? 4 : 8)));
    const xl = days.map((d, i) => i % stride ? "" : `<text x="${f(x(d.ms))}" y="${HT - 8}" text-anchor="middle" class="ax">${dm(d.ms)}</text>`).join("");
    const cur = `<line x1="${L}" x2="${W - R}" y1="${f(y(m.ratio))}" y2="${f(y(m.ratio))}" stroke="var(--clay-ink)" stroke-width="1" stroke-dasharray="2 4"/>`;
    return { svg: grid + cur + (path ? `<path d="${path}" fill="none" stroke="var(--clay)" stroke-width="2.5" stroke-linejoin="round"/>` : "") + dots + xl };
  }
  function ratioMini(m, lo, hi) {
    const pts = ratioDays(m).filter(d => d.cum != null);
    if (!pts.length) return { kind: "line", p: [] };
    const vs = pts.map(d => d.cum), mn = Math.min(...vs), mx = Math.max(...vs, mn + 0.5);
    return { kind: "line", p: pts.map(d => [(d.ms - lo) / (hi - lo), 1 - (d.cum - mn) / (mx - mn)]) };
  }

  /* ---------- 3. tokens by type, and what each type costs ---------- */
  /* Relative price of one token of each type, in "plain input tokens" (Anthropic's public price ratios, the same for
     every model; only the base price changes): cache read 0.1x, cache write 1.25x (5 min) or 2x (1 h), output 5x.
     It is an API-price proxy: how the quota itself weights each type is not published. */
  const PRICE = { input: 1, write5: 1.25, write1: 2, read: 0.1, output: 5 };
  function tokenTypes(x) {                     // x: { input, output, cache_read, cache_write, cache_write_1h }
    const w1 = Math.min(x.cache_write_1h || 0, x.cache_write), w5 = x.cache_write - w1;
    return [
      { id: "input", n: x.input, cost: x.input * PRICE.input, color: "var(--blue)" },
      { id: "write", n: x.cache_write, cost: w5 * PRICE.write5 + w1 * PRICE.write1, color: "var(--violet)" },
      { id: "read", n: x.cache_read, cost: x.cache_read * PRICE.read, color: "var(--sage)" },
      { id: "output", n: x.output, cost: x.output * PRICE.output, color: "var(--clay)" },
    ];
  }
  const sum = (a, f) => a.reduce((s, x) => s + f(x), 0);
  const pc = (v, tot) => tot > 0 ? CU.fmt.pct(100 * v / tot, v / tot < 0.1 ? 1 : 0) : "—";
  const times = v => "× " + CU.fmt.num(v, v < 1 ? 1 : v % 1 ? 2 : 0);
  const stack = (types, key, tot, label) => `<div class="share">${types.map(x => x[key] > 0 ?
    `<span style="flex-grow:${x[key]};background:${x.color}" title="${t("chart.tokens.t." + x.id)} · ${pc(x[key], tot)} ${label}"></span>` : "").join("")}</div>`;

  /* The weekly % a day's Code tokens paid for: Claude Code's own part when the per-product split is known (the
     transcripts hold no chat tokens), else the whole rise of that day. The rest is the chats (and Cowork). */
  const codePct = d => d.d7_code != null ? d.d7_code : d.d7;
  /* the same in base points (without the promotions, see plans.py): the only ones that compare from day to day */
  const basePct = d => d.d7_code != null ? (d.d7_code_base != null ? d.d7_code_base : d.d7_code) : (d.d7_base != null ? d.d7_base : d.d7);
  const dayMult = d => d.d7 > 0 && d.d7_base > d.d7 * 1.005 ? d.d7_base / d.d7 : 1;
  const pct7 = v => CU.fmt.pct(v, v < 1 ? 1 : 0, 7);
  /* Unknown split (before breakdown.csv existed): a dash, with the day's total in the tooltip, never the whole rise as Code's. */
  const codeCell = d => d.d7_code == null && d.d7 > 0 ? `<td title="${t("chart.tokens.nosplit", { p: pct7(d.d7) })}">—</td>`
    : `<td>${d.d7_code >= 0.05 ? pct7(d.d7_code) : "—"}</td>`;
  const chatPct = d => d.d7_code != null && d.d7 > 0 ? Math.max(0, d.d7 - d.d7_code) : null;
  /* Per-day optimisation score (0-1): efficiency (tokens per %7 of Code) against the volume-weighted average, softened for small days. */
  function scoreModel(days) {
    const n = d => sum(tokenTypes(d), x => x.n);
    const ds = days.filter(d => !d.old_plan && basePct(d) > 0 && n(d) > 0);
    if (!ds.length) return null;
    const tn = sum(ds, n), td = sum(ds, basePct);
    const v = ds.map(basePct).sort((p, q) => p - q), h = v.length >> 1;
    const refVol = v.length % 2 ? v[h] : (v[h - 1] + v[h]) / 2;
    return tn > 0 ? { ref: tn / td, refVol } : null;
  }
  function scoreOf(sc, n, d7) {
    if (!sc || !(d7 > 0) || !(n > 0)) return null;
    const r = (n / d7) / sc.ref, e = clamp(Math.log2(r), -1, 1), w = clamp(d7 / sc.refVol, 0, 1), eff = 0.5 + 0.5 * e;
    return { r, w, score: (1 - w) * Math.max(0.75, eff) + w * eff };
  }
  function scoreCell(sc, n, d7) {
    const s = scoreOf(sc, n, d7);
    if (!s) return "<td>—</td>";
    const tip = t("chart.tokens.score.tip", { r: CU.fmt.num(s.r, 1), v: CU.fmt.pct(100 * d7 / sc.refVol, 0) });
    return `<td class="score" style="--h:${Math.round(s.score * 120)}" title="${tip}">${CU.fmt.pct(100 * s.score, 0)}</td>`;
  }

  /* folded tables; app.js remembers which ones are open */
  const more = (key, html, label) => `<details class="more" data-more="${key}"><summary>${t(label)}</summary>${html}</details>`;
  const chips = parts => `<div class="chips">${parts.map(p => `<span><i class="dot" style="color:${p.color}"></i>${p.name} <b>${p.value}</b></span>`).join("")}</div>`;
  /* one column per day, stacked: days = [{ day, tip, parts: [{ v, color, tip }] }], oldest first; the total on top when there is room */
  function dayColumns(days, fmt, label) {
    const H_ = 170, top = 20, base = H_ - 24, step = W / days.length, w = Math.min(34, step * 0.7);
    const tot = d => sum(d.parts, p => p.v), max = Math.max(...days.map(tot), 1e-9), every = Math.ceil(days.length / 14);
    const body = days.map((d, i) => {
      const x = (i + 0.5) * step, all = tot(d), shown = d.parts.filter(p => p.v > 0);
      let y = base;
      const cols = shown.map((p, j) => { const h = Math.max(1, (p.v / max) * (base - top)); y -= h;
        return `<rect x="${f(x - w / 2)}" y="${f(y + (j < shown.length - 1 ? 1.5 : 0))}" width="${f(w)}" height="${f(Math.max(h - (j < shown.length - 1 ? 1.5 : 0), 0.8))}" rx="2" fill="${p.color}"><title>${dm(Date.parse(d.day + "T12:00:00Z"))} · ${p.tip}</title></rect>`; }).join("");
      const show = (days.length - 1 - i) % every === 0;
      return cols + (all > 0 && step > 40 ? `<text x="${f(x)}" y="${f(y - 5)}" text-anchor="middle" class="ax">${fmt(all)}</text>` : "")
        + (show ? `<text x="${f(x)}" y="${H_ - 8}" text-anchor="middle" class="ax">${dm(Date.parse(d.day + "T12:00:00Z"))}</text>` : "");
    }).join("");
    return `<svg class="days" viewBox="0 0 ${W} ${H_}" role="img" aria-label="${label}"><line x1="0" x2="${W}" y1="${base}" y2="${base}" stroke="var(--line)"/>${body}</svg>`;
  }

  function tokensPlot(m, a, b, span, lvl = 6) {
    const cut = span ? new Date(Date.now() - (span / DAY - 1) * DAY).toISOString().slice(0, 10) : "";
    const days = m.tokens.days.filter(d => d.day >= cut).reverse();
    const tot = { input: 0, output: 0, cache_read: 0, cache_write: 0, cache_write_1h: 0 };
    let d7 = 0;
    for (const d of days) { for (const q in tot) tot[q] += d[q] || 0; d7 += d.d7 || 0; }
    const types = tokenTypes(tot), all = sum(types, x => x.n), cost = sum(types, x => x.cost);
    const noCache = (tot.input + tot.cache_read + tot.cache_write) * PRICE.input + tot.output * PRICE.output;
    const saving = noCache > 0 ? 100 * (1 - cost / noCache) : null;
        const rows = types.map(x => `<tr><th><span class="dot" style="color:${x.color}"></span>${t("chart.tokens.t." + x.id)}<small>${t("chart.tokens.d." + x.id)}</small></th>`
      + `<td>${k(x.n)}</td><td>${pc(x.n, all)}</td><td>${x.n > 0 ? times(x.cost / x.n) : "—"}</td><td><b>${pc(x.cost, cost)}</b></td></tr>`).join("");
    const maxCost = Math.max(...days.map(d => sum(tokenTypes(d), x => x.cost)), 1);
    const sc = scoreModel(days);
    const drows = days.map(d => {
      const ty = tokenTypes(d), n = sum(ty, x => x.n), c = sum(ty, x => x.cost), p7 = codePct(d), chat = chatPct(d);
      const bar = ty.map(x => `<span style="width:${(x.cost / maxCost * 100).toFixed(1)}%;background:${x.color}" title="${t("chart.tokens.t." + x.id)} · ${k(x.n)} · ${pc(x.cost, c)} ${t("chart.tokens.ofcost")}"></span>`).join("");
      const mu = dayMult(d), tag = mu > 1 ? ` <span class="x2" title="${t("promo.day", { n: CU.fmt.num(mu, mu % 1 ? 1 : 0) })}">×${CU.fmt.num(mu, mu % 1 ? 1 : 0)}</span>` : "";
      return `<tr><th>${dm(Date.parse(d.day + "T12:00:00Z"))}${tag}</th><td><span class="tbar">${bar}</span></td><td>${k(n)}</td>`
        + `<td>${pc(d.cache_read, n)}</td><td>${n > 0 ? k(c) : "—"}</td>${codeCell(d)}`
        + `<td>${chat >= 0.05 ? pct7(chat) : "—"}</td><td>${p7 && n > 0 ? k(n / p7) : "—"}</td>${scoreCell(d.old_plan ? null : sc, n, basePct(d))}</tr>`;
    }).join("");
    const statsHtml = `
        <div class="stats">
          <div><b>${k(all)}</b><span>${t("chart.tokens.s.total")}</span></div>
          <div><b>${pc(tot.cache_read, all)}</b><span>${t("chart.tokens.s.cached", { n: k(tot.cache_read) })}</span></div>
          <div><b>${saving == null ? "—" : "−" + CU.fmt.pct(saving, 0)}</b><span>${t("chart.tokens.s.saving")}</span></div>
        </div>`;
    if (lvl < 6) return { svg: statsHtml };
    const plot = dayColumns([...days].reverse().map(d => ({ day: d.day, parts: tokenTypes(d).map(x => ({ v: x.cost, color: x.color, tip: `${t("chart.tokens.t." + x.id)} · ${k(x.n)}` })) })), k, t("chart.tokens.costday"));
    const visual = `
        <h3 class="sub">${t("chart.tokens.h.tokens")}</h3>${stack(types, "n", all, t("chart.tokens.oftokens"))}
        <h3 class="sub">${t("chart.tokens.h.cost")}</h3>${stack(types, "cost", cost, t("chart.tokens.ofcost"))}
        ${chips(types.map(x => ({ name: t("chart.tokens.t." + x.id), color: x.color, value: pc(x.cost, cost) })))}
        <h3 class="sub">${t("chart.tokens.costday")}</h3>${plot}`;
    const tables = `
        <table class="eqs tokens types"><tr><th></th><td>${t("chart.tokens.c.tokens")}</td><td>${t("chart.tokens.c.pctt")}</td><td>${t("chart.tokens.c.price")}</td><td>${t("chart.tokens.c.pctc")}</td></tr>${rows}</table>
        <p class="note" data-note="tokens">${t("chart.tokens.hitnote")}</p>`;
    return { svg: statsHtml + visual + more("tokens", tables + `
        <h3 class="sub">${t("chart.tokens.byday")}</h3>
        <div class="hscroll"><table class="eqs tokens"><tr><th></th><td></td><td>${t("chart.tokens.c.tokens")}</td><td>${t("chart.tokens.c.cache")}</td><td>${t("chart.tokens.c.cost")}</td><td>${t("chart.tokens.c.week")}</td><td>${t("chart.tokens.c.chat")}</td><td>${t("chart.tokens.c.eff")}</td><td>${t("chart.tokens.c.score")}</td></tr>${drows}</table></div>
        <p class="note" data-note="tokens">${t("chart.tokens.effnote", { ref: sc ? k(sc.ref) : "—" })}</p>`, "more.tables") };
  }

  /* ---------- 4. API cost of the tokens, and the dollars one point of the week is worth (apicost.js) ---------- */
  const usdFmt = (v, d) => v == null || !isFinite(v) ? "∞" : CU.lang === "fr" ? `${CU.fmt.num(v, d)} $` : `$${CU.fmt.num(v, d)}`;
  const usdD = v => usdFmt(v, v >= 100 ? 0 : v >= 10 ? 1 : 2);
  const modelName = id => { const m = /claude-(\w+)-(\d+)(?:-(\d+))?/.exec(id); return m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] ? "." + m[3] : ""}` : id; };
  const FAM_COLOR = { opus: "var(--blue)", sonnet: "var(--violet)", haiku: "var(--sage)", fable: "var(--clay)", other: "var(--muted)" };
  const range = (r, scale) => `${usdD(r.usd * scale)} <small class="ci">(${usdD(r.lo * scale)} – ${usdD(r.hi * scale)})</small>`;
  /* horizontal error bars: one row per rate, a dot at the estimate, the 95 % interval as a line with end caps */
  function errorBars(rows, scale, unit) {
    const RW = 640, RH = 34, LW = 92, RR = 150, top = 8, h = top + rows.length * RH + 22;
    const finite = rows.filter(r => r.rate).flatMap(r => [r.rate.usd, r.rate.lo, isFinite(r.rate.hi) ? r.rate.hi : r.rate.usd * 2]).map(v => v * scale);
    const max = Math.max(...finite, 0.01) * 1.08, step = niceStep(max), xmax = Math.ceil(max / step) * step;
    const x = v => LW + (RW - LW - RR) * Math.min(v, xmax) / xmax;
    let g = "";
    for (let v = 0; v <= xmax + 1e-9; v += step)
      g += `<line x1="${f(x(v))}" x2="${f(x(v))}" y1="${top - 4}" y2="${h - 20}" stroke="var(--line)"/><text x="${f(x(v))}" y="${h - 6}" text-anchor="middle" class="ax">${usdFmt(v, step < 1 ? 1 : 0)}</text>`;
    const body = rows.map((r, i) => {
      if (!r.rate) {                                                   // a model the days cannot measure: its row, said so
        const y = top + i * RH + RH / 2;
        return `<g><text x="${LW - 10}" y="${f(y + 4)}" text-anchor="end" class="ax lbl">${r.label}</text>
          <text x="${LW + 6}" y="${f(y + 4)}" class="ax none">${t("chart.api.why." + r.why)}</text></g>`;
      }
      const y = top + i * RH + RH / 2, lo = x(r.rate.lo * scale), open = !isFinite(r.rate.hi), hi = x(open ? xmax : r.rate.hi * scale), c = r.color;
      const tip = `${r.label} · ${usdD(r.rate.usd * scale)} ${unit} · 95 % : ${usdD(r.rate.lo * scale)} – ${usdD(r.rate.hi * scale)} · ${t("chart.api.days", { n: r.rate.days })}`;
      return `<g><title>${tip}</title>
        <text x="${LW - 10}" y="${f(y + 4)}" text-anchor="end" class="ax lbl">${r.label}</text>
        <line x1="${f(lo)}" x2="${f(hi)}" y1="${f(y)}" y2="${f(y)}" stroke="${c}" stroke-width="2.5"${open ? ' stroke-dasharray="4 3"' : ""}/>
        <line x1="${f(lo)}" x2="${f(lo)}" y1="${f(y - 7)}" y2="${f(y + 7)}" stroke="${c}" stroke-width="2"/>
        ${open ? "" : `<line x1="${f(hi)}" x2="${f(hi)}" y1="${f(y - 7)}" y2="${f(y + 7)}" stroke="${c}" stroke-width="2"/>`}
        <circle cx="${f(x(r.rate.usd * scale))}" cy="${f(y)}" r="5.5" fill="${c}" stroke="var(--card)" stroke-width="2"/>
        <text x="${RW - RR + 12}" y="${f(y + 4)}" class="ax val">${usdD(r.rate.usd * scale)} ${unit}${r.rate.days < 3 ? " ⚠" : ""}</text></g>`;
    }).join("");
    return `<svg class="ebars" viewBox="0 0 ${RW} ${h}" role="img" aria-label="${t("chart.api.h.rate")}">${g}${body}</svg>`;
  }
  /* The rates are measured in base points; what is shown is the value of a point right now (a "2x" offer doubles it). */
  function atRate(R, mult) {
    if (!(mult > 1)) return R;
    const out = Object.assign({}, R);
    for (const f of CU.api.FAMS) if (R[f]) out[f] = Object.assign({}, R[f], { usd: R[f].usd * mult, lo: R[f].lo * mult, hi: R[f].hi * mult });
    return out;
  }
  function apiPlot(m, span, lvl = 6) {
    const cut = span ? new Date(Date.now() - (span / DAY - 1) * DAY).toISOString().slice(0, 10) : "";
    const days = m.tokens.days.filter(d => d.day >= cut), c = CU.api.cost(days), R = atRate(CU.api.rates(m.tokens, m.breakdown), m.mult);
    const FNAME = { opus: "Opus", sonnet: "Sonnet", fable: "Fable", haiku: "Haiku" };
    const fams = CU.api.FAMS.map(f => [f, R[f]]), measured = fams.filter(([, r]) => r);
    const main = R.opus || R.sonnet, left7 = 100 - m.seven.used, left5 = (100 - m.five.used) / 100 * m.ratio;
    const statsHtml = `
        <div class="stats">
          <div><b>${usdD(c.total)}</b><span>${t("chart.api.s.total")}</span></div>
          <div><b>${main ? usdD(main.usd) : "—"}</b><span>${t("chart.api.s.rate", { model: R.opus ? "Opus" : "Sonnet" })}</span></div>
          <div><b>${main ? usdD(main.usd * left7) : "—"}</b><span>${t("chart.api.s.left")}</span></div>
        </div>`;
    if (lvl < 6) return { svg: statsHtml, total: c.total };
    const models = Object.entries(c.byModel).sort((a, b) => b[1].usd - a[1].usd);
    const mrows = models.map(([id, x]) => { const p = CU.api.priceOf(id);
      return `<tr><th><span class="dot" style="color:${FAM_COLOR[CU.api.family(id)]}"></span>${modelName(id)}<small>${p ? `${usdFmt(p.input, p.input < 1 ? 2 : 0)} / ${usdFmt(p.output, p.output < 1 ? 2 : 0)} ${t("chart.api.perM")}` : ""}</small></th>`
        + `<td>${k(x.tokens)}</td><td>${k(x.output)}</td><td><b>${usdD(x.usd)}</b></td><td>${pc(x.usd, c.total)}</td></tr>`; }).join("");
    const bars = models.length ? `<div class="share">${models.map(([id, x]) => x.usd > 0 ? `<span style="flex-grow:${x.usd};background:${FAM_COLOR[CU.api.family(id)]}" title="${modelName(id)} · ${usdD(x.usd)}"></span>` : "").join("")}</div>` : "";
    const has5 = m.five.has;
    const left = fams.map(([fam, r]) => `<tr><th><span class="dot" style="color:${FAM_COLOR[fam]}"></span>${FNAME[fam]}${r && r.days < 3 ? " ⚠" : ""}</th>`
      + (r ? `${has5 ? `<td>${range(r, left5)}</td><td>${range(r, m.ratio)}</td>` : ""}<td>${range(r, left7)}</td><td>${range(r, 100)}</td>`
        : `<td colspan="${has5 ? 4 : 2}" class="none">${t("chart.api.why." + R.why[fam])}</td>`) + `</tr>`).join("");
    const rateHtml = `<h3 class="sub">${t("chart.api.h.rate")}</h3>
        ${errorBars(fams.map(([fam, r]) => ({ label: FNAME[fam], color: FAM_COLOR[fam], rate: r, why: R.why[fam] })), 1, t("chart.api.perPt"))}
        ${m.promo ? `<p class="promo-line">${t("promo.api", { n: m.mult, end: CU.fmt.dayTime(new Date(m.promo.end)) })}</p>` : ""}
        <p class="note" data-note="api">${t("chart.api.ratenote", { n: R.kept, all: R.days })}</p>`;
    return { total: c.total, svg: statsHtml + `
        <h3 class="sub">${t("chart.api.h.models")}</h3>${bars}
        ${chips(models.filter(([, x]) => x.usd > 0).map(([id, x]) => ({ name: modelName(id), color: FAM_COLOR[CU.api.family(id)], value: usdD(x.usd) })))}
        ${measured.length ? rateHtml : `<p class="note">${t("chart.api.norate")}</p>`}
        ${more("api", `<div class="hscroll"><table class="eqs tokens types"><tr><th></th><td>${t("chart.tokens.c.tokens")}</td><td>${t("chart.api.c.output")}</td><td>${t("chart.api.c.usd")}</td><td>${t("chart.tokens.c.pctc")}</td></tr>${mrows}</table></div>
        ${measured.length ? `
        <h3 class="sub">${t("chart.api.h.left")}</h3>
        <div class="hscroll"><table class="eqs tokens"><tr><th></th>${has5 ? `<td>${t("chart.api.c.left5")}</td><td>${t("chart.api.c.full5")}</td>` : ""}<td>${t("chart.api.c.left7")}</td><td>${t("chart.api.c.full7")}</td></tr>${left}</table></div>` : ""}`, "more.tables")}` };
  }

  /* ---------- the chart definitions ---------- */
  const P = (key, ms) => [key, ms];
  const DEFS = {
    hourly: {
      key: "hourly", span: DAY, minSpan: 6 * H, presets: [P("24h", DAY), P("3d", 3 * DAY), P("7d", 7 * DAY), P("14d", 14 * DAY), P("all", 0)],
      ready: m => m.five.has && m.hourly5 && m.hourly5.length, domain: hourlyDomain, mini: hourlyMini, plot: hourlyPlot,
      label: (r, a, b) => { const yr = rangeYear(a, b); return `${dmh(a, yr)} → ${dmh(b, yr)} · ${r.bh < 24 ? t("chart.bucket.h", { n: r.bh }) : r.bh >= 168 ? t("chart.bucket.w") : t("chart.bucket.d")} · ${t("chart.hourly.total", { n: CU.fmt.pct(r.total, 0, 5) })}`; },
      hint: (m, r) => t("chart.hourly.total", { n: CU.fmt.pct(r.total, 0, 5) }),
      note: m => t("chart.hourly.note", { rate: CU.fmt.pct(m.five.paceRate, 1, 5) }),
      legend: () => "", title: "chart.hourly.title",
    },
    ratio: {
      key: "ratio", span: 0, minSpan: 3 * DAY, presets: [P("7d", 7 * DAY), P("14d", 14 * DAY), P("all", 0)],
      ready: m => m.five.has && m.ratioDaily.length >= 2, domain: ratioDomain, mini: ratioMini, plot: ratioPlot,
      label: (r, a, b, m) => { const yr = rangeYear(a, b); return `${dm(a, yr)} → ${dm(b, yr)} · ${t("chart.ratio.now", { n: CU.fmt.pct(m.ratio, 1, 7) })}`; },   // the header figure is hidden once the panel is open
      hint: m => t("chart.ratio.now", { n: CU.fmt.pct(m.ratio, 1, 7) }), note: () => t("chart.ratio.note"),
      legend: () => `<ul class="legend chart-legend"><li><span class="dot" style="color:var(--blue)"></span><span class="lbl">${t("chart.ratio.day")}</span></li>`
        + `<li><span class="dot" style="color:var(--clay)"></span><span class="lbl">${t("chart.ratio.cum")}</span></li></ul>`,
      title: "chart.ratio.title",
    },
    tokens: {
      key: "tokens", span: 7 * DAY, minSpan: DAY, presets: [P("7d", 7 * DAY), P("14d", 14 * DAY), P("30d", 30 * DAY), P("all", 0)],
      ready: m => m.tokens && m.tokens.days.length, noMini: true, html: true, title: "chart.tokens.title",
      domain: () => { const hi = Date.now(); return [hi - DAY, hi]; },
      plot: (m, a, b, s, lvl) => tokensPlot(m, a, b, s.span, lvl),
      label: () => "", hint: m => { const w = m.tokens.week, all = w.input + w.output + w.cache_read + w.cache_write;
        return t("chart.tokens.hit", { n: pc(w.cache_read, all) }); }, note: () => t("chart.tokens.note"), legend: () => "",
    },
    api: {
      key: "api", span: 7 * DAY, minSpan: DAY, presets: [P("7d", 7 * DAY), P("14d", 14 * DAY), P("30d", 30 * DAY), P("all", 0)],
      ready: m => m.tokens && m.tokens.days.some(d => d.models), noMini: true, html: true, title: "chart.api.title",
      domain: () => { const hi = Date.now(); return [hi - DAY, hi]; },
      plot: (m, a, b, s, lvl) => apiPlot(m, s.span, lvl),
      label: () => "", hint: (m, r) => t("chart.api.hint", { n: usdD(r.total) }), note: () => t("chart.api.note"), legend: () => "",
    },
  };

  /* what a chart shows for the current range */
  function parts(def, m, lvl = 6) {
    const s = state(def), [lo, hi] = def.domain(m), [a, b] = win(s, lo, hi, def.minSpan), r = def.plot(m, a, b, s, lvl);
    return { s, lo, hi, a, b, r, label: def.label(r, a, b, m) };
  }
  const pressed = (def, p, span, lo, hi, a, b) => def.html ? p === span : (p ? Math.abs((b - a) - Math.min(p, hi - lo)) < 1000 : b - a >= hi - lo - 1000);

  /* overview below the chart: the whole history, the visible window highlighted */
  const mx = (ms, lo, hi) => L + (W - L - R) * (ms - lo) / (hi - lo);
  function miniBody(def, m, lo, hi) {
    const d = def.mini(m, lo, hi), w = W - L - R;
    if (d.kind === "bars") {
      const mx_ = Math.max(...d.v, 1), bw = w / d.v.length;
      return d.v.map((v, i) => v > 0 ? `<rect class="mb" x="${f(L + i * bw)}" y="${f(MH - 4 - (MH - 8) * v / mx_)}" width="${f(Math.max(bw - 0.4, 0.6))}" height="${f((MH - 8) * v / mx_)}"/>` : "").join("");
    }
    const path = d.p.map((q, i) => (i ? "L" : "M") + f(L + w * q[0]) + " " + f(4 + (MH - 8) * q[1])).join(" ");
    return path ? `<path class="ml" d="${path}"/>` : "";
  }
  function place(svg, lo, hi, a, b) {
    const xa = mx(a, lo, hi), xb = mx(b, lo, hi), set = (c, o) => { const e = svg.querySelector("." + c); for (const q in o) e.setAttribute(q, o[q]); };
    set("dl", { x: L, width: Math.max(xa - L, 0) });
    set("dr", { x: xb, width: Math.max(W - R - xb, 0) });
    set("win", { x: f(xa), width: f(Math.max(xb - xa, 1)) });
    set("hl", { x: f(xa - 3) });
    set("hr", { x: f(xb - 3) });
  }

  const qbtn = key => `<button type="button" class="qbtn" data-note-for="${key}" aria-label="${t("notes.one")}" title="${t("notes.one")}">?</button>`;
  function card(def, m, lvl) {
    const p = parts(def, m, lvl);
    if (lvl < 6) {                                                      // small version: always open, no range controls
      const plot = def.html ? `<div class="plot">${p.r.svg}</div>` : `<svg class="plot" viewBox="0 0 ${W} ${HT}" role="img" aria-label="${t(def.title)}">${p.r.svg}</svg>`;
      return `
      <section class="card chart lite" data-key="${def.key}" data-level="${lvl}">
        <div class="card-head"><h2>${t(def.title)}</h2><span class="hint">${def.hint(m, p.r)}</span>${qbtn(def.key)}</div>
        ${plot}${def.html ? "" : def.legend()}
        <p class="note" data-note="${def.key}">${def.note(m)}</p>
      </section>`;
    }
    const buttons = def.presets.map(([key, ms]) =>
      `<button type="button" data-span="${ms}" aria-pressed="${pressed(def, ms, p.s.span, p.lo, p.hi, p.a, p.b)}">${t("range." + key)}</button>`).join("");
    const mini = def.noMini ? "" : `
        <svg class="mini" viewBox="0 0 ${W} ${MH}" tabindex="0" role="slider" aria-orientation="horizontal" aria-valuemin="0" aria-valuemax="100"
             aria-valuenow="50" aria-valuetext="${p.label}" aria-label="${t("chart.range.aria")}">${miniBody(def, m, p.lo, p.hi)}
          <rect class="dim dl" y="0" height="${MH}"/><rect class="dim dr" y="0" height="${MH}"/>
          <rect class="win" y="0.5" height="${MH - 1}" rx="3"/><rect class="hdl hl" y="${MH / 2 - 10}" width="6" height="20" rx="2"/><rect class="hdl hr" y="${MH / 2 - 10}" width="6" height="20" rx="2"/>
        </svg>`;
    const html = `
      <details class="card chart" data-key="${def.key}" data-level="${lvl}">
        <summary><h2>${t(def.title)}</h2><span class="hint">${def.hint(m, p.r)}</span>${qbtn(def.key)}</summary>
        <div class="presets seg" role="group" aria-label="${t(def.title)}">${buttons}</div>
        ${def.html ? `<div class="plot">${p.r.svg}</div>` : `<svg class="plot" viewBox="0 0 ${W} ${HT}" role="img" aria-label="${t(def.title)}">${p.r.svg}</svg>`}
        ${mini}
        <p class="rlabel">${p.label}${def.noMini ? "" : ` <span class="note" data-note="${def.key}">${t("chart.range.hint")}</span>`}</p>
        ${def.legend()}
        <p class="note" data-note="${def.key}">${def.note(m)}</p>
      </details>`;
    return html;
  }

  /* after a change of range: redraw the plot, the label, the window and the buttons, never the overview itself */
  function refresh(el) {
    const def = DEFS[el.dataset.key], m = CU.lastModel;
    if (!def || !m) return;
    const p = parts(def, m, +el.dataset.level || 6), plot = el.querySelector(".plot");
    plot.innerHTML = p.r.svg;
    const rl = el.querySelector(".rlabel");
    if (rl && rl.firstChild && rl.firstChild.nodeType === 3) rl.firstChild.textContent = p.label + " ";
    el.querySelector("summary .hint").innerHTML = def.hint(m, p.r);
    el.querySelectorAll(".presets button").forEach(b => b.setAttribute("aria-pressed", String(pressed(def, +b.dataset.span, p.s.span, p.lo, p.hi, p.a, p.b))));
    const svg = el.querySelector("svg.mini");
    if (svg) { place(svg, p.lo, p.hi, p.a, p.b); aria(svg, p); }
  }
  function aria(svg, p) {                                              // what a screen reader says about the window
    svg.setAttribute("aria-valuenow", String(Math.round(((p.a + p.b) / 2 - p.lo) / (p.hi - p.lo) * 100)));
    svg.setAttribute("aria-valuetext", p.label);
  }

  CU.charts = function (m, keys, lvl = 6) {                             // keys: which charts (default: all); lvl: compactness level
    CU.lastModel = m;
    return Object.values(DEFS).filter(d => (!keys || keys.includes(d.key)) && d.ready(m)).map(d => card(d, m, lvl)).join("");
  };
  CU.charts.internals = { tokensPlot, hourlyBuckets, bucketHours };                 // for the tests (test_audit.py)
  CU.chartsAfterRender = function (root) {                              // window rectangles need the overview to exist
    const m = CU.lastModel;
    root.querySelectorAll(".chart").forEach(el => {
      const def = DEFS[el.dataset.key], svg = el.querySelector("svg.mini");
      if (def && svg && m) { const p = parts(def, m, +el.dataset.level || 6); place(svg, p.lo, p.hi, p.a, p.b); aria(svg, p); }
    });
  };

  /* ---------- levels 2 to 4: every panel as a few lines ----------
     One card, one row per panel. Level 2 = the essentials of each panel; 3 adds a second figure; 4 a small drawing. */
  const seg = (v, c, tip) => v > 0 ? `<span style="flex-grow:${v};background:${c}" title="${tip}"></span>` : "";
  const PALETTE = ["var(--clay)", "var(--blue)", "var(--sage)", "var(--violet)"];
  function miniTokens(m, L) {
    const w = m.tokens && m.tokens.week;
    if (!w) return null;
    const types = tokenTypes(w), all = sum(types, x => x.n), cost = sum(types, x => x.cost);
    if (!(all > 0)) return null;
    const bar = `<div class="share">${types.map(x => seg(x.n, x.color, `${t("chart.tokens.t." + x.id)} · ${pc(x.n, all)}`)).join("")}</div>`;
    const noCache = (w.input + w.cache_read + w.cache_write) * PRICE.input + w.output * PRICE.output;
    const parts_ = [`<b>${k(all)}</b>`];
    if (L >= 3) parts_.push(t("mini.cached", { n: pc(w.cache_read, all) }));
    if (L >= 4 && noCache > 0) parts_.push(t("mini.saving", { n: CU.fmt.pct(100 * (1 - cost / noCache), 0) }));
    return { key: "tokens", title: t("mini.tokens"), body: bar, figs: parts_.join(" · ") };
  }
  function miniRatio(m, L) {
    if (!m.five.has) return null;
    const days = ratioDays(m), last = days.length ? days[days.length - 1] : null;
    const figs = [`<b>${CU.fmt.pctH(m.ratio, 1, 7)}</b>`];
    if (L >= 3 && last && last.ratio != null) figs.push(t("mini.ratio.day", { n: CU.fmt.pctH(last.ratio, 1, 7) }));
    let body = L < 2 ? `<div class="share"><span style="flex:0 0 ${Math.min(100, Math.max(m.ratio, 0)).toFixed(1)}%;background:var(--clay)"></span></div>` : "";   // level 1: a plain bar
    if (L >= 4) {
      const pts = days.filter(d => d.cum != null).slice(-30);
      if (pts.length >= 2) {
        const vs = pts.map(d => d.cum), mn = Math.min(...vs), mxv = Math.max(...vs, mn + 0.5);
        const path = pts.map((d, i) => (i ? "L" : "M") + f(i / (pts.length - 1) * 100) + " " + f(2 + 16 * (1 - (d.cum - mn) / (mxv - mn)))).join(" ");
        body = `<svg class="spark" viewBox="0 0 100 20" preserveAspectRatio="none" role="img" aria-label="${t("mini.ratio")}"><path d="${path}" fill="none" stroke="var(--clay)" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
      }
    }
    return { key: "ratio", title: t("mini.ratio"), body, figs: figs.join(" · ") };
  }
  function miniHourly(m, L) {
    if (!m.five.has || !m.hourly5 || !m.hourly5.length) return null;
    const end = Math.floor(Date.now() / H) * H, v = new Array(24).fill(0);
    for (const [iso, x] of m.hourly5) { const i = 23 - Math.floor((end - Date.parse(iso)) / H); if (i >= 0 && i < 24) v[i] += x; }
    const mxv = Math.max(...v, 0), total = sum(v, x => x), pk = v.indexOf(mxv);
    if (!(total > 0)) return null;
    const hr = i => new Date(end - (23 - i) * H).getHours();
    const tip = (x, i) => `${hr(i)} h · ${CU.fmt.pct(x, 1, 5)}`;
    const body = L >= 4
      ? `<div class="hbars">${v.map((x, i) => `<span style="height:${Math.max(4, 100 * x / mxv).toFixed(0)}%" class="${i === pk ? "pk" : ""}" title="${tip(x, i)}"></span>`).join("")}</div>`
      : `<div class="heat">${v.map((x, i) => `<span style="${x > 0 ? "opacity:" + (0.25 + 0.75 * x / mxv).toFixed(2) : "background:var(--track)"}" class="${L >= 3 && i === pk ? "pk" : ""}" title="${tip(x, i)}"></span>`).join("")}</div>`;
    const figs = [`<b>${CU.fmt.pctH(total, 0, 5)}</b> ${t("mini.hourly.24h")}`];
    if (L >= 3) figs.push(t("mini.peak", { h: hr(pk) + " h" }));
    return { key: "hourly", title: t("mini.hourly"), body, figs: figs.join(" · ") };
  }
  function miniBreakdown(m, L) {
    const rows = (m.breakdown || []).filter(r => r.share > 0).sort((a, b) => b.share - a.share);
    if (!rows.length) return null;
    const bar = `<div class="share">${rows.map((r, i) => seg(r.share, PALETTE[i % PALETTE.length], `${esc(r.name)} · ${CU.fmt.pct(r.share)}`)).join("")}</div>`;
    const figs = L >= 3 ? rows.slice(0, L >= 4 ? 3 : 1).map(r => `${esc(r.name)} <b>${CU.fmt.pct(r.share)}</b>`).join(" · ") : t("breakdown.count", { n: rows.length });
    return { key: "breakdown", title: t("mini.breakdown"), body: bar, figs: rows.length === 1 && L < 3 ? t("breakdown.count.one") : figs };
  }
  function miniApi(m, L) {
    if (!m.tokens || !CU.api) return null;
    const week = CU.api.cost(m.tokens.days.filter(d => d.day >= new Date(Date.now() - 6 * DAY).toISOString().slice(0, 10)));
    if (!(week.total > 0)) return null;
    const R = atRate(CU.api.rates(m.tokens, m.breakdown), m.mult), r = R.opus || R.sonnet, figs = [`<b>${usdD(week.total)}</b> ${t("mini.api.7d")}`];
    if (L >= 3 && r) figs.push(`${usdD(r.usd)} ${t("chart.api.perPt")}`);
    if (L >= 4 && r) figs.push(t("mini.api.left", { n: usdD(r.usd * (100 - m.seven.used)) }));
    return { key: "api", title: t("mini.api"), body: "", figs: figs.join(" · ") };
  }
  const esc = x => String(x).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  /* panels: { tokens, ratio, hourly, breakdown } booleans (settings); the card is empty -> "" */
  CU.minis = function (m, L, panels = {}) {
    CU.lastModel = m;
    const on = key => panels[key] !== false;
    const rows = [on("tokens") && miniTokens(m, L), on("ratio") && miniRatio(m, L), on("hourly") && miniHourly(m, L), on("breakdown") && miniBreakdown(m, L), on("api") && miniApi(m, L)].filter(Boolean);
    if (L < 2) {                                                           // level 1: the bars only, no text (still a tooltip on each cell)
      const bars = rows.filter(r => r.body);
      return bars.length ? `<section class="card minis lvl1" role="group" aria-label="${t("mini.aria")}">${bars.map(r => `<div class="mrow" data-mini="${r.key}" title="${r.title} · ${r.figs.replace(/<[^>]+>/g, "")}"><div class="mbody">${r.body}</div></div>`).join("")}</section>` : "";
    }
    if (!rows.length) return "";
    return `<section class="card minis lvl${L}" role="group" aria-label="${t("mini.aria")}">${rows.map(r => `
        <div class="mrow" data-mini="${r.key}"><span class="mlabel">${r.title}</span>${r.body ? `<div class="mbody">${r.body}</div>` : ""}<span class="mfigs">${r.figs}</span></div>`).join("")}
      </section>`;
  };

  /* The page is rebuilt every 10 s: keep the keyboard focus on the same control (mini view, range button, title). */
  CU.captureFocus = function (root) {
    const a = document.activeElement, el = a && a.closest && root.contains(a) ? a.closest(".chart") : null;
    if (!el) return () => {};
    const key = el.dataset.key;
    let sel = null;
    if (a.matches("svg.mini")) sel = "svg.mini";
    else if (a.matches("summary")) sel = "summary";
    else if (a.matches(".presets button")) sel = `.presets button:nth-child(${[...a.parentNode.children].indexOf(a) + 1})`;
    return () => {
      const n = sel && root.querySelector(`.chart[data-key="${key}"] ${sel}`);
      if (n) n.focus({ preventScroll: true });
    };
  };

  /* keyboard on the overview: arrows move the window, up/down (or + / -) zoom, Home / End jump to the start / the present */
  document.addEventListener("keydown", e => {
    const svg = e.target.closest && e.target.closest("svg.mini");
    if (!svg || !CU.lastModel) return;
    const el = svg.closest(".chart"), def = DEFS[el.dataset.key], s = state(def);
    const [lo, hi] = def.domain(CU.lastModel), [a, b] = win(s, lo, hi, def.minSpan);
    const span = b - a, step = Math.max(def.key === "hourly" ? H : DAY, span / 10), c = (a + b) / 2;
    let na = a, nb = b;
    switch (e.key) {
      case "ArrowLeft": na -= step; nb -= step; break;
      case "ArrowRight": na += step; nb += step; break;
      case "ArrowUp": case "+": { const sp = Math.max(def.minSpan, span * 0.7); na = c - sp / 2; nb = c + sp / 2; break; }
      case "ArrowDown": case "-": { const sp = Math.min(hi - lo, span / 0.7); na = c - sp / 2; nb = c + sp / 2; break; }
      case "Home": na = lo; nb = lo + span; break;
      case "End": nb = hi; na = hi - span; break;
      default: return;
    }
    e.preventDefault();
    const sp = Math.min(nb - na, hi - lo);
    if (na < lo) { na = lo; nb = lo + sp; }
    if (nb > hi) { nb = hi; na = hi - sp; }
    s.span = nb - na; s.end = nb >= hi - (hi - lo) * 0.004 ? null : nb;
    save(); refresh(el);
  });

  /* ---------- interaction (delegated: the page is re-rendered often) ---------- */
  let drag = null;
  document.addEventListener("click", e => {
    const b = e.target.closest && e.target.closest(".chart .presets button");
    if (!b) return;
    const el = b.closest(".chart"), def = DEFS[el.dataset.key], s = state(def);
    s.span = +b.dataset.span; s.end = null;
    save(); refresh(el);
  });
  document.addEventListener("pointerdown", e => {
    const svg = e.target.closest && e.target.closest("svg.mini");
    if (!svg || !CU.lastModel) return;
    const el = svg.closest(".chart"), def = DEFS[el.dataset.key], m = CU.lastModel, s = state(def);
    const [lo, hi] = def.domain(m), [a, b] = win(s, lo, hi, def.minSpan), r = svg.getBoundingClientRect(), k_ = r.width / W;
    const px = ms => r.left + mx(ms, lo, hi) * k_, x = e.clientX, edge = e.pointerType === "touch" ? 22 : 9;
    let mode = Math.abs(x - px(a)) <= edge ? "l" : Math.abs(x - px(b)) <= edge ? "r" : x > px(a) && x < px(b) ? "m" : "c", a0 = a, b0 = b;
    if (mode === "c") {                                               // click outside: centre the window there
      const at = lo + (x - px(lo)) / (px(hi) - px(lo)) * (hi - lo), span = b - a;
      a0 = clamp(at - span / 2, lo, hi - span); b0 = a0 + span; mode = "m";
    }
    drag = { svg, el, def, lo, hi, mode, a0, b0, x0: x, perMs: (W - L - R) * k_ / (hi - lo) };
    svg.setPointerCapture(e.pointerId);
    CU.dragging = true;
    e.preventDefault();
    apply(x);
  });
  function apply(x) {
    const d = drag, dms = (x - d.x0) / d.perMs, min = d.def.minSpan;
    let a = d.a0, b = d.b0;
    if (d.mode === "m") { const sh = clamp(dms, d.lo - d.a0, d.hi - d.b0); a += sh; b += sh; }
    else if (d.mode === "l") a = clamp(d.a0 + dms, d.lo, d.b0 - Math.min(min, d.b0 - d.lo));
    else b = clamp(d.b0 + dms, d.a0 + Math.min(min, d.hi - d.a0), d.hi);
    const s = state(d.def);
    s.span = b - a; s.end = b >= d.hi - (d.hi - d.lo) * 0.004 ? null : b;
    refresh(d.el);
  }
  document.addEventListener("pointermove", e => { if (drag) apply(e.clientX); });

  /* Main plot (charts with an overview): drag to move the range, pinch with two fingers to zoom. A press that
     barely moves is a tap: it is left to the tooltip (CU.tip). */
  const touch = { pts: new Map(), el: null, start: null };
  function plotRange(el) {
    const def = DEFS[el.dataset.key], m = CU.lastModel, s = state(def), [lo, hi] = def.domain(m), [a, b] = win(s, lo, hi, def.minSpan);
    return { def, s, lo, hi, a, b };
  }
  document.addEventListener("pointerdown", e => {
    const svg = e.target.closest && e.target.closest("svg.plot");
    const el = svg && svg.closest(".chart");
    if (!el || !CU.lastModel || !el.querySelector("svg.mini")) return;
    touch.pts.set(e.pointerId, e.clientX);
    if (touch.el !== el) { touch.el = el; touch.pts = new Map([[e.pointerId, e.clientX]]); }
    const r = svg.getBoundingClientRect(), xs = [...touch.pts.values()];
    touch.start = Object.assign(plotRange(el), { xs, px: (W - L - R) * r.width / W, left: r.left + L * r.width / W, moved: false });
    try { svg.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
  });
  document.addEventListener("pointermove", e => {
    if (!touch.start || !touch.pts.has(e.pointerId)) return;
    touch.pts.set(e.pointerId, e.clientX);
    const st = touch.start, xs = [...touch.pts.values()], span0 = st.b - st.a, perPx = span0 / st.px;
    let a, b;
    if (xs.length >= 2 && st.xs.length >= 2) {                         // pinch: keep the point under the fingers' middle
      const d0 = Math.abs(st.xs[0] - st.xs[1]) || 1, d1 = Math.abs(xs[0] - xs[1]) || 1;
      const span = clamp(span0 * d0 / d1, st.def.minSpan, st.hi - st.lo);
      const c0 = st.a + ((st.xs[0] + st.xs[1]) / 2 - st.left) * perPx, f_ = (c0 - st.a) / span0;
      const c1 = (xs[0] + xs[1]) / 2;
      a = c0 - f_ * span - (c1 - (st.xs[0] + st.xs[1]) / 2) * span / st.px; b = a + span;
    } else {
      const dx = xs[0] - st.xs[0];
      if (!st.moved && Math.abs(dx) < 6) return;
      a = st.a - dx * perPx; b = st.b - dx * perPx;
    }
    st.moved = true; CU.dragging = true;
    const span = b - a;
    if (a < st.lo) { a = st.lo; b = a + span; }
    if (b > st.hi) { b = st.hi; a = b - span; }
    st.s.span = b - a; st.s.end = b >= st.hi - (st.hi - st.lo) * 0.004 ? null : b;
    refresh(touch.el);
  });
  const endTouch = e => {
    if (!touch.pts.delete(e.pointerId)) return;
    if (touch.start && touch.start.moved) { CU.tipSuppress = Date.now(); save(); }
    if (touch.pts.size && touch.start) {                               // one finger left: go on from the current range
      const pr = plotRange(touch.el);
      touch.start = Object.assign({}, touch.start, { xs: [...touch.pts.values()], a: pr.a, b: pr.b });
      return;
    }
    touch.start = null; touch.el = null;
    if (!drag) CU.dragging = false;
  };
  document.addEventListener("pointerup", endTouch);
  document.addEventListener("pointercancel", endTouch);
  const stop = () => { if (!drag) return; drag = null; CU.dragging = false; save(); };
  document.addEventListener("pointerup", stop);
  document.addEventListener("pointercancel", stop);
})(window.CU);
