# -*- coding: utf-8 -*-
"""Usage promotions and subscription plans: what one point of quota was worth at a given moment.

- PROMOS: the dated offers during which usage counts less ("2x": half as much). The points read from the API during one
  are multiplied by `mult` to get BASE points (what the same work costs without an offer), so that days with and without
  an offer can be compared. The gauges, paces and the 5h -> week ratio need no correction.
- data/plan.json: the plan seen at each change [{since, plan}]. A point is worth more on a bigger plan, so what is
  learnt from past days ($ per point, score, ratio) only uses the days on the current plan. Only the plan's name is kept.
Standard library only.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

PLAN_NAME = "plan.json"

# Times in UTC, end excluded. `plans`: those the offer covers (an unknown plan is assumed to be covered).
PROMOS = (
    # https://support.claude.com/en/articles/19096155-holiday-2026-usage-promotion
    # December 21, 2026 11am PT -> January 3, 2027 4pm PT; 5-hour and weekly limits
    {"id": "holiday-2026", "mult": 2, "start": "2026-12-21T19:00:00+00:00", "end": "2027-01-04T00:00:00+00:00",
     "plans": ("pro", "max", "ultra", "team", "enterprise")},
)


def _dt(text) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def promo_at(when: datetime, plan: str | None = None, promos=PROMOS) -> dict | None:
    """The offer that applies at `when` on `plan`, or None."""
    for p in promos:
        if _dt(p["start"]) <= when < _dt(p["end"]) and (plan is None or plan in p["plans"]):
            return p
    return None


def enabled(data_dir: Path) -> bool:
    """False with "promos": false in config.json (an account the offers do not cover)."""
    try:
        return json.loads((data_dir / "config.json").read_text(encoding="utf-8")).get("promos") is not False
    except (OSError, ValueError, AttributeError):
        return True


def plan_name(subscription, tier) -> str | None:
    """"free", "pro", "max", "ultra", "team", "enterprise", or None when unknown, from Claude Code's sign-in.
    Ultra: its upgrade link on claude.com/pricing says "max_20x", so that tier is read as Ultra (not documented)."""
    sub, tier = str(subscription or "").lower(), str(tier or "").lower()
    if sub in ("team", "enterprise"):
        return sub
    if "ultra" in sub or "ultra" in tier or "20x" in tier:
        return "ultra"
    return next((p for p in ("max", "pro", "free") if p in sub), None)


def load(data_dir: Path) -> list[dict]:
    """[{since, plan}], oldest first; [] when nothing (valid) was recorded."""
    try:
        raw = json.loads((data_dir / PLAN_NAME).read_text(encoding="utf-8"))
        return [{"since": x["since"], "plan": x["plan"]} for x in raw if _dt(x["since"]) and isinstance(x["plan"], str)]
    except (OSError, ValueError, TypeError, KeyError):
        return []


def record(data_dir: Path, plan: str | None, now: datetime) -> None:
    """Remember `plan` if it is not the last one seen. An unknown plan changes nothing."""
    seen = load(data_dir)
    if not plan or (seen and seen[-1]["plan"] == plan):
        return
    seen.append({"since": now.astimezone(timezone.utc).isoformat(timespec="seconds"), "plan": plan})
    tmp = data_dir / f"{PLAN_NAME}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(seen, indent=1), encoding="utf-8")
    os.replace(tmp, data_dir / PLAN_NAME)


def current(data_dir: Path) -> tuple[str | None, str | None]:
    """(plan, since). `since` is None while only one plan was ever seen: the whole history is taken as that plan's."""
    seen = load(data_dir)
    if not seen:
        return None, None
    return seen[-1]["plan"], seen[-1]["since"] if len(seen) > 1 else None
