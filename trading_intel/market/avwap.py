"""Anchored VWAP: the average price paid since an event, and the swing-trade read built on it (2026-12-21).

Mithil 12/21 05:27: "vwap: i want this on daily and 4 hr to find stock for swing trade. it should be for all stock".
Method: Brian Shannon (@alphatrends), project doc claude/vwap-lowry-method-20261221.md.

``wavg`` is THE volume-weighted average price of the house; market/tape, market/confluence_layers, market/es_tape and
grader/technicals call it (until 12/21 each had its own copy).

Four anchors per stock: Jan 1, the 52-week high, the 6-month low, the 6-month biggest-volume day.
The daily bars place the lines (the ZONE), the 4-hour bars time the turn (the ENTRY):
    TURN     price dipped onto a rising line and a 4-hour bar of the newest session then closed above the high of the 4
             bars before it (Shannon: wait for the higher high, never buy the touch)
    AT LINE  the newest close sits within a quarter of a normal day (ATR) of a rising line; no turn yet
    ABOVE / BELOW  above / below every line;  MIXED  between them
Stop = the low of the dip minus a tenth of a normal day.

NOT a signal (rule 4). Tested 12/21 on 395 liquid stocks, 4-hour bars 2024-01 -> 2026-12: TURN beat the average stock
over 20 days 47% of the time, the same as any 4-hour turn (47%) and a line from a random day (46%). It shows where to
look and where you are wrong; it does not pick winners. Pure functions, no I/O.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

Bar = Sequence  # [time "YYYY-MM-DD[ HH:MM]", open, high, low, close, volume]
KEYS = ("ytd", "high", "low", "vol")
NAMES = {"ytd": "Jan 1", "high": "52-week high", "low": "6-month low", "vol": "biggest-volume day"}
MIN_AGE = 10          # sessions since the anchor before a line counts
SLOPE = 5             # a line is rising when it is above its value 5 sessions ago
TOUCH, UNDER = 0.25, 0.75     # the dip low may stop 0.25 ATR above the line or go 0.75 ATR under it
TURN_BARS, DIP_BARS = 4, 10   # 4-hour bars: the high to beat, and how far back the dip low may be
LIST_MIN_LINES, LIST_MIN_DV, LIST_MIN_PX, LIST_MAX = 2, 20e6, 5.0, 10
LIST_MAX_RISK = 0.10  # further than 10% above its stop = it already ran (CSCO 12/09: 17%)


def wavg(rows: Iterable[tuple[float | None, float | None, float | None, float | None]]) -> float | None:
    """Volume-weighted typical price of (high, low, close, volume) rows; None without volume."""
    num = den = 0.0
    for h, lo, c, v in rows:
        if not v or h is None or lo is None or c is None:
            continue
        num += (float(h) + float(lo) + float(c)) / 3.0 * float(v)
        den += float(v)
    return num / den if den > 0 else None


def line(bars: Sequence[Bar], start: int) -> list[float | None]:
    """The running anchored VWAP for every bar; None before the anchor."""
    out: list[float | None] = [None] * len(bars)
    num = den = 0.0
    for i in range(max(start, 0), len(bars)):
        _, _, h, lo, c, v = bars[i]
        num += (h + lo + c) / 3.0 * (v or 0)
        den += v or 0
        out[i] = num / den if den else None
    return out


def anchors(bars: Sequence[Bar]) -> dict[str, int]:
    """Bar index of each anchor (oldest bar first)."""
    n = len(bars)
    if n < 2:
        return {}
    yr, a, b = str(bars[-1][0])[:4], max(0, n - 252), max(0, n - 126)
    out = {"high": max(range(a, n), key=lambda i: bars[i][2]), "low": min(range(b, n), key=lambda i: bars[i][3]),
           "vol": max(range(b, n), key=lambda i: bars[i][5] or 0)}
    ytd = next(i for i in range(n) if str(bars[i][0])[:4] == yr)
    if ytd > 0:                                  # listed this year: Jan 1 would only be the first stored bar
        out["ytd"] = ytd
    return {k: out[k] for k in KEYS if k in out}


def atr(bars: Sequence[Bar], n: int = 14) -> float | None:
    if len(bars) < n + 1:
        return None
    tr = [max(b[2] - b[3], abs(b[2] - p[4]), abs(b[3] - p[4])) for p, b in zip(bars[-n - 1:-1], bars[-n:], strict=True)]
    return sum(tr) / n or None


@dataclass
class Read:
    state: str = "NO DATA"
    close: float | None = None
    lines: dict[str, dict] = field(default_factory=dict)     # key -> {v, day, up, gap, series}
    touched: list[str] = field(default_factory=list)         # the rising lines the dip reached
    five_up: bool | None = None
    atr: float | None = None
    dip: float | None = None
    dip_i: int | None = None                                  # index in the 4-hour bars
    turn_i: int | None = None
    stop: float | None = None
    has_h4: bool = False


def turn(h4: Sequence[Bar], first: int) -> tuple[int, int] | None:
    """(turn bar, dip bar): the newest bar from ``first`` on that is the FIRST close above the prior 4 highs."""
    for j in range(len(h4) - 1, max(first, DIP_BARS) - 1, -1):
        if not (h4[j][4] > max(b[2] for b in h4[j - TURN_BARS:j])
                and h4[j - 1][4] <= max(b[2] for b in h4[j - TURN_BARS - 1:j - 1])):
            continue
        k = min(range(j - DIP_BARS, j + 1), key=lambda i: h4[i][3])
        if j - k >= 2:
            return j, k
    return None


def read(daily: Sequence[Bar], h4: Sequence[Bar] = (), price: float | None = None) -> Read:
    """Everything the picture and the nightly columns need for one stock (bars oldest first, prices split-adjusted).
    ``price`` = the current price when it is newer than the last bar (before the open, after the close)."""
    r = Read()
    if len(daily) < 30:
        return r
    n, r.atr, r.close = len(daily), atr(daily), float(price or daily[-1][4])
    for k, a in anchors(daily).items():
        s = line(daily, a)
        v = s[-1]
        if v is None or n - 1 - a < MIN_AGE:
            continue
        r.lines[k] = {"v": v, "day": str(daily[a][0])[:10], "i": a, "up": v > (s[-1 - SLOPE] or v), "gap": r.close / v - 1,
                      "series": s, "prev": s[-2]}
    c = [b[4] for b in daily[-6:]]
    r.five_up = sum(c[1:]) >= sum(c[:5])
    if not r.lines or not r.atr:
        return r
    up = {k: x for k, x in r.lines.items() if x["up"]}
    last_day = str(daily[-1][0])[:10]
    bars4 = [b for b in h4 if str(b[0])[:10] <= last_day]
    r.has_h4 = len(bars4) > DIP_BARS + TURN_BARS and str(bars4[-1][0])[:10] == last_day
    if r.has_h4:
        t = turn(bars4, next(i for i, b in enumerate(bars4) if str(b[0])[:10] == last_day))
        if t:
            j, k = t
            low, px = bars4[k][3], bars4[j][4]
            hit = [q for q, x in up.items() if x["prev"] and low <= x["prev"] + TOUCH * r.atr
                   and low >= x["prev"] - UNDER * r.atr and px > x["prev"]]
            if hit and r.close > low - 0.1 * r.atr:
                r.touched, r.dip, r.dip_i, r.turn_i, r.stop = hit, low, k, j, low - 0.1 * r.atr
                r.state = "TURN"
                return r
    near = [q for q, x in up.items() if abs(r.close - x["v"]) <= TOUCH * r.atr]
    if near:
        r.state, r.touched = "AT LINE", near
    else:
        above = [x["gap"] > 0 for x in r.lines.values()]
        r.state = "ABOVE" if all(above) else "BELOW" if not any(above) else "MIXED"
    return r


def columns(r: Read) -> dict[str, object]:
    """The compass_daily av_* values of one read."""
    return {**{f"av_{k}": (round(r.lines[k]["v"], 4) if k in r.lines else None) for k in KEYS},
            "av_state": r.state if r.lines else None, "av_n": len(r.touched) if r.lines else None,
            "av_stop": round(r.stop, 4) if r.stop else None, "av_5up": r.five_up}


LINE_UP = 0.01        # an option level and a VWAP / volume line within 1% of each other "line up"
PRICE_NAMES = {"ytd": "Jan 1 line", "high": "52-week-high line", "low": "6-month-low line", "vol": "biggest-volume-day line",
               "poc": "3-month most-traded price", "val": "3-month busy-zone low", "vah": "3-month busy-zone high"}


def lines_up(options: dict[str, float | None], prices: dict[str, float | None], tol: float = LINE_UP) -> list[dict]:
    """Option levels (call wall, put wall, flips) that sit within ``tol`` of a VWAP line or a volume-profile level.
    One match per option level (the closest), nearest pairs first. Mithil 12/21 20:11. Untested as a signal."""
    out = []
    for oname, ov in options.items():
        if not ov:
            continue
        near = [(abs(pv / ov - 1), pname, pv) for pname, pv in prices.items() if pv and abs(pv / ov - 1) <= tol]
        if near:
            gap, pname, pv = min(near)
            out.append({"option": oname, "at": ov, "line": PRICE_NAMES.get(pname, pname), "line_at": pv, "gap": gap})
    return sorted(out, key=lambda x: x["gap"])


def lines_up_text(m: list[dict], px=lambda v: f"{v:,.2f}", n: int = 2) -> str:  # noqa: ANN001
    """'Put wall 75.00 sits on the 3-month busy-zone low 74.70.' for the closest ``n`` pairs; '' when none."""
    return " ".join(f"{x['option']} {px(x['at'])} sits on the {x['line']} {px(x['line_at'])}." for x in m[:n])


def pick(rows: Iterable[dict], cap: int = LIST_MAX) -> list[dict]:
    """The swing list from stored rows: a TURN off 2+ rising lines, 5-day average not falling, above the 200-day,
    $20M+ a day, $5+, at most 10% above the stop, no ETFs. Most lines first, then the smallest distance to the stop. Rows: symbol, close, av_*, dv20, above200, is_etf."""
    out = []
    for x in rows:
        if (x.get("av_state") != "TURN" or (x.get("av_n") or 0) < LIST_MIN_LINES or not x.get("av_5up") or not x.get("above200")
                or (x.get("dv20") or 0) < LIST_MIN_DV or (x.get("close") or 0) < LIST_MIN_PX or not x.get("av_stop") or x.get("is_etf")):
            continue
        risk = 1 - x["av_stop"] / x["close"]
        if risk <= LIST_MAX_RISK:
            out.append({**x, "risk": risk})
    return sorted(out, key=lambda x: (-x["av_n"], x["risk"], x["symbol"]))[:cap]
