# ruff: noqa: E501, RUF001
"""stock_map - the numbers behind the first "swing NVDA" picture (2026-12-22, Mithil: "price graph and trend thats imp").

One stock, one price scale: options levels of the next 21 days (greeks/stock_levels, the same ones as the levels
picture), daily candles with the 20 / 50 / 200-day averages and one anchored VWAP, and the chart levels (Fib, busiest
price, open gaps, the 6-month low / high). Rows where an options level and a chart level sit together are "agree"
zones, sized by the stock's own normal day (ATR). Pure, no I/O. Descriptor only (rule 4): the zones are not tested.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from trading_intel.market.price_map import agree, fib_lines, item, merge

MATTERS = 0.10          # dealers must trade 10% of a normal day per 1% move before their hedging steers price (Lakha)
WINDOWS = (66, 45, 31)  # sessions drawn: the longest one that still leaves the options levels readable
READABLE = 0.28         # share of the picture's height the options levels need


def _sma(c: Sequence[float], n: int, back: int = 0) -> float | None:
    e = len(c) - back
    return sum(c[e - n:e]) / n if e >= n else None


def trend(c: Sequence[float], price: float) -> tuple[str, str]:
    """('up' | 'down' | 'mixed', plain words) from price against the 50 and 200-day average and their direction."""
    a50, a200 = _sma(c, 50), _sma(c, 200)
    if a50 is None:
        return "mixed", "Too little price history"
    r50 = a50 > (_sma(c, 50, 5) or a50)
    if a200 is None:
        k = "up" if price > a50 and r50 else "down" if price < a50 and not r50 else "mixed"
        return k, f"{'Above' if price > a50 else 'Below'} {'a rising' if r50 else 'a falling'} 50-day"
    r200 = a200 > (_sma(c, 200, 5) or a200)
    if price > a50 and price > a200:
        return ("up" if r50 else "mixed"), "Above rising 50 and 200-day" if r50 and r200 else "Above the 50 and 200-day"
    if price < a50 and price < a200:
        return ("mixed" if r50 else "down"), "Below the 50 and 200-day" if r50 or r200 else "Below falling 50 and 200-day"
    return "mixed", "Above 50-day, below 200-day" if price > a50 else "Below 50-day, above 200-day"


def open_gaps(bars: Sequence[Sequence], price: float, min_size: float) -> dict[str, tuple[float, float]]:
    """The nearest untraded price gap under and over the price in the bars: {'below' / 'above': (low edge, high edge)}."""
    out: dict[str, tuple[float, float]] = {}
    for i in range(1, len(bars)):
        a, b, rest = bars[i - 1], bars[i], bars[i + 1:]
        if b[3] - a[2] >= min_size:
            lo, hi = a[2], min([b[3], *(x[3] for x in rest)])
            if hi - lo >= min_size and hi <= price and hi > out.get("below", (0, 0))[1]:
                out["below"] = (lo, hi)
        elif a[3] - b[2] >= min_size:
            lo, hi = max([b[2], *(x[2] for x in rest)]), a[3]
            if hi - lo >= min_size and lo >= price and lo < out.get("above", (float("inf"), 0))[0]:
                out["above"] = (lo, hi)
    return out


def hedging(gex: float, bars: Sequence[Sequence], price: float) -> dict[str, Any]:
    """Share of a normal day's dollar volume dealers would trade per 1% move, and whether that is enough to matter."""
    v = [b[5] or 0 for b in bars[-20:]]
    dv = price * sum(v) / len(v) if v else 0
    q = abs(gex) / dv if dv else None
    return {"share": q, "state": "none" if q is None else "small" if q < MATTERS else "calm" if gex > 0 else "hot"}


