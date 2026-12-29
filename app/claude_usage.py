#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Claude Usage Tracker: takes one reading of your Claude quota (5-hour and 7-day windows).

    python claude_usage.py        -> one reading (this is what the scheduled task runs)

Each reading writes, inside data/:
  - usage.csv           one line appended (full history)
  - breakdown.csv       per-product weekly shares, one line per product, when they change
  - latest.json         latest state + recent history + estimated 5h->week ratio
  - latest.js           same content, loadable by web/index.html even when opened as a file
  - last_response.json  raw API response (for debugging)
  - plan.json           the subscription plan at each change (its name only, see plans.py)
  - tracker.log         log (useful because the scheduled task has no console)

Source: the endpoint Claude Code itself uses for /status (not officially documented,
it may change). The OAuth token is read from ~/.claude/.credentials.json
(%USERPROFILE%\\.claude\\.credentials.json on Windows). Standard library only.
"""
from __future__ import annotations

import contextlib
import csv
import json
import os
import re
import sys
import time
from functools import lru_cache
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
import importlib

import plans

plans = importlib.reload(plans)         # the poller reloads this file at every reading: same for the list of promotions

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
API_URL = "https://api.anthropic.com/api/oauth/usage"

CSV_FIELDS = [
    "timestamp",
    "five_hour_pct",
    "five_hour_resets_at",
    "seven_day_pct",
    "seven_day_resets_at",
    "seven_day_opus_pct",
    "seven_day_sonnet_pct",
]

# Starting assumption: one full 5-hour window ~ 10 % of the weekly quota.
# Replaced automatically by an estimate once the history allows it.
DEFAULT_RATIO = 10.0
MIN_5H_POINTS_FOR_RATIO = 20.0   # cumulated 5h % observed before trusting the estimate
SCHEMA = 1                       # version of latest.json / the /api/v1 answers: changes on any incompatible change
HISTORY_DAYS = 8                 # history embedded in latest.js for charts
SAME_WINDOW_TOLERANCE_S = 300    # two resets_at less than 5 minutes apart = same window
MAX_LOG_BYTES = 200_000


class TrackerError(Exception):
    """Expected failure (missing token, network, bad format): logged, no traceback.

    `code` is a stable identifier the UIs translate (the message itself is English).
    """

    def __init__(self, code: str, message: str, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.detail = detail or {}      # raw facts for the diagnostic panel (status, headers, body...)


# --------------------------------------------------------------------------- dates

def now_utc() -> datetime:
    return datetime.now(timezone.utc)


@lru_cache(maxsize=262144)
def _parse_str(value: str) -> datetime | None:
    """Parse one timestamp string. Cached: datetimes are immutable and the history repeats the same strings."""
    s = value.strip().replace("Z", "+00:00")
    s = re.sub(r"(\.\d+)(?=[+-]\d\d:\d\d$|$)", "", s)  # Python < 3.11 rejects some fractions
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def parse_dt(value) -> datetime | None:
    """ISO 8601 (with or without fraction / Z) or epoch seconds -> UTC datetime."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    return _parse_str(str(value))


def iso(d: datetime | None) -> str:
    return d.astimezone(timezone.utc).isoformat(timespec="seconds") if d else ""


def num(v) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- API

RENEW_HINT = ("Run `claude` once in a terminal: it renews the token (the Claude desktop app does not seem "
              "to update this file). The next reading then starts by itself.")


def display_path(p) -> str:
    """A path for messages and for latest.json (which the widget serves): the home folder is shown as ~,
    so the account name does not travel with the diagnostics."""
    s, home = str(p), str(Path.home())
    return "~" + s[len(home):] if s.lower().startswith(home.lower()) else s


def credentials_path() -> Path:
    base = Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else Path.home() / ".claude"
    return base / ".credentials.json"


def token_expiry() -> datetime | None:
    """When the access token in .credentials.json expires (expiresAt, ms since epoch), or None if unknown."""
    if os.environ.get("CLAUDE_USAGE_TOKEN"):
        return None
    try:
        ms = (json.loads(credentials_path().read_text(encoding="utf-8")).get("claudeAiOauth") or {}).get("expiresAt")
        return datetime.fromtimestamp(float(ms) / 1000, tz=timezone.utc) if ms else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def read_plan() -> str | None:
    """The subscription plan Claude Code is signed in with (see plans.plan_name), or None when unknown."""
    if os.environ.get("CLAUDE_USAGE_TOKEN"):
        return None
    try:
        oauth = json.loads(credentials_path().read_text(encoding="utf-8")).get("claudeAiOauth") or {}
        return plans.plan_name(oauth.get("subscriptionType"), oauth.get("rateLimitTier"))
    except (OSError, ValueError, AttributeError):
        return None


