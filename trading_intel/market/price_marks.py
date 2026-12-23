"""Pre-market / after-hours high and low, and the all-time records (2026-12-23). Pure maths, no database, no vendor.

Reader names: trading_intel/market/prices.py (D18). Job: scheduler/jobs/price_marks.py."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from trading_intel.market.prices import in_window, windows

ET = ZoneInfo("America/New_York")
SPIKE = 1.25        # a minute's high this far over its own open and close is one stray print, not a price that traded
BAD_DAY = 3.0       # same for a day: EXEL 2007-10-22 is stored with a high of 999.99 and a close of 10.98
BREAK = 8.0         # an overnight step this large is a broken price scale (a split not carried back), not a move
STEP = (0.72, 1.40)     # an overnight step outside this may be a split: compare the name's history with the vendor's
SAME = 0.02         # vendor and stored price agree

Bar = tuple[date, float | None, float | None, float | None, float]     # day, open, high, low, close


def _ends(o: float | None, h: float | None, lo: float | None, c: float, slack: float) -> tuple[float, float]:
    top, bot = max(x for x in (o, c) if x), min(x for x in (o, c) if x)
    hi = h if h is not None and top <= h <= top * slack else top
    low = lo if lo is not None and bot / slack <= lo <= bot else bot
    return hi, low


def ext_marks(bars: Iterable[dict[str, Any]], days: Sequence[date]) -> dict[date, dict[str, float | None]]:
    """Vendor minute bars (t = epoch ms, o h l c) -> {day: px_pre_high / low, px_post_high / low}; None = no trade."""
    win = {d: windows(d) for d in days}
    got: dict[date, dict[str, list[tuple[float, float]]]] = {d: {"pre": [], "post": []} for d in days}
    for b in bars:
        if not b.get("t") or not b.get("c"):
            continue
        ts = datetime.fromtimestamp(float(b["t"]) / 1000, ET).replace(tzinfo=None)
        w = win.get(ts.date())
        if w is None:
            continue
        for part, span in (("pre", w.pre), ("post", w.after)):
            if in_window(ts, span):
                got[ts.date()][part].append(_ends(b.get("o"), b.get("h"), b.get("l"), b["c"], SPIKE))
    out = {}
    for d, parts in got.items():
        row: dict[str, float | None] = {}
        for part, hl in parts.items():
            row[f"px_{part}_high"] = max((h for h, _ in hl), default=None)
            row[f"px_{part}_low"] = min((lo for _, lo in hl), default=None)
        out[d] = row
    return out


def evening_end(day: date) -> datetime:
    """After-hours trading runs four hours: to 20:00, on a half day to 17:00."""
    return windows(day).after[0] + timedelta(hours=4)


def last_minute(bars: Iterable[dict[str, Any]], day: date) -> datetime | None:
    """Newest bar of ``day``: tells whether the vendor already serves that evening."""
    ts = [datetime.fromtimestamp(float(b["t"]) / 1000, ET).replace(tzinfo=None) for b in bars if b.get("t")]
    return max((t for t in ts if t.date() == day), default=None)


def steps(rows: Sequence[Bar], low: float = STEP[0], high: float = STEP[1]) -> list[date]:
    """Days whose open (else close) is outside low .. high times the close before."""
    out = []
    for a, b in zip(rows, rows[1:], strict=False):
        r = (b[1] or b[4]) / a[4] if a[4] else 1.0
        if r <= low or r >= high:
            out.append(b[0])
    return out


def records(rows: Sequence[Bar]) -> dict[str, Any] | None:
    """px_ath .. from one name's bars, oldest first. None when the price scale is broken somewhere in them: a wrong
    record is worse than a blank one."""
    rows = [r for r in rows if r[4] and r[4] > 0]
    if not rows or steps(rows, 1 / BREAK, BREAK):
        return None
    out: dict[str, Any] = {"px_hist_from": rows[0][0]}
    for d, o, h, lo, c in rows:
        hi, low = _ends(o, h, lo, c, BAD_DAY)
        for key, v, better in (("px_ath", hi, 1), ("px_ath_close", c, 1), ("px_atl", low, -1), ("px_atl_close", c, -1)):
            if key not in out or (v - out[key]) * better > 0:
                out[key], out[f"{key}_on"] = float(v), d
    return out


def restate(stored: dict[date, Bar], vendor: dict[date, Bar]) -> tuple[list[date], str]:
    """Days to rewrite with the vendor's split-adjusted bars, and why. Nothing is rewritten unless both sides agree on the
    newest day they share (same share, same scale today)."""
    both = sorted(set(stored) & set(vendor))
    if len(both) < 2:
        return [], "no shared days"

    def off(d: date) -> bool:
        return abs(vendor[d][4] / stored[d][4] - 1) > SAME if stored[d][4] and vendor[d][4] else True

    if off(both[-1]):
        return [], "the newest day differs"
    bad = [d for d in both if off(d)]
    if not bad:
        return [], "same"
    first = min(stored)
    if first < both[0]:                 # older stored days the vendor did not send would stay on the old scale
        return [], "vendor history is shorter"
    if len(steps([vendor[d] for d in both])) >= len(steps([stored[d] for d in both])):
        return [], "the vendor's history is no cleaner"
    return bad, "split"
