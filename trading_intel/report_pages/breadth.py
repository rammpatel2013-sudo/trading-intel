"""Market breadth in the standard look (2026-12-04). Data = the breadth_snapshots rows scripts/breadth_report reads."""

from __future__ import annotations

import datetime as dt
from typing import Any

from trading_intel import report_style as rs


def render(data: dict[str, Any]) -> str:
    rows, small = data["rows"], data.get("small") or {}
    if not rows:
        return rs.page("Market breadth", rs.hero("Market breadth", "No breadth rows banked", ()), [])
    xs = [dt.date.fromisoformat(str(r[0])).strftime("%m/%d") for r in rows]

    def col(i: int) -> list[float | None]:
        return [float(r[i]) if r[i] is not None else None for r in rows]

    last = rows[-1]
    p50, p200 = last[7], last[8]
    div = str(last[11] or "none")
    a50 = col(7)
    trend = (a50[-1] or 0) - (a50[-6] or 0) if len(a50) > 5 else 0
    if div not in ("none", "None", ""):
        title, tone = f"Breadth divergence: {div.replace('_', ' ')}", "a"
    elif (p50 or 0) >= 60:
        title, tone = f"Broad participation: {p50}% above the 50-day", "g"
    elif (p50 or 0) <= 40:
        title, tone = f"Narrow market: only {p50}% above the 50-day", "r"
    else:
        title, tone = f"Mixed participation: {p50}% above the 50-day", "n"
    tiles = [(f"{float(last[4]):,.0f}", "A-D line"), (f"{p50}%", f"above 50-day · {trend:+.0f} in 5d"),
             (f"{p200}%", "above 200-day"), (f"{last[5]} / {last[6]}", "new highs / lows")]
    hero = rs.hero(f"Market breadth · S&P 500 · {rows[0][0]} → {rows[-1][0]}", title, tiles,
                   (f"McClellan {rs.num(col(9)[-1], 0, True)} · divergence: {div}", tone))
    secs = [rs.section("Advance / decline line", "Cumulative net advancers, S&P 500. Grey = SPX.",
                       rs.lines([("A-D line", "b", col(4))], xs, fmt="{:,.0f}", right=("SPX", "m", col(10))))]
    if small:
        secs.append(rs.section("Small caps (S&P 600) A-D line", "Norseman's first rail to roll over.",
                               rs.lines([("S&P 600 A-D", "a", [(float(small[r[0]]) if small.get(r[0]) is not None
                                                               else None) for r in rows])], xs, fmt="{:,.0f}")))
    secs += [rs.section("Participation", "Share of names above their moving average.",
                        rs.lines([("% > 50-day", "a", col(7)), ("% > 200-day", "p", col(8))], xs, fmt="{:.0f}")),
             rs.section("New highs vs new lows", "52-week, daily count.",
                        rs.lines([("new highs", "g", col(5)), ("new lows", "r", col(6))], xs, fmt="{:.0f}")),
             rs.section("McClellan oscillator", "Breadth momentum; dashed = zero.",
                        rs.lines([("McClellan", "b", col(9))], xs, fmt="{:.0f}", zero=True))]
    foot = ("Trading sessions only (weekend rows are not banked). FMP S&P 500 constituents. Descriptor, not a signal.")
    return rs.page(f"Market breadth {rows[-1][0]}", hero, secs, foot)