def read_token(now: datetime | None = None) -> str:
    """The OAuth access token. Refuses an expired one without calling the API (it would only answer 401)."""
    env = os.environ.get("CLAUDE_USAGE_TOKEN")
    if env:
        return env.strip()
    path = credentials_path()
    if not path.exists():
        raise TrackerError(
            "no_credentials",
            f"Claude Code credentials not found ({display_path(path)}). "
            "Open Claude Code and sign in (/login) with your Claude subscription.",
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TrackerError("bad_credentials", f"Cannot read {display_path(path)}: {type(e).__name__}")
    token = (data.get("claudeAiOauth") or {}).get("accessToken")
    if not token:
        raise TrackerError(
            "bad_credentials",
            "No accessToken in .credentials.json: a subscription login is required, not an API key.",
        )
    expires = token_expiry()
    if expires and expires <= (now or now_utc()):
        raise TrackerError("token_expired", f"The Claude Code token expired at {iso(expires)}. " + RENEW_HINT,
                           {"expires_at": iso(expires), "path": display_path(path)})
    return token


def fresh_token(data_dir: Path, now: datetime) -> str:
    """read_token, but an expired token is first renewed by Claude Code itself (renew.py), unless the user turned that off."""
    try:
        return read_token(now)
    except TrackerError as e:
        if e.code != "token_expired":
            raise
        import renew                                          # here: settings imports this module
        import settings
        if not settings.load(data_dir)["renew_token"]:
            raise
        said = renew.attempt(data_dir, lambda: (token_expiry() or now) > now_utc())
        if said:
            log(data_dir, said)
        return read_token()


def fetch_usage(token: str) -> dict:
    req = urllib.request.Request(
        API_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "Accept": "application/json",
            "User-Agent": "claude-usage-tracker/0.2",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:600]
        detail = {"url": API_URL, "status": e.code, "reason": str(e.reason or ""),
                  "retry_after": e.headers.get("Retry-After") if e.headers else None,
                  "request_id": (e.headers.get("request-id") or e.headers.get("x-request-id")) if e.headers else None,
                  "body": body}
        try:
            err = json.loads(body).get("error") or {}
            detail["api_type"], detail["api_message"] = err.get("type"), err.get("message")
        except (ValueError, AttributeError):
            pass
        if e.code in (401, 403):
            raise TrackerError(
                "auth",
                f"Access refused ({e.code}): the token has probably expired. {RENEW_HINT} Detail: {body[:300]}", detail,
            )
        if e.code == 429:
            raise TrackerError("rate_limited", f"HTTP 429 - rate limited: {detail.get('api_message') or body[:200]}", detail)
        raise TrackerError("http", f"HTTP error {e.code}: {body[:300]}", detail)
    except urllib.error.URLError as e:
        raise TrackerError("network", f"Network unavailable: {e.reason}", {"url": API_URL, "reason": str(e.reason)})
    except TimeoutError as e:
        raise TrackerError("network", f"Network timeout: {e}", {"url": API_URL, "reason": "timeout"})
    except ValueError as e:
        raise TrackerError("bad_json", f"Response is not JSON: {e}", {"url": API_URL})


def window(payload: dict, key: str) -> tuple[float | None, datetime | None]:
    w = payload.get(key) or {}
    if not isinstance(w, dict):
        return None, None
    return num(w.get("utilization")), parse_dt(w.get("resets_at"))


def build_row(payload: dict, ts: datetime) -> dict:
    f5, r5 = window(payload, "five_hour")
    f7, r7 = window(payload, "seven_day")
    if f5 is None and f7 is None:
        raise TrackerError("unexpected_response", f"Unexpected response, keys received: {sorted(payload)[:12]}")
    opus, _ = window(payload, "seven_day_opus")
    sonnet, _ = window(payload, "seven_day_sonnet")

    def f(v):
        return "" if v is None else f"{v:g}"

    return {
        "timestamp": iso(ts),
        "five_hour_pct": f(f5),
        "five_hour_resets_at": iso(r5),
        "seven_day_pct": f(f7),
        "seven_day_resets_at": iso(r7),
        "seven_day_opus_pct": f(opus),
        "seven_day_sonnet_pct": f(sonnet),
    }


# --------------------------------------------------------------------------- storage

def append_csv(path: Path, row: dict) -> None:
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)


