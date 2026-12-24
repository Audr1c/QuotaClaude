/* model.js: all the pace calculations, no display code.
   Input: the state written by claude_usage.py (data/latest.json). */
window.CU = window.CU || {};

(function (CU) {
  const H = 3600e3, FIVE_H = 5 * H, SEVEN_D = 7 * 24 * H;
  const clamp = (v, a = 0, b = 100) => Math.min(b, Math.max(a, v));

  function win(w, length, now) {
    const reset = w && w.resets_at ? Date.parse(w.resets_at) : null;
    const active = !!reset && reset > now;
    return {
      active,
      reset: active ? new Date(reset) : null,
      used: active ? (w.pct || 0) : 0,               // a window that expired since the reading counts as 0
      left: active ? reset - now : length,            // ms remaining
      pace: active ? clamp((now - (reset - length)) / length * 100) : null, // where usage "should" be
    };
  }

  /* weekly % used at a given moment (last reading before it; the oldest reading when the history starts later) */
  function usedAt(history, ts, current) {
    const pts = (history || []).map(r => ({ t: Date.parse(r.t), v: r.d7 })).filter(p => p.v != null && !isNaN(p.t));
    if (!pts.length) return current;
    let p = pts[0];
    for (const q of pts) if (q.t <= ts) p = q;
    return p.v > current ? 0 : p.v;                // a higher value means the week reset since: start from 0
  }

  /* ---- working-time pace -------------------------------------------------------------------------------
     A working day is the window [start, start + hours]. `start` is the first moment of that day when usage rose
     (first reading showing consumption), or 08:00 when there is none. The weekly pace is the share of the week's
     working hours that has already elapsed, instead of plain calendar time. */
  const DEFAULT_START_H = 8;
  function dayStarts(history) {
    const out = {}, prev = {};
    let last = null;
    for (const r of history || []) {
      const t = Date.parse(r.t);
      if (isNaN(t)) continue;
      const d = new Date(t), key = d.getFullYear() * 400 + d.getMonth() * 32 + d.getDate();
      const rose = last && ((r.h5 != null && last.h5 != null && r.h5 > last.h5) || (r.d7 != null && last.d7 != null && r.d7 > last.d7));
      if (rose && out[key] == null) { const m0 = new Date(t); m0.setHours(0, 0, 0, 0); out[key] = t - m0.getTime(); }
      last = r;
    }
    return out;
  }
  function workPace(history, hours, weekStart, weekEnd, now) {
    const starts = dayStarts(history);
    const day = new Date(weekStart); day.setHours(0, 0, 0, 0);
    let total = 0, elapsed = 0, startToday = null;
    for (; day.getTime() < weekEnd; day.setDate(day.getDate() + 1)) {
      const key = day.getFullYear() * 400 + day.getMonth() * 32 + day.getDate();
      const auto = starts[key] != null, off = hours >= 24 ? 0 : (auto ? starts[key] : DEFAULT_START_H * H);
      const a = day.getTime() + off, b = a + hours * H;
      const lo = Math.max(a, weekStart), hi = Math.min(b, weekEnd);
      if (hi > lo) { total += hi - lo; elapsed += Math.max(0, Math.min(hi, now) - lo); }
      const today = new Date(now); today.setHours(0, 0, 0, 0);
      if (day.getTime() === today.getTime()) startToday = { ms: a, auto: auto && hours < 24 };
    }
    return { pace: total > 0 ? clamp(elapsed / total * 100) : null, elapsedH: elapsed / H, totalH: total / H, startToday };
  }

  CU.compute = function (D, now = Date.now(), opts = {}) {
    if (!D || !D.seven_day) return null;
    const ratio = D.ratio_estimate || D.ratio_default;   // % of the week one full 5-hour window costs

    const seven = win(D.seven_day, SEVEN_D, now);
    seven.remaining = 100 - seven.used;
    // Hours of Claude per day (slider): the rest of the week is spread over the hours you actually work,
    // not over every hour of the week. 24 = no assumption (the old behaviour).
    const hours = clamp(opts.hoursPerDay || 24, 1, 24);
    seven.sessionsLeft = seven.remaining / ratio;
    const wp = seven.active ? workPace(D.history, hours, seven.reset.getTime() - SEVEN_D, seven.reset.getTime(), now) : null;
    if (wp) seven.pace = wp.pace;                     // working-time pace replaces the calendar-time one
    seven.work = wp;

    // Daily budget (like a data-plan app): what was left of the week when today began, split over the days
    // until the reset. Staying below `limit` = still inside today's budget.
    const dayStart = new Date(now); dayStart.setHours(0, 0, 0, 0);
    const startUsed = usedAt(D.history, dayStart.getTime(), seven.used);
    const daysLeft = seven.active ? Math.max((seven.reset.getTime() - dayStart.getTime()) / (24 * H), 0.25) : 1;
    seven.startUsed = startUsed; seven.daysLeft = daysLeft;
    seven.dailyBudget = (100 - startUsed) / daysLeft;                 // weekly % per day
    seven.limit = seven.active ? clamp(startUsed + seven.dailyBudget) : null;   // cumulative weekly % allowed by now
    seven.todayUsed = Math.max(0, seven.used - startUsed);
    seven.todayLeft = seven.limit == null ? 0 : Math.max(0, seven.limit - seven.used);
    seven.ratePerDay = seven.dailyBudget;
    seven.ratePerHour = seven.dailyBudget / hours;                    // spread over the hours you work (slider)

    const five = win(D.five_hour, FIVE_H, now);
    // today's remaining budget expressed in % of a 5-hour window: the 5-hour usage you can reach and still be on budget
    // (not capped: exceeds 100 when today's budget is worth more than one window)
    five.limit = five.active && seven.limit != null ? five.used + seven.todayLeft * 100 / ratio : null;
    // the 5-hour usage at which the week would be exactly on its (working-time) pace: same quantity as the weekly tick
    five.weekPace = five.active && seven.pace != null ? five.used + (seven.pace - seven.used) * 100 / ratio : null;
    five.maxRate = (100 - five.used) / (five.left / H);      // 5h-% per hour to end exactly at the reset
    five.paceRate = seven.ratePerHour * 100 / ratio;          // 5h-% per hour at the weekly pace


    five.has = !!D.five_hour && D.five_hour.pct != null;      // some plans have no 5-hour limit: nothing about it is shown

    five.outlook = CU.outlook(five, FIVE_H);
    seven.outlook = CU.outlook(seven, SEVEN_D);

    const promo = D.promo && Date.parse(D.promo.start) <= now && now < Date.parse(D.promo.end) ? D.promo : null;
    const fetched = D.fetched_at ? Date.parse(D.fetched_at) : null;
    return {
      five, seven, ratio, hours,
      workHours: !!opts.workHours && hours < 24,       // pace by working hours (switch on, fewer than 24 h a day)
      ratioEstimated: !!D.ratio_estimate,
      ratioPoints: D.ratio_points,
      samples: D.samples,
      fetched: fetched ? new Date(fetched) : null,
      age: fetched ? now - fetched : Infinity,
      plan: D.plan || null,
      promo,                               // the offer that runs now (plans.py): { id, mult, start, end }
      mult: promo ? promo.mult : 1,        // base points per displayed point
      error: D.error,
      errorCode: D.error_code,
      diagnostics: D.diagnostics || null,
      history: D.history || [],
      ratioDaily: D.ratio_daily || [],
      tokens: D.tokens || null,
      hourly5: D.hourly_5h || [],          // [[hour_iso, 5h-%]] over the whole history
      firstAt: D.first_at || null,
      // per-product breakdown: share of what was used, and the equivalent in points of the weekly quota
      breakdown: D.breakdown && D.breakdown.rows
        ? D.breakdown.rows.map(r => ({ key: r.key, name: r.name, share: r.pct || 0, quota: (r.pct || 0) * seven.used / 100, days: r.days || [] }))
        : [],
    };
  };

  /* Where a window ends up if usage goes on at the same pace: { end: % used at the reset, eta: ms before it is full, or
     null when the reset comes first }. null in the first tenth of the window (too little to go on), or with no use.
     Same rule as fullIn() in the tracker-bars mod. */
  CU.outlook = function (w, length) {
    if (!w.active) return null;
    if (w.used >= 100) return { end: 100, eta: 0 };
    const elapsed = length - w.left;
    if (elapsed < length / 10 || w.used <= 0) return null;
    const eta = elapsed * (100 - w.used) / w.used;
    return { end: w.used * length / elapsed, eta: eta < w.left ? eta : null };
  };

  /* ahead of / behind the pace -> {kind, n}; the views turn it into text */
  CU.status = function (used, pace) {
    if (pace == null) return null;
    const d = used - pace;
    if (d > 5) return { kind: "ahead", n: Math.round(d) };
    if (d < -5) return { kind: "margin", n: Math.round(-d) };
    return { kind: "even", n: 0 };
  };
})(window.CU);
