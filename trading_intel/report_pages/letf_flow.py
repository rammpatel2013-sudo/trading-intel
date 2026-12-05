"""Leveraged ETF flows in the standard look (2026-12-04). Data = scripts/letf_flow_report.summarize."""

from __future__ import annotations

from typing import Any

from trading_intel import report_style as rs


def _m(v: float) -> str:
    return f"{'+' if v >= 0 else '−'}\u2060${rs.big(abs(v))}"


def render(sm: dict[str, Any]) -> str:
    rows = sm.get("days") or []
    if not rows:
        return rs.page("LETF flows", rs.hero(f"Leveraged ETF flows · {sm.get('as_of')}",
                                             "No share-count data in the last 45 days", ()),
                       [rs.section("Check", "", '<div class="card">letf_shares_snapshots has no rows for the window - '
                                                'the LETF snapshot task may not be collecting.</div>')])
    d, bull, bear = rows[-1]
    lean = bull - bear
    title = f"Leveraged crowd leaning {'bull' if lean > 0 else 'bear'}"
    tiles = [(_m(bull), "into bull funds"), (_m(bear), "into bear funds"), (_m(lean), "bull minus bear"),
             (str(len(rows)), "days shown")]
    hero = rs.hero(f"Leveraged ETF flows · {d}", title, tiles,
                   ("Net creations: money put into (+) or taken out of (−) the funds", "g" if lean > 0 else "r"))
    xs = [x[0][5:].replace("-", "/") for x in rows]
    secs = [rs.section("Net creations by day", "Green = bull funds, coral = bear / inverse funds. $ millions.",
                       rs.lines([("bull funds", "g", [x[1] / 1e6 for x in rows]),
                                 ("bear funds", "r", [x[2] / 1e6 for x in rows])], xs, fmt="{:,.0f}", zero=True))]
    reb = list((sm.get("rebalance") or {}).items())[:8]
    if reb:
        secs.append(rs.section("Forced rebalance at the close", "Funds must trade this near 16:00 to reset leverage: "
                               "buy after up days, sell after down days.",
                               rs.hbars([(k, abs(v), "g" if v > 0 else "r", f"{'buy' if v > 0 else 'sell'} "
                                          f"${rs.big(abs(v))}") for k, v in reb], lab_w=50)))
    return rs.page(f"LETF flows {d}", hero, secs, "From letf_shares_snapshots. Descriptor, not a signal.")