def load_history(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if parse_dt(r.get("timestamp"))]
    rows.sort(key=lambda r: parse_dt(r["timestamp"]))
    return rows


def _same(a: datetime | None, b: datetime | None) -> bool:
    return a is not None and b is not None and abs((a - b).total_seconds()) <= SAME_WINDOW_TOLERANCE_S


def _new_window_start(a: dict, b: dict) -> float | None:
    """5h % of reading b when b opens a NEW 5-hour window that began after reading a (usage counted from 0), else None.
    If the window began before a, the usage between its start and a is unknown, so nothing is counted."""
    b5 = num(b.get("five_hour_pct"))
    rb, ta, tb = parse_dt(b.get("five_hour_resets_at")), parse_dt(a.get("timestamp")), parse_dt(b.get("timestamp"))
    if b5 is None or b5 <= 0 or rb is None or ta is None or tb is None:
        return None
    if _same(parse_dt(a.get("five_hour_resets_at")), rb):
        return None
    start = rb - timedelta(hours=5)
    return b5 if ta <= start <= tb else None


def _same_window_deltas(rows: list[dict]):
    """(timestamp, d5, d7) for each pair of consecutive readings with d5 > 0 and d7 >= 0, inside the SAME weekly window.
    The 5h part is either the increase inside the same 5-hour window or, when b opens a new window that began after a,
    b's own 5h % (counted from 0, see _new_window_start)."""
    for a, b in zip(rows, rows[1:]):
        a5, b5 = num(a.get("five_hour_pct")), num(b.get("five_hour_pct"))
        a7, b7 = num(a.get("seven_day_pct")), num(b.get("seven_day_pct"))
        if None in (a7, b7) or not _same(parse_dt(a.get("seven_day_resets_at")), parse_dt(b.get("seven_day_resets_at"))):
            continue
        if None not in (a5, b5) and _same(parse_dt(a.get("five_hour_resets_at")), parse_dt(b.get("five_hour_resets_at"))):
            d5 = b5 - a5
        else:
            d5 = _new_window_start(a, b)
            if d5 is None:
                continue
        d7 = b7 - a7
        if d5 > 0 and d7 >= 0:
            yield b["timestamp"], d5, d7


def weekly_by_day(rows: list[dict], weight=None) -> dict:
    """Weekly % consumed per UTC day: increases between consecutive readings of the same 7-day window.
    `weight(timestamp)` multiplies each increase (promotions: see plans.py)."""
    out: dict = {}
    for a, b in zip(rows, rows[1:]):
        a7, b7 = num(a.get("seven_day_pct")), num(b.get("seven_day_pct"))
        if None in (a7, b7) or not _same(parse_dt(a.get("seven_day_resets_at")), parse_dt(b.get("seven_day_resets_at"))):
            continue
        if b7 > a7:
            w = weight(b["timestamp"]) if weight else 1
            out[b["timestamp"][:10]] = out.get(b["timestamp"][:10], 0.0) + (b7 - a7) * w
    return out