def build(sym: str, daily: Sequence[Sequence], r: Any, lv: Any = None, earnings: date | None = None) -> dict[str, Any]:  # noqa: ANN401
    """``daily`` = [day, open, high, low, close, volume] oldest first; ``r`` = avwap.read; ``lv`` = stock_levels.levels or None."""
    from trading_intel.report_pages.vwap_card import prof3m

    px, bars = float(r.close), list(daily)
    c = [float(b[4]) for b in bars]
    atr = float(r.atr or 0.02 * px)
    tol = 0.12 * atr
    opt: list[dict] = []
    if lv:
        if lv.front_move:
            opt += [item(px + lv.front_move, "Range top", 3), item(px - lv.front_move, "Range low", 3)]
        for v, n, k in ((lv.call_wall, "Call wall", 0), (lv.put_wall, "Put wall", 0), (lv.gamma_flip, "Gamma flip", 1), (lv.vanna_flip, "Vanna flip", 4)):
            if v:
                opt.append(item(v, n, k))
        top = sorted(((abs(g), k) for k, g in lv.by_strike.items() if g and abs(k - px) <= 3 * atr), reverse=True)
        if top:
            opt.append(item(top[0][1], "Most gamma", 2))
            opt += [item(k, "Big strike", 5) for g, k in top[1:4] if g >= 0.3 * top[0][0]]
        opt = [x for x in opt if abs(x["lo"] - px) <= max(5 * atr, 0.1 * px)]
    opt = sorted(sorted(merge(opt, tol), key=lambda x: (x["rank"], abs(x["lo"] - px)))[:7], key=lambda x: -x["lo"])

    span = lambda n: (min(b[3] for b in bars[-n:]), max(b[2] for b in bars[-n:]))  # noqa: E731
    n = min(WINDOWS[-1], len(bars))
    for q in WINDOWS:
        if len(bars) < q:
            continue
        a, z = span(q)
        if not opt or (opt[0]["hi"] - opt[-1]["lo"]) >= READABLE * (z - a):
            n = q
            break
    a, z = span(n)
    a, z = min([a, px, *(x["lo"] for x in opt)]), max([z, px, *(x["hi"] for x in opt)])
    pad = 0.05 * (z - a) or 0.01 * px
    lo, hi = a - pad, z + pad

    start = len(bars) - n
    sma = {m: [(_sma(c, m, len(c) - 1 - i) if i + 1 >= m else None) for i in range(start, len(c))] for m in (20, 50, 200)}
    lines = r.lines or {}
    key = min(lines, key=lambda k: abs(lines[k]["v"] - px)) if lines else None
    vw = {"v": lines[key]["v"], "day": date.fromisoformat(lines[key]["day"]), "series": lines[key]["series"][start:], "key": key} if key else None

    ch: list[dict] = []
    for m, k in ((200, 0), (50, 0), (20, 1)):
        if sma[m][-1]:
            ch.append(item(sma[m][-1], f"{m}-day", k))
    if vw:
        ch.append(item(vw["v"], "VWAP", 1))
    prof = prof3m(bars) if len(bars) >= 20 else None
    if prof and prof.get("poc"):
        ch.append(item(float(prof["poc"]), "Busiest", 2))
    fib = fib_lines([{"day": date.fromisoformat(str(b[0])[:10]), "high": b[2], "low": b[3], "close": b[4]} for b in bars])
    if fib:
        h, low = fib["hi"], fib["lo"]
        f236 = low + 0.236 * (h - low) if fib["drop"] else h - 0.236 * (h - low)
        ch += [item(v, t, 4) for v, t in sorted([*fib["lines"], (f236, "Fib 24%")], key=lambda x: abs(x[0] - px))[:2]]
    gaps = open_gaps(bars[-63:], px, 0.25 * atr)
    if "below" in gaps:
        ch += [item(gaps["below"][1], "Gap top", 2), item(gaps["below"][0], "Gap end", 2)]
    if "above" in gaps:
        ch += [item(gaps["above"][0], "Gap start", 2), item(gaps["above"][1], "Gap end", 2)]
    half = bars[-126:]
    b6, t6 = min(half, key=lambda b: b[3]), max(half, key=lambda b: b[2])
    md = lambda b: f"{date.fromisoformat(str(b[0])[:10]):%b} {int(str(b[0])[8:10])}"  # noqa: E731
    ch += [item(b6[3], f"{md(b6)} low", 3), item(t6[2], f"{md(t6)} high", 3)]
    off = [{"v": sma[m][-1], "name": f"{m}-day", "up": sma[m][-1] > hi} for m in (50, 200) if sma[m][-1] and not lo <= sma[m][-1] <= hi]
    ch = [x for x in merge(ch, tol) if lo <= x["lo"] and x["hi"] <= hi]
    ch = sorted(sorted(ch, key=lambda x: (x["rank"], abs(x["lo"] - px)))[:9], key=lambda x: -x["lo"])

    zones = agree(opt, ch, px, 0.32 * atr / px, 0.6 * atr / px)
    kind, why = trend(c, px)
    floor = next((x for x in zones if x["hi"] < px), None)
    under = floor or next((x for x in sorted([*opt, *ch], key=lambda x: -x["lo"]) if x["hi"] < px - 0.25 * atr), None)
    nxt = None
    if under:
        nxt = next((x for x in sorted([*opt, *ch], key=lambda x: -x["hi"]) if x["hi"] < under["lo"] - 0.25 * atr), None)
    return {"sym": sym, "price": px, "atr": atr, "lo": lo, "hi": hi, "bars": bars[start:], "sma": sma, "vwap": vw, "options": opt,
            "chart": ch, "off": off, "zones": zones, "trend": kind, "why": why, "floor": floor,
            "ceiling": next((x for x in reversed(zones) if x["lo"] > px), None),
            "inside": next((x for x in zones if x["lo"] <= px <= x["hi"]), None), "under": under, "next": nxt,
            "vol": bars[-63:], "hedge": hedging(lv.gex, bars, px) if lv else None, "flip": lv.gamma_flip if lv else None,
            "gex": lv.gex if lv else 0.0, "front": lv.front if lv else None, "move": lv.front_move if lv else None, "earnings": earnings,
            "window": (lv.expiries[-1] if lv.fallback else None) if lv else None}
