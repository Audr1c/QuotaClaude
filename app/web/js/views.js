/* views.js: the two presentations. Each one receives the model (CU.compute) and returns HTML.
   Colors: blue = 5-hour window; orange (clay) = everything that is about the week. */
window.CU = window.CU || {};

(function (CU) {
  const BLUE = "var(--blue)", BLUE_INK = "var(--blue-ink)", CLAY = "var(--clay)", CLAY_INK = "var(--clay-ink)";
  const t = (k, v) => CU.t(k, v);
  const pct = (v, d, w) => CU.fmt.pct(v, d, w), pctH = (v, d, w) => CU.fmt.pctH(v, d, w);
  const num = (v, d) => CU.fmt.num(v, d);
  const big = (v, w) => `${Math.round(v)}<tspan font-size="0.48em">%</tspan><tspan font-size="0.3em" dy="-0.9em" fill-opacity="0.7">${w}</tspan>`;

  const pill = (st, prefix = "") => st ? `<span class="pill ${st.kind}">${prefix}${t("status." + st.kind, { n: st.n })}</span>` : "";
  const FULL = 85;                                       // % from which a ring turns red: same threshold as the tracker-bars mod.
                                                         // Not in the compact view: two red rings could not be told apart
  const ringColor = (used, color) => used >= FULL ? "var(--full)" : color;
  /* the 5-hour usage at which the week would be on its pace: only a number when one window can reach it */
  const limit5 = v => v == null ? "—" : v < 0 ? t("limit5.over") : v > 100 ? t("limit5.free") : pctH(v, 0, 5);
  const li = (kind, color, lbl, val, ink = color) =>
    `<li><span class="${kind}" style="color:${color || "inherit"}"></span><span class="lbl">${lbl}</span>`
    + `<b${kind === "sp" ? "" : ` style="color:${ink}"`}>${val}</b></li>`;
  /* the running promotion, next to the title of the week's gauge */
  const promoPill = m => m.promo ? `<span class="pill promo" title="${t("promo.tip", { n: m.mult, end: CU.fmt.dayTime(new Date(m.promo.end)) })}">${t("promo.pill", { n: m.mult, end: CU.fmt.day(new Date(m.promo.end)) })}</span>` : "";
  const resetText = w => w.active
    ? t(w.used >= 100 ? "reset.full" : "reset.in", { left: CU.fmt.left(w.left), when: CU.fmt.when(w.reset) })
    : t("reset.none");

  /* where the pace leads at the reset: a %, and the time it fills up when it does not fit */
  const landing = (w, win) => {
    const o = w.outlook;
    if (!o || w.used >= 100) return null;
    const at = new Date(Date.now() + o.eta);
    const end = pctH(o.end, 0, win);
    return o.eta == null ? end : t("legend.end.full", { end, at: win === 7 ? CU.fmt.when(at) : at.toLocaleTimeString(CU.lang === "fr" ? "fr-FR" : "en-GB", { hour: "2-digit", minute: "2-digit" }) });
  };
  const endOf = w => w.outlook ? w.outlook.end : null;
  const landLi = (w, win, key) => { const v = landing(w, win); return v == null ? "" : li("ring", "var(--text)", t(key), v, w.outlook.eta == null ? "var(--text)" : "var(--bad-ink)"); };

  /* what the ring does not say, in a few figures; everything else is folded below them */
  const more = (key, html, label = "more.figures") => `<details class="more" data-more="${key}"><summary>${t(label)}</summary>${html}</details>`;
  const key = (val, lbl, cls = "") => `<div${cls ? ` class="${cls}"` : ""}><b>${val}</b><span>${lbl}</span></div>`;
  const endKey = (w, win) => {
    const o = w.outlook;
    if (!o || w.used >= 100) return "";
    if (o.eta == null) return key(pctH(o.end, 0, win), t("key.end"));
    const at = new Date(Date.now() + o.eta);
    return key(win === 7 ? CU.fmt.when(at) : at.toLocaleTimeString(CU.lang === "fr" ? "fr-FR" : "en-GB", { hour: "2-digit", minute: "2-digit" }), t("key.full"), "bad");
  };
  const keys5 = five => `<div class="stats keys">${endKey(five, 5)}${key(pctH(five.maxRate, 1, 5) + t("unit.perhour"), t("key.max"))}${key(pctH(five.paceRate, 1, 5) + t("unit.perhour"), t("key.advice"))}</div>`;
  /* the week in 5-hour windows: one box each, the ones left are filled */
  const pips = m => {
    const all = 100 / m.ratio, left = m.seven.sessionsLeft, n = Math.max(1, Math.ceil(all - 0.05));
    if (!(all > 0) || n > 40) return "";
    return `<div class="pips" role="img" aria-label="≈ ${num(left)} ${t("key.windows")}"><div>${Array.from({ length: n }, (_, i) => `<i style="--f:${(100 * Math.max(0, Math.min(1, left - i))).toFixed(0)}%"></i>`).join("")}</div>`
      + `<span><b>≈ ${num(left)}</b> ${t("key.windows")}</span></div>`;
  };
  const keys7 = m => `<div class="stats keys">${endKey(m.seven, 7)}${key(pctH(m.seven.ratePerDay, 1, 7) + " " + t("unit.perday"), t("key.day"))}</div>${m.five.has ? pips(m) : ""}`;

  /* ---------------- detailed view: two cards ---------------- */
  function detail(m) {
    const { five, seven } = m;
    const card5 = `
      <section class="card">
        <div class="card-head"><h2>${t("card.five")}</h2>${pill(CU.status(five.used, five.pace))}</div>
        ${CU.gauge({
          label: t("card.five"),
          rings: [{ r: 118, width: 20, used: five.used, color: ringColor(five.used, BLUE), end: endOf(five), limit: five.limit, time: CU.gaugeTime("five", five.reset && five.reset.getTime()),
                    markers: [{ v: five.pace, color: BLUE_INK }, { v: five.weekPace, color: CLAY_INK }] }],
          center: [{ dy: 10, text: big(five.used, 5), size: 56, serif: true },
                   { dy: 36, text: t("gauge.used"), size: 15, fill: "var(--muted)" }],
          footer: resetText(five),
        })}
        ${keys5(five)}
        ${more("five", `<ul class="legend">
          ${li("dot", ringColor(five.used, BLUE), t("legend.used"), pctH(five.used, 0, 5), BLUE_INK)}
          ${landLi(five, 5, "legend.end")}
          ${li("tri", BLUE_INK, t("legend.pace5"), pctH(five.pace, 0, 5))}
          ${li("tri", CLAY_INK, t("legend.limit5"), limit5(five.weekPace))}
          ${li("sp", "", t("legend.max5"), pctH(five.maxRate, 1, 5) + t("unit.perhour"))}
          ${li("sp", "", t("legend.advice5"), pctH(five.paceRate, 1, 5) + t("unit.perhour"))}
        </ul>`)}
      </section>`;

    const card7 = `
      <section class="card">
        <div class="card-head"><h2>${t("card.seven")}</h2><div class="pills">${promoPill(m)}${pill(CU.status(seven.used, seven.pace))}</div></div>
        ${CU.gauge({
          label: t("card.seven"),
          rings: [{ r: 118, width: 20, used: seven.used, color: ringColor(seven.used, CLAY), end: endOf(seven), limit: seven.limit, time: CU.gaugeTime("seven", seven.reset && seven.reset.getTime()), markers: [{ v: seven.pace, color: CLAY_INK }] }],
          center: [{ dy: 10, text: big(seven.used, 7), size: 56, serif: true },
                   { dy: 36, text: t("gauge.used"), size: 15, fill: "var(--muted)" }],
          footer: resetText(seven),
        })}
        ${keys7(m)}
        ${more("seven", `<ul class="legend">
          ${li("dot", ringColor(seven.used, CLAY), t("legend.used"), pctH(seven.used, 0, 7), CLAY_INK)}
          ${landLi(seven, 7, "legend.end")}
          ${li("tri", CLAY_INK, t(m.workHours ? "legend.pace7.work" : "legend.pace7"), pctH(seven.pace, 0, 7))}
          ${li("sp", "", t("legend.perday"), pctH(seven.ratePerDay, 1, 7) + " " + t("unit.perday"))}
          ${five.has ? li("sp", "", t("legend.sessions"), "≈ " + num(seven.sessionsLeft)) : ""}
          ${li("sp", "", t("legend.today"), pctH(seven.todayLeft, 1, 7))}
          ${li("sp", "", t("legend.remaining"), pctH(seven.remaining, 0, 7))}
        </ul>`)}
      </section>`;

    return `<div class="grid">${five.has ? card5 : ""}${card7}</div><p class="note gauges-note" data-note="gauges">${t("gauges.note")}${m.workHours ? " " + t("gauges.work") : ""}</p>`;
  }

  /* ---------------- compact view: one block, two concentric rings ---------------- */
  function compact(m) {
    const { five, seven } = m;
    const svg = CU.gauge({
      label: t(five.has ? "gauge.aria.compact" : "card.seven"),
      rings: [
        { r: 126, width: 16, used: seven.used, color: CLAY, end: endOf(seven), limit: seven.limit, time: CU.gaugeTime("seven", seven.reset && seven.reset.getTime()), markers: [{ v: seven.pace, color: CLAY_INK, side: "out" }] },
        five.has && { r: 92, width: 16, used: five.used, color: BLUE, end: endOf(five), limit: five.limit,
          time: Object.assign({ side: "in" }, CU.gaugeTime("five", five.reset && five.reset.getTime(), false)),
          markers: [{ v: five.pace, color: BLUE_INK, side: "in" }, { v: five.weekPace, color: CLAY_INK, side: "out" }] },
      ].filter(Boolean),
      center: !five.has ? [{ dy: 10, text: big(seven.used, 7), size: 48, fill: CLAY_INK, serif: true },
                           { dy: 36, text: t("compact.label.seven"), size: 10, fill: "var(--muted)", spacing: "1.2" }] : [
        { dy: -38, text: t("compact.label.five"), size: 10, fill: "var(--muted)", spacing: "1.2" },
        { dy: -6, text: big(five.used, 5), size: 34, fill: BLUE_INK, serif: true },
        { dy: 20, text: t("compact.label.seven"), size: 10, fill: "var(--muted)", spacing: "1.2" },
        { dy: 52, text: big(seven.used, 7), size: 34, fill: CLAY_INK, serif: true },
      ],
    });
    const st5 = CU.status(five.used, five.pace), st7 = CU.status(seven.used, seven.pace);
    return `
      <section class="card compact">
        <div class="card-head"><h2>${t("card.compact")}</h2>
          <div class="pills">${promoPill(m)}${five.has ? pill(st5, t("compact.five") + " · ") : ""}${pill(st7, t("compact.seven") + " · ")}</div></div>
        ${svg}
        <div class="resets">
          ${five.has ? `<div><span class="dot" style="color:${BLUE}"></span>${t("compact.five")}: ${resetText(five)}</div>` : ""}
          <div><span class="dot" style="color:${CLAY}"></span>${t("compact.seven")}: ${resetText(seven)}</div>
        </div>
        <ul class="legend">
          ${five.has ? li("tri", BLUE_INK, t("compact.legend.pace5"), pctH(five.pace, 0, 5)) + li("tri", CLAY_INK, t("compact.legend.limit5"), limit5(five.weekPace)) : ""}
          ${li("tri", CLAY_INK, t("compact.legend.pace7"), pctH(seven.pace, 0, 7))}
          ${five.has ? landLi(five, 5, "compact.legend.end5") : ""}${landLi(seven, 7, "compact.legend.end7")}
        </ul>
        <p class="note gauges-note" data-note="gauges">${t("gauges.note")}${m.workHours ? " " + t("gauges.work") : ""}</p>
        <div class="stats">
          ${five.has ? `<div><b>${pctH(five.paceRate, 1, 5)}</b><span>${t("stat.rate")}</span></div>` : ""}
          <div><b>${pctH(seven.ratePerDay, 1, 7)}</b><span>${t("stat.day")}</span></div>
          ${five.has ? `<div><b>≈ ${num(seven.sessionsLeft)}</b><span>${t("stat.windows")}</span></div>` : ""}
        </div>
      </section>`;
  }

  /* ---------------- strip (levels 1 to 3): two thin bars in the ring colours ----------------
     1: the bars only (filled to the % used); 2: + the % written and the pace marker; 3: + when each window resets. */
  CU.strip = function (m, lvl) {
    const { five, seven } = m;
    const row = (w, label, color, ink, win) => {
      const pace = lvl >= 2 && w.pace != null ? `<i class="pace" style="left:${Math.min(100, w.pace).toFixed(1)}%;color:${ink}"></i>` : "";
      const tip = `${label} · ${pct(w.used, 0, win)}${w.pace != null ? " · " + t("strip.pace", { n: pct(w.pace, 0, win) }) : ""}`;
      return `<div class="srow" title="${tip}">
          ${lvl >= 2 ? `<span class="slabel">${label}</span>` : ""}
          <span class="sbar"><span class="sfill" style="width:${Math.min(100, w.used).toFixed(1)}%;background:${ringColor(w.used, color)}"></span>${pace}</span>
          ${lvl >= 2 ? `<b style="color:${ink}">${pctH(w.used, 0, win)}</b>` : ""}
          ${lvl >= 3 ? `<span class="sreset">${resetText(w)}</span>` : ""}
        </div>`;
    };
    return `<section class="card strip lvl${lvl}" role="group" aria-label="${t(five.has ? "gauge.aria.compact" : "card.seven")}">
        ${five.has ? row(five, t("compact.five"), BLUE, BLUE_INK, 5) : ""}${row(seven, t("compact.seven"), CLAY, CLAY_INK, 7)}
      </section>`;
  };

  /* ---------------- per-product breakdown (collapsed by default) ---------------- */
  /* One segment per day inside each bar. data-labels = the day name from longest to shortest; CU.fitBars keeps
     the longest one that fits once the bar has its real width. */
  const esc = x => String(x).replace(/[&<>"|]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "|": "" }[c]));
  function daySegment(s) {
    if (s.day === undefined) return `<span class="day" style="flex-grow:1"></span>`;   // no per-day data yet
    const loc = CU.lang === "fr" ? "fr-FR" : "en-GB", cap = x => x.charAt(0).toUpperCase() + x.slice(1);
    let labels = [], when = t("breakdown.earlier.title");
    if (s.day) {
      const d = new Date(s.day + "T12:00:00");
      labels = ["long", "short", "narrow"].map(w => cap(d.toLocaleDateString(loc, { weekday: w })));
      when = cap(d.toLocaleDateString(loc, { weekday: "long", day: "numeric", month: "short" }));
    } else if (s.day === null) {
      labels = [t("breakdown.earlier"), t("breakdown.earlier.short"), "…"];
    }
    const title = when + " · " + t("breakdown.quota", { n: num(s.pts) });
    return `<span class="day" style="flex-grow:${s.pts}" data-labels="${labels.map(esc).join("|")}" title="${esc(title)}"></span>`;
  }

  CU.fitBars = function (root) {
    const ctx = (CU.fitBars.ctx = CU.fitBars.ctx || document.createElement("canvas").getContext("2d"));
    root.querySelectorAll(".bars .day").forEach(el => {
      const labels = (el.dataset.labels || "").split("|").filter(Boolean);
      if (!labels.length) return;
      ctx.font = getComputedStyle(el).font;
      const room = el.clientWidth - 6;
      el.textContent = labels.find(l => ctx.measureText(l).width <= room) || "";
    });
  };

  CU.breakdown = function (m, open) {
    const rows = m.breakdown.filter(r => r.share > 0).sort((a, b) => b.share - a.share);
    if (!rows.length) return "";
    const max = Math.max(...rows.map(r => r.share));
    // Folded: one bar for the whole week, three products then "Others" in grey (more colours could not be told apart).
    const rest = rows.slice(3), parts = rows.slice(0, 3).map((r, i) => ({ name: r.name, share: r.share, color: [CLAY, BLUE, "var(--sage)"][i] }));
    if (rest.length) parts.push({ name: t("breakdown.others"), share: rest.reduce((a, r) => a + r.share, 0), color: "var(--muted)" });
    const whole = `<div class="whole"><div class="share">${parts.map(p => `<span style="flex-grow:${p.share};background:${p.color}" title="${esc(p.name)} · ${pct(p.share)}"></span>`).join("")}</div>`
      + `<div class="chips">${parts.map(p => `<span><i class="dot" style="color:${p.color}"></i>${esc(p.name)} <b>${pct(p.share)}</b></span>`).join("")}</div></div>`;
    return `
      <details class="card breakdown"${open ? " open" : ""}>
        <summary><h2>${t("breakdown.title")}</h2><button type="button" class="qbtn" data-note-for="breakdown" aria-label="${t("notes.one")}" title="${t("notes.one")}">?</button>${whole}</summary>
        <ul class="bars">
          ${rows.map(r => `
            <li>
              <span class="name">${esc(r.name)}</span>
              <span class="bar"><span class="fill" style="width:${(r.share / max * 100).toFixed(1)}%">${(r.days.length ? r.days : [{ pts: 1 }]).map(daySegment).join("")}</span></span>
              <b>${pct(r.share)}</b>
              <span class="q">${t("breakdown.quota", { n: num(r.quota) })}</span>
            </li>`).join("")}
        </ul>
        <p class="note" data-note="breakdown">${t("breakdown.note", { pct: pct(m.seven.used, 0, 7) })} ${t("breakdown.days")}</p>
      </details>`;
  };

  /* ---------------- "how it is computed" panel: every equation, with your current numbers ---------------- */
  const hhmm = ms => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  CU.formulas = function (m) {
    const { five, seven } = m, H = 3600e3, dash = "—";
    const hl5 = five.left / H, dl7 = seven.left / (24 * H);
    const p1 = (v, w) => v == null ? dash : pctH(v, 1, w), n2 = v => v == null ? dash : num(v, 2);
    const w = m.workHours ? "slider" : "";             // rows that depend on the working-hours slider (only when it is on)
    const rows = [
      ["used", "", "", `${five.has ? p1(five.used, 5) + " / " : ""}${p1(seven.used, 7)}`],
      ["pace5", "", `(5 h − ${n2(hl5)} h) / 5 h`, p1(five.pace, 5)],
      w && ["start", "", "", seven.work && seven.work.startToday ? hhmm(seven.work.startToday.ms) + " " + (seven.work.startToday.auto ? t("f.start.auto") : t("f.start.def")) : dash],
      [w ? "pace7" : "pace7.cal", w, seven.work ? `${n2(seven.work.elapsedH)} h / ${n2(seven.work.totalH)} h` : "", p1(seven.pace, 7)],
      ["ratio", "", m.ratioEstimated ? t("f.ratio.est", { pts: num(m.ratioPoints, 0) }) : t("f.ratio.def"), p1(m.ratio, 7)],
      ["u0", "", "", p1(seven.startUsed, 7)],
      ["days", "", "", n2(seven.daysLeft) + " d"],
      ["budget", "", `(100 − ${p1(seven.startUsed, 7)}) / ${n2(seven.daysLeft)}`, p1(seven.dailyBudget, 7)],
      ["l7", "", `${p1(seven.startUsed, 7)} + ${p1(seven.dailyBudget, 7)}`, p1(seven.limit, 7)],
      ["left", "", `max(0, ${p1(seven.limit, 7)} − ${p1(seven.used, 7)})`, p1(seven.todayLeft, 7)],
      ["l5", "", `${p1(five.used, 5)} + ${p1(seven.todayLeft, 7)} × 100 / ${p1(m.ratio, 7)}`, p1(five.limit, 5)],
      ["rate", w, `${p1(seven.dailyBudget, 7)} / ${m.hours} h × 100 / ${p1(m.ratio, 7)}`, p1(five.paceRate, 5) + t("unit.perhour")],
      ["max", "", `(100 − ${p1(five.used, 5)}) / ${n2(hl5)} h`, p1(five.maxRate, 5) + t("unit.perhour")],
      ["win", "", `(100 − ${p1(seven.used, 7)}) / ${p1(m.ratio, 7)}`, "≈ " + num(seven.sessionsLeft)],
      ["share", "", "", ""],
    ].filter(r => r && (five.has || !["pace5", "ratio", "l5", "rate", "max", "win"].includes(r[0])));
    return `
        <p class="lead">${t(w ? "formulas.slider" : "formulas.slider.off")}</p>
        <p class="lead">${t("formulas.win")}</p>
        <table class="eqs">
          ${rows.map(([id, flag, calc, val]) => `
            <tr${flag ? ' class="flag"' : ""}>
              <th>${t("f." + id + ".name")}${flag ? ` <span class="badge">${t("formulas.badge")}</span>` : ""}</th>
              <td><code>${t("f." + id + ".eq")}</code>${calc || val ? `<br><span class="calc">${calc}${val ? (calc ? " = " : "") + "<b>" + val + "</b>" : ""}</span>` : ""}</td>
            </tr>`).join("")}
        </table>`;
  };

  CU.views = { detail, compact };

  /* ---------------- the whole page for a compactness level; also used by the VS Code view ----------------
     Six levels, and every panel is always there (unless hidden in the settings: opts.panels):
       1  the two thin bars only                       2  + % and pace marker, and each panel as one line
       3  + reset times, a second figure per line      4  the two rings in one gauge, a small drawing per line
       5  full gauges, small charts and tokens cards   6  everything (range controls, tables, per-day tokens)
       7 (= 6 + Explanations) the short note under each panel.
     Three columns on a wide screen (style.css). */
  CU.compose = function (m, L, opts = {}) {
    const chartsOpen = opts.chartsOpen || {}, panels = opts.panels || {}, on = k => panels[k] !== false;
    const open = html => html.replace(/<details class="card chart" data-key="(\w+)"[^>]*/g, (a, k) => a + (chartsOpen[k] === false ? "" : " open"));
    const lv = Math.min(L, 6), hasCharts = !!CU.charts;
    const gauges = !on("gauges") ? "" : lv <= 3 ? CU.strip(m, lv) : lv === 4 ? compact(m) : detail(m);
    if (lv <= 4)                                                           // one line per panel
      return `<div class="dash"><div class="col col-gauges">${gauges}${hasCharts && CU.minis ? CU.minis(m, lv, panels) : ""}</div></div>`;
    // Columns, so that they end at about the same height (opts.cols = how many the window has, see style.css):
    //   3 columns: gauges + breakdown | usage per hour + ratio chart | tokens
    //   2 columns, full charts (level 6): gauges + usage per hour + breakdown | ratio chart + tokens
    const hourly = hasCharts && on("hourly") ? open(CU.charts(m, ["hourly"], lv)) : "";
    const ratio = hasCharts && on("ratio") ? open(CU.charts(m, ["ratio"], lv)) : "";
    const breakdown = on("breakdown") ? CU.breakdown(m, opts.breakdownOpen) : "", two = opts.cols === 2 && lv >= 6;
    const tokens = hasCharts && on("tokens") ? open(CU.charts(m, ["tokens"], lv)) : "", api = hasCharts && on("api") ? open(CU.charts(m, ["api"], lv)) : "";
    const none = hasCharts && ["hourly", "ratio", "tokens", "api"].some(on) && !(hourly || ratio || tokens || api)
      ? `<div class="card empty">${t("empty.charts")}</div>` : "";
    return `<div class="dash"><div class="col col-gauges">${gauges}${two ? hourly : ""}${breakdown}</div>`
      + `<div class="col col-charts">${two ? "" : hourly}${ratio}${none}</div>`
      + `<div class="col col-tokens">${tokens}${api}</div></div>`;
  };
  /* automatic level: the widest one whose minimum width (px of content) is reached */
  CU.LEVEL_WIDTHS = [[0, 1], [200, 2], [280, 3], [360, 4], [480, 5], [760, 6]];
  CU.levelFor = w => CU.LEVEL_WIDTHS.reduce((lv, [min, l]) => (w >= min ? l : lv), 1);
})(window.CU);
