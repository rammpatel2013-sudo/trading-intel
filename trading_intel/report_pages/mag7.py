"""Mag7 options (priced vs real weekly moves, 1-month IV, gamma by strike x expiry) in the standard look (2026-12-04).

Data = trading_intel.market.mag7_views (weekly_moves / iv_history / gamma_grid), as scripts/mag7_report.py reads it.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from trading_intel import report_style as rs


def render(data: dict[str, dict[str, Any]], today: date | None = None) -> str:
    from trading_intel.timeutils import eastern_today

    today = today or eastern_today()
    last = {s: d["weekly"][-1] for s, d in data.items() if d.get("weekly")}
    cheap = [s for s, w in last.items() if w["realized_pct"] > w["implied_pct"]]
    wk = max((w["week_of"] for w in last.values()), default="")
    ivs = {s: d["iv"]["points"][-1]["iv"] for s, d in data.items() if (d.get("iv") or {}).get("found")
           and d["iv"]["points"]}
    hi_iv = max(ivs, key=ivs.get) if ivs else None
    title = (f"Options were cheap for {len(cheap)} of {len(last)} last week" if len(cheap) * 2 >= len(last)
             else f"Options were rich for {len(last) - len(cheap)} of {len(last)} last week")
    ratios = [w["realized_pct"] / w["implied_pct"] for w in last.values() if w["implied_pct"]]
    tiles = [(f"{len(cheap)} / {len(last)}", "moved more than priced"),
             (f"{sum(ratios) / len(ratios):.2f}×" if ratios else "–", "avg move ÷ priced"),
             (hi_iv or "–", f"highest 1M IV · {ivs[hi_iv]:.0f}%" if hi_iv else "highest 1M IV"),
             (wk[5:].replace("-", "/") if wk else "–", "week of")]
    hero = rs.hero(f"Mag7 options · {today:%a %m/%d}", title, tiles,
                   ("Cheap = the stock moved more than the straddle priced: owning options paid.", "n"))
    bars = [(s, w["realized_pct"] / w["implied_pct"] if w["implied_pct"] else None,
             "g" if w["realized_pct"] > w["implied_pct"] else "r",
             f"moved {w['realized_pct']:.1f}% vs {w['implied_pct']:.1f}%")
            for s, w in sorted(last.items(), key=lambda kv: -(kv[1]["realized_pct"] / (kv[1]["implied_pct"] or 1)))]
    secs = [rs.section("Last week: moved vs priced", "Bar = real move ÷ priced move; dashed line = 1 (fair).",
                       rs.hbars(bars, ref=1.0, ref_label="fair", lab_w=50))]
    hist = rs.minis(rs.mini(s, [w["realized_pct"] / w["implied_pct"] if w["implied_pct"] else None
                                for w in d["weekly"][-12:]], "b", f"{ratios_last:.2f}×",
                            xs=[d["weekly"][-12:][0]["week_of"][5:], d["weekly"][-1]["week_of"][5:]])
                    for s, d in data.items() if d.get("weekly")
                    for ratios_last in [d["weekly"][-1]["realized_pct"] / (d["weekly"][-1]["implied_pct"] or 1)])
    secs.append(rs.section("Move ÷ priced, last 12 weeks", "Above 1 = options were cheap that week.", hist))
    tr = [(s, [p["iv"] for p in d["iv"]["points"][-60:]], f"{d['iv']['points'][-1]['iv']:.1f}%",
           "a" if any(e >= d["iv"]["points"][-1]["date"] for e in d["iv"].get("earnings") or []) else "b")
          for s, d in data.items() if (d.get("iv") or {}).get("found") and d["iv"]["points"]]
    secs.append(rs.section("1-month ATM IV, last 60 sessions", "Amber value = earnings still ahead in the window.",
                           rs.trend_rows(tr)))
    folds = []
    for s, d in data.items():
        g = d.get("gamma") or {}
        if not g.get("found"):
            continue
        ks, ex, grid = g["strikes"], g["expiries"], g["grid"]
        rows = list(range(len(ks)))[::-1]
        step = max(1, len(ks) // 14)
        keep = rows[::step]
        folds.append(rs.details(f"{s} gamma by strike × expiry", rs.heat(
            [f"{ks[i]:g}" for i in keep], [e[5:].replace("-", "/") for e in ex],
            [[grid[i][j] for j in range(len(ex))] for i in keep], fmt="{:+.1f}", mode="change")))
    secs.append(rs.section("Dealer gamma maps", "Green +, coral − (naive book). Tap a name.", "".join(folds)))
    foot = ("Priced weekly move = 0.8 × IV × √(days/365) (straddle rule of thumb). Descriptor, not a signal.")
    return rs.page(f"Mag7 options {today}", hero, secs, foot)