def product_by_day(rows: list[dict], snaps: list[dict], key: str = "claude_code", weight=None) -> dict:
    """
    Weekly % consumed by ONE product (Claude Code by default) per UTC day, from the per-product shares (breakdown.csv).

    Why: the transcripts only hold Claude Code's tokens, while the week's % also counts the chats (and Cowork).
    Dividing Code tokens by the whole rise made chat days look wasteful; the product's own points fix that.
    How: in each weekly window the product's cumulative quota (share x week used / 100 at each record) is a curve
    over the week's %; every rise between two readings (usage.csv) gets the rise of that curve over the same span,
    kept between 0 and the rise itself (the shares are rounded to 1 %). After the window's last record the last share
    is carried on. `weight`: as in weekly_by_day. A day with a rise in a window without any record is left out: nothing tells its products apart.
    """
    windows: list[tuple[datetime, list]] = []               # [(reset, [(d7, product quota, share)])], records in time order
    for s in snaps:
        if s["reset"] is None or s["d7"] is None:
            continue
        w = next((pts for r, pts in windows if _same(r, s["reset"])), None)
        if w is None:
            w = []
            windows.append((s["reset"], w))
        share = s["shares"].get(key) or 0.0
        w.append((s["d7"], share * s["d7"] / 100.0, share))

    def curve(pts: list, x: float) -> float:
        lo = (0.0, 0.0, pts[0][2])                          # the window starts at 0 % for every product
        for p in pts:
            if p[0] > x:                                    # lo[0] <= x < p[0]: interpolate on the week's %
                return lo[1] + (x - lo[0]) / (p[0] - lo[0]) * (p[1] - lo[1])
            lo = p
        return lo[1] + (x - lo[0]) * lo[2] / 100.0

    out: dict = {}
    missing: set = set()
    last = None
    for a, b in zip(rows, rows[1:]):
        a7, b7 = num(a.get("seven_day_pct")), num(b.get("seven_day_pct"))
        reset = parse_dt(b.get("seven_day_resets_at"))
        if None in (a7, b7) or b7 <= a7 or not _same(parse_dt(a.get("seven_day_resets_at")), reset):
            continue
        day = b["timestamp"][:10]
        if last is None or not _same(last[0], reset):
            last = next(((r, pts) for r, pts in windows if _same(r, reset)), None)
        if last is None:
            missing.add(day)
            continue
        part = curve(last[1], b7) - curve(last[1], a7)
        w = weight(b["timestamp"]) if weight else 1
        out[day] = out.get(day, 0.0) + min(max(part, 0.0), b7 - a7) * w
    return {d: round(v, 2) for d, v in out.items() if d not in missing}


def tokens_state(data_dir: Path, rows: list[dict], now: datetime, plan: str | None = None, since: str | None = None):
    """Token counters from the local transcripts (see transcripts.py), only for the real data folder.
    Never lets a problem there break a quota reading."""
    if data_dir.resolve() != DATA_DIR.resolve():
        return None
    try:
        import importlib
        import transcripts
        transcripts = importlib.reload(transcripts)      # the poller is long-lived: pick up script updates like it does for this file
        snaps, on = load_breakdown_history(data_dir / "breakdown.csv"), plans.enabled(data_dir)

        def mult(ts: str) -> float:                  # base points per displayed point at that moment
            p = plans.promo_at(parse_dt(ts), plan) if on else None
            return p["mult"] if p else 1
        return transcripts.summary(transcripts.scan(data_dir), now, weekly_by_day(rows), product_by_day(rows, snaps),
                                   base_by_day=weekly_by_day(rows, mult), base_code_by_day=product_by_day(rows, snaps, weight=mult),
                                   mult_now=mult(iso(now)), plan_since=since)
    except Exception as e:                      # unreadable folder, odd file: log the type only, never a line of a transcript
        log(data_dir, f"transcripts: {type(e).__name__}")
        return None


