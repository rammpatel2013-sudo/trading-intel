"""'Is it SAFE for new buying?' (TSX / QQQ / SPY / IWM) in the standard look (2026-12-04). Data = market.safe_buy.read."""

from __future__ import annotations

from typing import Any

from trading_intel import report_style as rs
from trading_intel.market import safe_buy as sb


_SHORT = {"ema13w_above_34w": "13-wk EMA above 34-wk", "wk_macd_pos_or_rising": "Weekly MACD > 0 or rising"}


def _grid(r: dict[str, Any], part: str, rows: tuple) -> list[list[bool | None]]:
    return [[None if r["indexes"][s].get("missing") else r["indexes"][s][part].get(k) for s in sb.INDEXES]
            for k, _ in rows]


def render(r: dict[str, Any]) -> str:
    n = r["n_safe"]
    ready = sum(1 for v in r["indexes"].values() if not v.get("missing"))
    if n == 0:
        title, tone, note = "Not safe for new buying", "r", "No index passes all 9 checks. Wait."
    elif n < ready:
        title, tone, note = "Only partly safe", "a", f"{n} of {ready} indexes pass all 9 checks."
    else:
        title, tone, note = "Safe for new buying", "g", "Every index passes all 9 checks."
    tiles = [(f"{v['passed']}/9" if not v.get("missing") else "–", f"{s} checks passed")
             for s, v in r["indexes"].items()]
    hero = rs.hero(f"Safe for new buying? · close of {r['as_of']}", title, tiles, (note, tone))
    totals = ["–" if r["indexes"][s].get("missing") else f"{r['indexes'][s]['passed']}/9" for s in sb.INDEXES]
    m = r["mood"]
    mood = []
    v = m.get("vix")
    if v:
        ok = not (v["above8"] or v["above20"])
        mood.append(("▼" if ok else "▲", "g" if ok else "r", f"VIX {v['vix']:.1f} · {'calming' if ok else 'rising'}",
                     f"8-day EMA {v['ema8']:.1f}, 20-day EMA {v['ema20']:.1f}. Rising VIX = fear still building."))
    nl = m.get("new_lows")
    if nl and nl.get("lows") is not None:
        ok = nl["lows"] < 500
        mood.append(("◆", "g" if ok else "r", f"New 52-week lows: {nl['lows']}", "NYSE + Nasdaq stocks. Under 500 = "
                     "selling has eased."))
    sp = m.get("spike")
    if sp:
        txt = (f"Spike of new lows on {sp['day']} ({sp.get('peak')}); bounce {'under way' if sp['bounce'] else 'not yet'}"
               if sp["day"] else "No new-low spike in the last 10 sessions")
        mood.append(("◆", "g" if sp.get("bounce") else "n", txt, ""))
    at = m.get("atr")
    if at:
        mood.append(("▲" if at["bull"] else "▼", "g" if at["bull"] else "r",
                     f"SPX ATR model: {'BULL' if at['bull'] else 'BEAR'} since {at['since']}",
                     f"SPX {at['spx']:,.0f} vs line {at['line']:,.0f} (3 × 14-day ATR)."))
    rt = m.get("ret12m")
    if rt:
        mood.append(("▲" if rt["pct"] > 0 else "▼", "g" if rt["pct"] > 0 else "r",
                     f"SPX 12-month return {rt['pct']:+.1f}%", "Antonacci: positive = stay in stocks."))
    secs = [rs.section("Safe for new buying? (all 9 must pass)", "✓ yes · ✗ no · – no data.",
                       rs.checks([lab for _, lab in sb.SAFE_ROWS], sb.INDEXES, _grid(r, "safe", sb.SAFE_ROWS), totals)),
            rs.section("Weekly trend", "", rs.checks([_SHORT.get(k, lab) for k, lab in sb.TREND_ROWS], sb.INDEXES,
                                                     _grid(r, "trend", sb.TREND_ROWS))),
            rs.section("Mood of the market", "", rs.rows(mood))]
    foot = ("Not on this card: DANC model (rules unknown), CNN Fear & Greed (not collected), AAII. Elder bar: green = "
            "trend and momentum up, red = both down, blue = mixed. Force Index = price change × volume, 13-day. "
            "Description of the market, not a trade signal.")
    return rs.page(f"Safe for new buying {r['as_of']}", hero, secs, foot)
