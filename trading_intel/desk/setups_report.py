"""AI setup scan - phone page (2026-12-03). One column, picture first, inline SVG (no chart libs)."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape
from typing import Any

def _f(x: float | None, d: int = 2) -> str:
    return "-" if x is None else f"{x:,.{d}f}"


def _setup_rows(rows: list[Mapping[str, Any]]) -> str:
    from trading_intel import report_style as rs

    out = []
    for r in rows:
        e = r["eval"]
        out.append(f'<div class="card"><b>{escape(r["symbol"])}</b> <span class="cap">{escape(r["segment"])} · '
                   f'${_f(e["close"])}</span><div>{rs.chips((s_, "g") for s_ in e["support"])}</div>'
                   f'<div class="cap" style="margin:4px 0 0">{e["off_high"]:.1f}% off 10-day high · 4H RSI '
                   f'{_f(e["rsi4h"], 0)} · dark {_f(r["w1"])} ({_f(r["base"])}× own) · options {_f(r["bull"], 0)}% bull'
                   '</div><div style="font-weight:700">Next: grade_trade a call spread or put sale + call spread.</div>'
                   '</div>')
    return "".join(out)


def _watch_bars(rows: list[Mapping[str, Any]]) -> str:
    from trading_intel import report_style as rs

    items = [(str(r["symbol"]), abs(r["eval"]["zone"]["dist"]), "a",
              f'{r["eval"]["zone"]["dist"]:.1f}% to {r["eval"]["zone"]["type"]} ${_f(r["eval"]["zone"]["lo"])}–'
              f'{_f(r["eval"]["zone"]["hi"])} · 50d {"↑" if (r["eval"].get("sma50_slope") or 0) > 0 else "↓"}')
             for r in rows]
    return rs.hbars(items, lab_w=50)


def build_html(p: Mapping[str, Any]) -> str:
    """2026-12-04: the standard report look (trading_intel/report_style.py)."""
    from trading_intel import report_style as rs

    setups, watch, out = p["setups"], p["watch"], p["out"]
    n_short = len(setups) + len(watch) + len(p.get("no_zone") or [])
    head = (f"{len(setups)} setup{'s' if len(setups) != 1 else ''} today" if setups else "No setup today")
    tiles = [(str(n_short), "pass dark + options + own base"), (str(len(setups)), "pulled back into support")]
    tiles += [(w["symbol"], f'{"closest" if i == 0 else "next"}: {w["eval"]["zone"]["dist"]:.1f}% to zone')
              for i, w in enumerate(watch[:2])]
    hero = rs.hero(f"AI complex setup scan · data through {p['day']} close", f"{head}. {len(watch)} on watch.", tiles)
    secs = []
    if setups:
        secs.append(rs.section("Setups", "All four checks pass.", _setup_rows(setups)))
    if watch:
        secs.append(rs.section("Watch: drop needed to reach the buy zone", "Shorter bar = closer. Zone = support a "
                               "pullback must reach.", _watch_bars(watch)))
    if out:
        secs.append(rs.section("Out today", "", rs.rows(("•", "n", str(o["symbol"]), str(o["why"])) for o in out)))
    foot = ("Rule v1 (frozen 2026-12-03): shortlist = dark 1W>1, 2W>1, rising, own base ≥1.2×, options >50% bull on "
            "≥1,000 contracts. Setup = ≥4% off 10-day high + 4H RSI ≤45, at VWAP / Fib 38–62 / put wall, day gain <5%. "
            "No back-test yet - every setup and watch name is paper-tracked. Research only.")
    return rs.page(f"AI setups {p['day']}", hero, secs, foot)
