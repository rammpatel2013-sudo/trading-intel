"""SPX GEX-transition ("quiet unwind") in the standard look (2026-12-04). Data = market.gex_transition.compute."""

from __future__ import annotations

from typing import Any

from trading_intel import report_style as rs
from trading_intel.market.gex_transition import (
    STATE_CONFIRMED,
    STATE_DROP,
    STATE_QUIET,
    STATE_REBUILD,
)

_WINDOW = 14
_META = {STATE_QUIET: ("Quiet unwind firing", "r"), STATE_CONFIRMED: ("GEX drop, vol confirming", "a"),
         STATE_DROP: ("GEX drop, vol unclear", "a"), STATE_REBUILD: ("Gamma rebuilding", "g")}
_SHORT = {STATE_QUIET: "quiet", STATE_CONFIRMED: "confirmed", STATE_DROP: "drop", STATE_REBUILD: "rebuild"}


def render(res: Any) -> str:
    rows = [r for r in res.rows if r.net_gex is not None]
    win = rows[-_WINDOW:]
    cur = res.latest
    if cur is None:
        return rs.page("SPX GEX transition", rs.hero("SPX GEX transition", "No data yet", ()), [])
    title, tone = _META.get(cur.state, ("Nothing firing", "n"))
    over = (f"{(cur.spot / cur.flip - 1) * 100:+.1f}% vs flip" if cur.spot and cur.flip else "")
    tiles = [(rs.num(cur.net_gex), "net GEX (dealer gamma)"),
             (f"{rs.num(cur.d_gex_z, 1, True)}σ", "GEX change vs normal"),
             (f"{rs.num(cur.atm_iv, 1)}%", "ATM IV 1M"), (f"{rs.num(cur.d_iv_pt, 1, True)}", "IV change (pts)")]
    line = {STATE_QUIET: "Gamma fell fast while IV stayed pinned: support left before anyone bought protection.",
            STATE_CONFIRMED: "Gamma fell fast and vol rose: fear is priced, closer to the base rate.",
            STATE_DROP: "Gamma fell fast; vol move unclear.",
            STATE_REBUILD: "Gamma jumped back: hedging support rebuilding."}.get(
        cur.state, "GEX about flat and IV steady. Watch for GEX ≤ −1.5σ while IV moves ≤ 0.5 pt.")
    hero = rs.hero(f"SPX GEX transition · {cur.date.isoformat()} close · spot {rs.num(cur.spot)} {over}",
                   title, tiles, (line, tone))
    xs = [r.date.strftime("%m/%d") for r in win]
    strip = rs.chips((f"{r.date.strftime('%m/%d')} {_SHORT.get(r.state, '·')}",
                      _META.get(r.state, ("", "n"))[1]) for r in win[-10:])
    secs = [rs.section("Net GEX and ATM IV", "Fires only when the gamma line drops hard while the IV line stays flat.",
                       rs.lines([("net GEX", "b", [r.net_gex for r in win])], xs, fmt="{:,.0f}", zero=True)
                       + rs.lines([("ATM IV 1M %", "a", [r.atm_iv for r in win])], xs, fmt="{:.1f}", h=100)),
            rs.section("State, last 10 sessions", "", strip),
            rs.section("The rule", "", rs.rows([
                ("▼", "r", "Quiet unwind", "GEX ≤ −1.5σ and |IV change| ≤ 0.5 pt → lean bearish / de-risk"),
                ("◆", "a", "Confirmed", "GEX ≤ −1.5σ and IV ≥ +1 pt → base rate"),
                ("▲", "g", "Rebuild", "GEX ≥ +1.5σ")])
                + rs.details("How today is computed", rs.kv([
                    ("Net GEX", f"<b>{rs.num(cur.net_gex)}</b> gamma_history"),
                    ("GEX z", f"<b>{rs.num(cur.d_gex_z, 2, True)}σ</b> vs n={res.n_changes}, μ={rs.num(res.mu)}, "
                              f"σ={rs.num(res.sigma)}"),
                    ("ATM IV", f"<b>{rs.num(cur.atm_iv, 1)}%</b> iv_tenor 30d (clean end of day)"),
                    ("Flip", f"<b>{rs.num(cur.flip)}</b>")])))]
    foot = ("Sources: get_gamma_history(SPX) + get_iv_tenor(SPX, 30d). Forward behaviour taken from the external "
            "backtest, not recomputed. Descriptor, not a signal.")
    return rs.page(f"SPX GEX transition {cur.date}", hero, secs, foot)