def hourly_5h(rows: list[dict]) -> list:
    """5-hour usage consumed per clock hour (UTC), whole history: [[hour_iso, 5h-%]], hours without usage left out.
    Sum of the increases between consecutive readings of the same 5-hour window (plus the first reading of a new window), credited to the later reading's hour."""
    out: dict = {}
    for a, b in zip(rows, rows[1:]):
        a5, b5 = num(a.get("five_hour_pct")), num(b.get("five_hour_pct"))
        if None not in (a5, b5) and _same(parse_dt(a.get("five_hour_resets_at")), parse_dt(b.get("five_hour_resets_at"))):
            d5 = b5 - a5
        else:
            d5 = _new_window_start(a, b)        # first reading of a new window: its % counts from 0
        if d5 is None or d5 <= 0:
            continue
        h = parse_dt(b["timestamp"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00:00Z")
        out[h] = out.get(h, 0.0) + d5
    return [[h, round(v, 1)] for h, v in sorted(out.items())]


MIN_5H_POINTS_PER_DAY = 5.0      # a day with less 5h usage is too noisy to give its own ratio (weekly % are integers)


def ratio_daily(rows: list[dict], since: str | None = None) -> list[dict]:
    """
    Evolution of the 5h -> week ratio, one entry per UTC day with usage: {day, d5, d7, ratio, cum}.
    `ratio` = that day alone (None when under MIN_5H_POINTS_PER_DAY), `cum` = the all-time estimate up to the end of that
    day (None until MIN_5H_POINTS_FOR_RATIO), i.e. what the widget would have shown that evening.
    It starts again on the day after `since` (change of plan: the limits, and maybe the ratio, are not the same).
    """
    days: dict[str, list[float]] = {}
    for ts, d5, d7 in _same_window_deltas(rows):
        acc = days.setdefault(ts[:10], [0.0, 0.0])
        acc[0] += d5
        acc[1] += d7
    out, c5, c7, before = [], 0.0, 0.0, ""
    for day in sorted(days):
        d5, d7 = days[day]
        if since and before <= since[:10] < day:
            c5 = c7 = 0.0
        before = day
        c5 += d5
        c7 += d7
        out.append({
            "day": day, "d5": round(d5, 1), "d7": round(d7, 1),
            "ratio": round(100.0 * d7 / d5, 2) if d5 >= MIN_5H_POINTS_PER_DAY else None,
            "cum": round(100.0 * c7 / c5, 2) if c5 >= MIN_5H_POINTS_FOR_RATIO and c7 > 0 else None,
        })
    return out


def estimate_ratio(rows: list[dict]) -> tuple[float | None, float]:
    """
    How many % of the week one full 5-hour window costs.
    Between consecutive readings inside the SAME windows (no reset in between) we add up
    the 5h increase and the 7d increase: ratio = 100 * sum(d7) / sum(d5).
    Returns (ratio, or None when there is not enough data; total 5h points observed).
    """
    s5 = s7 = 0.0
    for _, d5, d7 in _same_window_deltas(rows):
        s5 += d5
        s7 += d7
    if s5 < MIN_5H_POINTS_FOR_RATIO or s7 <= 0:
        return None, s5
    return 100.0 * s7 / s5, s5


def _atomic_write(path: Path, text: str) -> None:
    try:
        if path.read_text(encoding="utf-8") == text:
            return          # unchanged: no write (matters on a synced folder)
    except OSError:
        pass
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")      # own name: the poller and the server never share a temp file
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:          # Windows: the widget server (or a sync tool) has the file open right now
            if attempt == 19:
                raise
            time.sleep(0.1)


def extract_breakdown(payload: dict) -> dict | None:
    """Weekly usage split by product (Claude Code, Chats, Cowork...), as % of what was used."""
    b = payload.get("seven_day_breakdown")
    if not isinstance(b, dict) or not isinstance(b.get("rows"), list):
        return None
    rows = [
        {"key": r.get("key"), "name": r.get("display_name") or r.get("key"), "pct": num(r.get("percent"))}
        for r in b["rows"] if isinstance(r, dict)
    ]
    return {"as_of": b.get("as_of"), "rows": rows}


BREAKDOWN_FIELDS = ["timestamp", "seven_day_pct", "seven_day_resets_at", "key", "name", "pct"]


def load_breakdown_history(path: Path) -> list[dict]:
    """breakdown.csv grouped by reading: [{t, d7, reset, shares: {key: pct}}], oldest first."""
    if not path.exists():
        return []
    snaps: dict[str, dict] = {}
    try:
        fh = path.open(newline="", encoding="utf-8")
    except PermissionError:                 # locked by a spreadsheet: no per-day split this time
        return []
    with fh:
        for r in csv.DictReader(fh):
            t = parse_dt(r.get("timestamp"))
            if not t or num(r.get("pct")) is None:
                continue
            s = snaps.setdefault(r["timestamp"], {"t": t, "d7": num(r.get("seven_day_pct")),
                                                  "reset": parse_dt(r.get("seven_day_resets_at")), "shares": {}})
            s["shares"][r["key"]] = num(r["pct"])
    return sorted(snaps.values(), key=lambda s: s["t"])


def append_breakdown(path: Path, row: dict, breakdown: dict) -> None:
    """Record the per-product shares of this reading, unless nothing changed since the last record of this window."""
    d7, reset = num(row.get("seven_day_pct")), parse_dt(row.get("seven_day_resets_at"))
    shares = {r["key"]: r["pct"] for r in breakdown["rows"] if r.get("key") and r.get("pct") is not None}
    if d7 is None or not shares:
        return
    hist = load_breakdown_history(path)
    if hist and hist[-1]["d7"] == d7 and hist[-1]["shares"] == shares and _same(hist[-1]["reset"], reset):
        return
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=BREAKDOWN_FIELDS)
        if new:
            w.writeheader()
        for r in breakdown["rows"]:
            if r.get("key") in shares:
                w.writerow({"timestamp": row["timestamp"], "seven_day_pct": row["seven_day_pct"],
                            "seven_day_resets_at": row["seven_day_resets_at"], "key": r["key"],
                            "name": r.get("name") or r["key"], "pct": f"{r['pct']:g}"})


def _local_midnights(start: datetime, end: datetime) -> list[datetime]:
    """Local midnights strictly between start and end (as UTC datetimes)."""
    out, day = [], start.astimezone().date()
    while True:
        day += timedelta(days=1)
        m = datetime(day.year, day.month, day.day).astimezone().astimezone(timezone.utc)
        if m >= end:
            return out
        if m > start:
            out.append(m)


def daily_breakdown(snaps: list[dict], rows: list[dict], now: datetime) -> dict:
    """
    Split each product's weekly usage by local day: {key: [{"day": "YYYY-MM-DD" or None, "pts"}]}.

    Each product is measured on its own: its cumulative quota at a recorded reading is its share x week
    used / 100 (breakdown.csv), and a day gets the rise of THAT product between the day's two midnights.
    So a Code-only day shows up in the Code bar and not in the others.
    At a midnight between two records the value is interpolated on the week's % (usage.csv); records
    are at most a few minutes apart while the poller runs, so this only matters when it was off.
    Before the first record of the week nothing tells the days apart: that usage is one segment with
    "day": None ("earlier"), exact in total for each product but not split by day.
    """
    if not snaps or not snaps[-1]["reset"]:
        return {}
    reset = snaps[-1]["reset"]
    start = reset - timedelta(days=7)
    snaps = [s for s in snaps if _same(s["reset"], reset) and s["d7"] is not None and s["t"] >= start]
    if not snaps:
        return {}
    usage = [(parse_dt(r["timestamp"]), num(r.get("seven_day_pct"))) for r in rows
             if _same(parse_dt(r.get("seven_day_resets_at")), reset) and num(r.get("seven_day_pct")) is not None]
    usage = [(t, v) for t, v in usage if start <= t]
    first, end = snaps[0]["t"], min(now, snaps[-1]["t"])
    # boundaries: week start, the first record, then every local midnight after it, then the last record
    bounds = sorted({start, first, end, *(m for m in _local_midnights(start, end) if m > first)})

    def d7_at(b: datetime) -> float:
        v = 0.0
        for t, x in usage:
            if t > b:
                break
            v = x
        return v

    def quota(snap: dict, key: str) -> float:
        return (snap["shares"].get(key) or 0.0) * snap["d7"] / 100.0

    def quota_at(b: datetime, key: str) -> float:
        if b < first:
            return 0.0                                          # only the week start is before the first record
        before = [s for s in snaps if s["t"] <= b][-1]
        after = next((s for s in snaps if s["t"] > b), None)
        if after is None or after["d7"] <= before["d7"]:
            return quota(before, key)
        frac = min(1.0, max(0.0, (d7_at(b) - before["d7"]) / (after["d7"] - before["d7"])))
        return quota(before, key) + frac * (quota(after, key) - quota(before, key))

    out: dict[str, list] = {}
    for key in snaps[-1]["shares"]:
        segs = []
        for a, b in zip(bounds, bounds[1:]):
            pts = max(0.0, quota_at(b, key) - quota_at(a, key))
            if b == first:                                      # everything before tracking started
                one_day = a.astimezone().date() == (b - timedelta(seconds=1)).astimezone().date()
                day = a.astimezone().date().isoformat() if one_day else None
            else:
                day = a.astimezone().date().isoformat()
            if segs and day is not None and segs[-1]["day"] == day:
                segs[-1]["pts"] += pts
            else:
                segs.append({"day": day, "pts": pts})
        out[key] = [dict(g, pts=round(g["pts"], 2)) for g in segs if g["pts"] >= 0.01]
    return out


def previous_breakdown(data_dir: Path) -> dict | None:
    try:
        return json.loads((data_dir / "latest.json").read_text(encoding="utf-8")).get("breakdown")
    except (OSError, ValueError, AttributeError):
        return None


MAX_ERRORS_KEPT = 30


def record_diagnostic(data_dir: Path, now: datetime, err: "TrackerError | None") -> dict:
    """Keep a short history of failures in errors.json; return what the widget shows.

    consecutive = failures in a row since the last successful reading (0 when it worked).
    """
    p = data_dir / "errors.json"
    try:
        hist = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(hist, dict):
            raise ValueError
    except (OSError, ValueError):
        hist = {}
    events = hist.get("events") if isinstance(hist.get("events"), list) else []
    consecutive = int(hist.get("consecutive") or 0)
    if err is None:
        consecutive = 0
    else:
        consecutive += 1
        events.append({"t": iso(now), "code": err.code, "message": str(err), **err.detail})
        events = events[-MAX_ERRORS_KEPT:]
    try:
        _atomic_write(p, json.dumps({"consecutive": consecutive, "events": events}, ensure_ascii=False, indent=1))
    except OSError:
        pass
    return {"consecutive": consecutive, "last": events[-1] if (err and events) else None,
            "recent": events[-8:][::-1], "kept": len(events)}


def write_outputs(data_dir: Path, rows: list[dict], now: datetime, error: str | None,
                  breakdown: dict | None = None, error_code: str | None = None,
                  diagnostics: dict | None = None) -> dict:
    last = rows[-1] if rows else None
    plan, since = plans.current(data_dir)
    ratio, ratio_points = estimate_ratio([r for r in rows if r["timestamp"][:10] > since[:10]] if since else rows)
    if ratio is None and since:                                      # just changed: the old plan's ratio is the best guess
        ratio, ratio_points = estimate_ratio(rows)
    promo = plans.promo_at(now, plan) if plans.enabled(data_dir) else None
    cutoff = now - timedelta(days=HISTORY_DAYS)
    history = []
    recent = [r for r in rows if parse_dt(r["timestamp"]) >= cutoff]
    for i, r in enumerate(recent):          # repeated values add nothing (the poller can read every 30 s): keep changes + last
        h = {"t": r["timestamp"], "h5": num(r.get("five_hour_pct")), "d7": num(r.get("seven_day_pct"))}
        if history and i < len(recent) - 1 and (history[-1]["h5"], history[-1]["d7"]) == (h["h5"], h["d7"]):
            continue
        history.append(h)
    state = {
        "schema": SCHEMA,
        "generated_at": iso(now),
        "fetched_at": last["timestamp"] if last else None,
        "five_hour": {"pct": num(last.get("five_hour_pct")), "resets_at": last.get("five_hour_resets_at") or None} if last else None,
        "seven_day": {"pct": num(last.get("seven_day_pct")), "resets_at": last.get("seven_day_resets_at") or None} if last else None,
        "seven_day_opus_pct": num(last.get("seven_day_opus_pct")) if last else None,
        "seven_day_sonnet_pct": num(last.get("seven_day_sonnet_pct")) if last else None,
        "ratio_estimate": round(ratio, 2) if ratio else None,
        "ratio_points": round(ratio_points, 1),
        "ratio_default": DEFAULT_RATIO,
        "ratio_daily": ratio_daily(rows, since),
        "hourly_5h": hourly_5h(rows),
        "first_at": rows[0]["timestamp"] if rows else None,
        "tokens": tokens_state(data_dir, rows, now, plan, since),
        "plan": plan,
        "promo": {k: promo[k] for k in ("id", "mult", "start", "end")} if promo else None,
        "samples": len(rows),
        "history": history,
        "breakdown": breakdown,
        "error": error,
        "error_code": error_code,
        "diagnostics": diagnostics,
        "token_expires_at": iso(token_expiry()) or None,
    }
    text = json.dumps(state, ensure_ascii=False, indent=1)
    text = text.replace(json.dumps(str(Path.home()))[1:-1], "~")     # no account name in what the widget server hands out
    _atomic_write(data_dir / "latest.json", text)
    _atomic_write(data_dir / "latest.js", "window.CLAUDE_USAGE = " + text + ";\n")
    return state


def log(data_dir: Path, msg: str) -> None:
    p = data_dir / "tracker.log"
    try:
        if p.exists() and p.stat().st_size > MAX_LOG_BYTES:
            p.write_text(p.read_text(encoding="utf-8")[-MAX_LOG_BYTES // 2:], encoding="utf-8")
        with p.open("a", encoding="utf-8") as fh:
            fh.write(f"{iso(now_utc())}  {msg}\n")
    except OSError:
        pass


# --------------------------------------------------------------------------- entry point

READING_LOCK_NAME = "reading.lock"
READING_LOCK_TIMEOUT_S = 30.0


def _try_lock(fh) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fh) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def reading_lock(data_dir: Path, timeout: float):
    """Cross-process lock (data/reading.lock) so that two readings never run at the same time.

    Waits up to `timeout` seconds; yields True when the lock is held, False on timeout.
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    fh = open(data_dir / READING_LOCK_NAME, "a+")
    held = False
    try:
        deadline = time.monotonic() + timeout
        while True:
            held = _try_lock(fh)
            if held or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        yield held
    finally:
        if held:
            _unlock(fh)
        fh.close()


def run(data_dir: Path = DATA_DIR, payload: dict | None = None, now: datetime | None = None):
    """One complete reading, serialised across processes by `reading_lock`.

    If another reading holds the lock for more than READING_LOCK_TIMEOUT_S, returns the saved state
    with error code "busy" instead.
    """
    with reading_lock(data_dir, READING_LOCK_TIMEOUT_S) as held:
        if not held:
            try:
                state = json.loads((data_dir / "latest.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            state["error_code"] = "busy"
            return None, "Another reading is still in progress.", state
        return _run_locked(data_dir, payload, now)


def _run_locked(data_dir: Path, payload: dict | None, now: datetime | None):
    """One complete reading. `payload` lets tests inject an API response.

    Returns (row or None, error message or None, state dict).
    """
    now = now or now_utc()
    data_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        try:
            os.chmod(data_dir, 0o700)                         # keep other users of a shared machine out
        except OSError:
            pass
    row, error, error_code, breakdown, failure = None, None, None, None, None
    try:
        if payload is None:
            payload = fetch_usage(fresh_token(data_dir, now))
            try:
                plans.record(data_dir, read_plan(), now)
            except OSError:                                   # not worth losing the reading
                pass
        _atomic_write(data_dir / "last_response.json", json.dumps(payload, ensure_ascii=False, indent=2))
        row = build_row(payload, now)
        try:
            append_csv(data_dir / "usage.csv", row)
        except PermissionError:
            raise TrackerError("file_locked", "Cannot write data/usage.csv: it is open in another program "
                                              "(Excel, LibreOffice...). Close it; the next reading retries.",
                               {"path": display_path(data_dir / "usage.csv")})
        breakdown = extract_breakdown(payload)
        if breakdown:
            try:
                append_breakdown(data_dir / "breakdown.csv", row, breakdown)
            except PermissionError:      # open in a spreadsheet: skip this record, the reading itself is fine
                log(data_dir, "WARNING data/breakdown.csv is open in another program: per-product record skipped")
    except TrackerError as e:
        error, error_code, failure = str(e), e.code, e
    diagnostics = record_diagnostic(data_dir, now, failure)
    if breakdown is None:
        breakdown = previous_breakdown(data_dir)
    rows = load_history(data_dir / "usage.csv")
    if breakdown and isinstance(breakdown.get("rows"), list):
        days = daily_breakdown(load_breakdown_history(data_dir / "breakdown.csv"), rows, now)
        for r in breakdown["rows"]:
            r["days"] = days.get(r.get("key"), [])
    state = write_outputs(data_dir, rows, now, error, breakdown, error_code, diagnostics)
    if error:
        d = failure.detail
        extra = "".join(f" {k}={d[k]}" for k in ("status", "retry_after", "request_id") if d.get(k))
        log(data_dir, f"ERROR [{error_code}]{extra} (failure #{diagnostics['consecutive']} in a row) " + error)
    else:
        log(data_dir, f"OK 5h={row['five_hour_pct']}% 7d={row['seven_day_pct']}%")
        try:                                     # HUB-1: also send it to the hub, if this PC is set up for one
            import hub
            failed = hub.push(data_dir, row)
            if failed:
                log(data_dir, f"WARNING hub push failed: {failed} (the reading is saved here)")
        except Exception as e:
            log(data_dir, f"WARNING hub push: {type(e).__name__}")
    return row, error, state


def _fmt_reset(s: str) -> str:
    d = parse_dt(s)
    if not d:
        return "no active window"
    left = d - now_utc()
    h, m = divmod(max(0, int(left.total_seconds() // 60)), 60)
    days, h = divmod(h, 24)
    when = d.astimezone().strftime("%a %d/%m %H:%M")
    return f"resets {when} (in {f'{days} d ' if days else ''}{h} h {m:02d})"


def main() -> int:
    row, error, state = run()
    if error:
        print("ERROR:", error)
        return 1
    print(f"5 hours : {row['five_hour_pct'] or '-'} %  | {_fmt_reset(row['five_hour_resets_at'])}")
    print(f"7 days  : {row['seven_day_pct'] or '-'} %  | {_fmt_reset(row['seven_day_resets_at'])}")
    r = state["ratio_estimate"]
    print(f"Readings stored: {state['samples']}  | 5h->7d ratio: "
          + (f"{r} % (estimated)" if r else f"{DEFAULT_RATIO} % (assumption, not enough data yet)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
