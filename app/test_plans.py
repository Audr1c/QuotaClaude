# -*- coding: utf-8 -*-
"""Promotions and plans (plans.py), a plan without a 5-hour limit, and the "new version" check (launcher/update.py)."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import claude_usage as cu
import model
import plans
import transcripts
from launcher import update as upd

ROOT = Path(__file__).resolve().parent
UTC = timezone.utc
START = datetime(2026, 12, 21, 19, tzinfo=UTC)


def row(ts, d7, h5="10"):
    return {"timestamp": cu.iso(ts), "five_hour_pct": h5, "five_hour_resets_at": "2026-12-22T00:00:00+00:00" if h5 else "",
            "seven_day_pct": str(d7), "seven_day_resets_at": "2026-12-26T18:00:00+00:00",
            "seven_day_opus_pct": "", "seven_day_sonnet_pct": ""}


class PromoTests(unittest.TestCase):
    def test_bounds_and_plans(self):
        end = datetime(2027, 1, 4, tzinfo=UTC)
        self.assertIsNone(plans.promo_at(START - timedelta(seconds=1)))
        self.assertEqual(plans.promo_at(START, "pro")["mult"], 2)
        self.assertEqual(plans.promo_at(end - timedelta(seconds=1), "ultra")["mult"], 2)
        self.assertIsNone(plans.promo_at(end))
        self.assertIsNone(plans.promo_at(START, "free"))

    def test_a_day_with_both_rates_is_split_at_the_right_time(self):
        rows = [row(START - timedelta(hours=2), 10), row(START - timedelta(hours=1), 16), row(START + timedelta(hours=1), 20)]

        def mult(ts):
            p = plans.promo_at(cu.parse_dt(ts))
            return p["mult"] if p else 1
        self.assertEqual(cu.weekly_by_day(rows), {"2026-12-21": 10})
        self.assertEqual(cu.weekly_by_day(rows, mult), {"2026-12-21": 6 + 4 * 2})
        snaps = [{"t": cu.parse_dt(r["timestamp"]), "d7": float(r["seven_day_pct"]), "shares": {"claude_code": 50.0},
                  "reset": cu.parse_dt(r["seven_day_resets_at"])} for r in rows]
        self.assertEqual(cu.product_by_day(rows, snaps), {"2026-12-21": 5})
        self.assertEqual(cu.product_by_day(rows, snaps, weight=mult), {"2026-12-21": 7})

    def test_state_says_which_promotion_runs(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            st = cu.write_outputs(d, [row(START, 20)], START + timedelta(hours=1), None)
            self.assertEqual((st["promo"]["mult"], st["plan"]), (2, None))
            self.assertIsNotNone(model.compute(st, (START + timedelta(hours=1)).timestamp() * 1000)["promo"])
            self.assertIsNone(model.compute(st, datetime(2027, 1, 5, tzinfo=UTC).timestamp() * 1000)["promo"])   # old reading
            (d / "config.json").write_text('{"promos": false}', encoding="utf-8")
            self.assertIsNone(cu.write_outputs(d, [row(START, 20)], START + timedelta(hours=1), None)["promo"])


class PlanTests(unittest.TestCase):
    def test_names(self):
        for args, want in ((("pro", "default_claude_ai"), "pro"), (("max", "default_claude_max_5x"), "max"),
                           (("max", "default_claude_max_20x"), "ultra"), (("ultra", None), "ultra"), (("team", "x_5x"), "team"),
                           ((None, None), None), (("something", "new"), None)):
            self.assertEqual(plans.plan_name(*args), want, args)

    def test_changes_are_recorded_once_and_unknown_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertEqual(plans.current(d), (None, None))
            for i, p in enumerate(("pro", "pro", None, "pro")):
                plans.record(d, p, START + timedelta(days=i))
            self.assertEqual(plans.current(d), ("pro", None))          # one plan only: the whole history counts
            plans.record(d, "max", START + timedelta(days=9))
            self.assertEqual(plans.current(d), ("max", "2026-12-30T19:00:00+00:00"))
            (d / "plan.json").write_text("[{]", encoding="utf-8")
            self.assertEqual(plans.current(d), (None, None))

    def test_days_up_to_the_change_are_marked_and_the_ratio_starts_again(self):
        st = {"buckets": {}}
        s = transcripts.summary(st, START, {"2026-12-01": 5, "2026-12-02": 5, "2026-12-03": 5}, plan_since="2026-12-02T10:00:00+00:00")
        self.assertEqual([x["old_plan"] for x in s["days"]], [True, True, False])
        rows, t = [], datetime(2026, 12, 21, 1, tzinfo=UTC)
        for day in range(3):                                            # ratio 10 on the first two days, 20 on the last
            for i in range(4):
                h5 = 10 + 20 * i
                rows.append(dict(row(t + timedelta(days=day, minutes=i), 10 * day + i * (4 if day == 2 else 2), str(h5)),
                                 five_hour_resets_at=cu.iso(t + timedelta(days=day, hours=4))))
        out = cu.ratio_daily(rows, "2026-12-22T12:00:00+00:00")
        self.assertEqual(out[-1]["cum"], out[-1]["ratio"])
        self.assertNotEqual(cu.ratio_daily(rows)[-1]["cum"], out[-1]["cum"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WidgetTests(unittest.TestCase):
    SCRIPT = r"""
      global.window = global; global.localStorage = { getItem() { return null; }, setItem() {} };
      global.document = { documentElement: {}, querySelectorAll() { return []; }, addEventListener() {} };
      global.navigator = { language: "en" };
      const root = process.argv[2], now = Date.parse("2026-12-23T12:00:00Z");
      for (const f of ["i18n", "model", "gauge", "views", "apicost", "charts"]) require(root + "/web/js/" + f + ".js");
      Date.now = () => now;
      // 2 M output tokens of Opus = $40 per day: 10 points normally, 5 during the offer (10 base points)
      const day = (d, x, old) => ({ day: d, input: 0, output: 2e6, cache_read: 0, cache_write: 0, cache_write_1h: 0, d7: 10 / x, d7_code: 10 / x,
        d7_base: 10, d7_code_base: 10, old_plan: !!old, models: { "claude-opus-5-6": [0, 2e6, 0, 0, 1, 0, 0] } });
      const days = ["2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20"].map(d => day(d, 1)).concat([day("2026-12-22", 2), day("2026-12-23", 2)]);
      const former = Object.assign(day("2026-12-10", 1, true), { d7: 80, d7_code: 80, d7_base: 80, d7_code_base: 80 });
      const D = five => ({ seven_day: { pct: 60, resets_at: "2026-12-26T18:00:00Z" }, five_hour: five, ratio_estimate: 12, history: [], hourly_5h: [["2026-12-23T10:00:00Z", 5]],
        ratio_daily: [{ day: "2026-12-22", d5: 9, d7: 1, ratio: 11, cum: 12 }, { day: "2026-12-23", d5: 9, d7: 1, ratio: 11, cum: 12 }],
        tokens: { days: [former, ...days], week: { input: 0, output: 1e6, cache_read: 0, cache_write: 0, cache_write_1h: 0 } }, breakdown: null,
        promo: { id: "x", mult: 2, start: "2026-12-21T19:00:00Z", end: "2027-01-04T00:00:00Z" } });
      const out = { rate: CU.api.rates({ days: [former, ...days] }, []) }, page = {};
      const m = CU.compute(D({ pct: 0, resets_at: null }), now, {}), none = CU.compute(D(null), now, {});
      out.api = CU.charts(m, ["api"], 6);
      out.scores = [...CU.charts(m, ["tokens"], 6).matchAll(/class="score"[^>]*>([^<]+)</g)].map(x => x[1]);
      for (const L of [1, 2, 3, 4, 5, 6]) page[L] = [CU.compose(m, L), CU.compose(none, L)];
      out.page = page; out.formulas = [CU.formulas(m), CU.formulas(none)];
      const st = require(root + "/vscode/lib/status.js"), s = st.summary(Object.assign(D(null), { fetched_at: "2026-12-23T11:59:00Z" }), now);
      out.bar = st.text(s, CU); out.tip = st.tooltip(s, CU, now);
      console.log(JSON.stringify(out));
    """

    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "-", str(ROOT)], input=cls.SCRIPT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_rates_do_not_mix_the_offer_with_the_other_days(self):
        self.assertAlmostEqual(self.out["rate"]["opus"]["usd"], 4.0)          # $40 for 10 base points; the former plan is ignored
        self.assertEqual(self.out["rate"]["days"], 6)
        self.assertIn("$8.00", self.out["api"])                               # what a point is worth right now
        self.assertIn("$320", self.out["api"])                                # 40 points left x $8
        self.assertIn("promo-line", self.out["api"])

    def test_scores_compare_base_points(self):
        self.assertEqual(len(set(self.out["scores"])), 1, self.out["scores"])

    def test_without_a_5_hour_limit_nothing_about_it_is_shown(self):
        for lv, (idle, none) in self.out["page"].items():
            if int(lv) >= 2:
                self.assertRegex(idle, "5-hour|5 h")
            none = re.sub(r'<p class="note.*?</p>|title="Promotion[^"]*"', "", none, flags=re.S)       # general explanations
            self.assertNotRegex(none, r'5-hour window|class="win">5|data-key="(ratio|hourly)"|data-mini="(ratio|hourly)"', lv)
        self.assertNotRegex(self.out["formulas"][1], r'class="win">5<')
        self.assertNotIn("▱▱▱", self.out["bar"])
        self.assertTrue(self.out["bar"].startswith("▰▰▱ 60"), self.out["bar"])
        self.assertNotIn("5-hour", self.out["tip"])


class NewVersionTests(unittest.TestCase):
    def check(self, d, answer, now, **kw):
        def fetch():
            self.calls += 1
            if isinstance(answer, Exception):
                raise answer
            return answer
        return upd.check(Path(d), fetch=fetch, now=now, **kw)

    def setUp(self):
        self.calls = 0

    def test_once_a_day_and_compared_as_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(self.check(d, "1.10.0", 1e9)["available"])        # 1.10 is newer than 1.2
            self.assertTrue(self.check(d, "0.0.1", 1e9 + 3600)["available"])  # kept answer
            self.assertEqual(self.calls, 1)
            self.assertFalse(self.check(d, upd.current_version(), 1e9 + 90000)["available"])
            self.assertEqual(self.calls, 2)

    def test_offline_or_odd_answers_are_silent(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(self.check(d, OSError("offline"), 1e9)["available"])
            self.check(d, "9.9.9", 1e9 + 60)
            self.assertEqual(self.calls, 1)                                   # no retry at every page load
            self.assertIsNone(self.check(d, "<html>404", 1e9 + 90000)["latest"])

    def test_disabled_never_calls(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(self.check(d, "9.9.9", 1e9, enabled=False)["available"])
            self.assertEqual((self.calls, list(Path(d).iterdir())), (0, []))

    def test_version_file(self):
        self.assertIsNotNone(upd._parse(upd.current_version()))


if __name__ == "__main__":
    unittest.main()
