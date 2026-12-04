"""Gap intel (created 2026-11-28, build-queue 0o; from the Rhodie House "Gap Intelligence" / #morning-gaps).

Morning list of the names gapping before the open, with context:
* gap % = last extended-hours price (prior close -> 09:30 window, bars_1m source cvforge_mas) vs the prior close
* gap / ATR14 (equity_bars) - how big the gap is for THIS name; |x| >= 1 = big
* pre-market volume as % of the 20-day average daily volume
* the name's option tape on the prior session (tas_daily_flow: signed $ delta, call share) - who was positioned
* nearest wall (compass_daily call_wall / put_wall of the prior session) and whether the gap runs into / past it
* earnings: reported after the prior close (AMC) or before today's open (BMO) - earnings_events
* theme basket the name belongs to (trading_intel.themes)

Universe (``universe()``): theme names + earnings names + the most active names on the option tape over the last
5 sessions, capped at ``GAP_MAX`` (one CVForge call per name). Descriptor only (rule 4). Nothing derived is stored;
the job banks the raw minute bars (owner table bars_1m) and this module reads them.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from trading_intel.flow.rarity import INDEX_ROOTS
from trading_intel.market import overnight as ov
from trading_intel.themes import BASKETS, all_names

GAP_MAX = 150
TAPE_TOP = 100
BIG_ATR = 1.0


def _d(x) -> date:  # noqa: ANN001
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def atr(highs: list[float], lows: list[float], closes: list[float], n: int = 14) -> float | None:
    """Wilder-free simple ATR over the last n true ranges (oldest -> newest lists)."""
    if len(closes) < n + 1:
        return None
    trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
           for i in range(len(closes) - n, len(closes))]
    return sum(trs) / n


def theme_of() -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for name, m in BASKETS.items():
        for s in m:
            out[s].append(name)
    return out


def wall_read(last: float, prior: float, call_wall: float | None, put_wall: float | None) -> str | None:
    """Plain words for where the gap sits against the prior session's walls."""
    if last >= prior and call_wall:
        if last >= call_wall > prior:
            return f"gapped through call wall {call_wall:g}"
        if call_wall > last:
            return f"call wall {call_wall:g} is {100 * (call_wall / last - 1):.1f}% above"
    if last < prior and put_wall:
        if last <= put_wall < prior:
            return f"gapped through put wall {put_wall:g}"
        if put_wall < last:
            return f"put wall {put_wall:g} is {100 * (1 - put_wall / last):.1f}% below"
    return None


def row(sym: str, prior: float, last: float, pm_vol: float, atr14: float | None, adv20: float | None,
        flow: dict | None, walls: tuple[float | None, float | None], earn: str | None, themes: list[str]) -> dict:
    gap = 100 * (last / prior - 1)
    r = {"symbol": sym, "prior_close": round(prior, 2), "last": round(last, 2), "gap_pct": round(gap, 2),
         "gap_atr": round((last - prior) / atr14, 2) if atr14 else None,
         "pm_volume": int(pm_vol), "pm_vol_pct_adv": round(100 * pm_vol / adv20, 1) if adv20 else None,
         "earnings": earn, "themes": themes,
         "tape_net_delta": round(flow["net"]) if flow else None,
         "tape_call_share": flow.get("call_share") if flow else None,
         "wall": wall_read(last, prior, *walls)}
    r["big"] = r["gap_atr"] is not None and abs(r["gap_atr"]) >= BIG_ATR
    # does the prior day's tape lean the same way as the gap?
    if flow and flow.get("net"):
        r["tape_agrees"] = (flow["net"] > 0) == (gap > 0)
    else:
        r["tape_agrees"] = None
    return r


# ---------------------------------------------------------------- DB
TAPE_SQL = text("""
SELECT root, sum(total_notional) AS usd FROM tas_daily_flow
 WHERE trade_date <= :d AND trade_date > :d0 GROUP BY root ORDER BY usd DESC LIMIT :n""")

EARN_SQL = text("""
SELECT symbol, date, time FROM earnings_events
 WHERE (date = :prev AND (time = 'AMC' OR time IS NULL)) OR (date = :d AND (time = 'BMO' OR time IS NULL))""")


def universe(session: Session, day: date, cap: int = GAP_MAX) -> list[str]:
    """Theme names + earnings names + top tape names (5 sessions before ``day``), deduped, capped."""
    prev = ov.prev_session(day)
    out: list[str] = []

    def add(s: str) -> None:
        if s and s not in out and s not in INDEX_ROOTS:
            out.append(s)

    try:
        for s, _d0, _t in session.execute(EARN_SQL, {"prev": prev, "d": day}):
            add(s)
    except Exception:
        session.rollback()
    for s in all_names():
        add(s)
    try:
        for s, _u in session.execute(TAPE_SQL, {"d": prev, "d0": prev - timedelta(days=8), "n": TAPE_TOP + 20}):
            add(s)
    except Exception:
        session.rollback()
    return out[:cap]


BARS_SQL = text("""
SELECT symbol, date, high, low, close, volume FROM equity_bars
 WHERE symbol IN :syms AND date < :d AND date > :d0 ORDER BY date""").bindparams(bindparam("syms", expanding=True))

PM_SQL = text("""
SELECT symbol, ts, close, volume FROM bars_1m
 WHERE symbol IN :syms AND source IN (:src, 'schwab_quote') AND ts >= :lo AND ts < :hi ORDER BY ts""").bindparams(
    bindparam("syms", expanding=True))
# 2026-12-03: CVForge /mas minute bars had no same-day pre-market for single stocks (09:20 page showed the prior
# night's 19:59 prices). gap_intel now stores one Schwab pre-market quote per name with no bar today
# (source 'schwab_quote', ts = quote minute); the gap uses whichever is newest.

FLOW_SQL = text("""
SELECT root, net_dollar_delta, call_notional, total_notional FROM tas_daily_flow
 WHERE root IN :syms AND trade_date = :d""").bindparams(bindparam("syms", expanding=True))

WALL_SQL = text("""
SELECT symbol, call_wall, put_wall FROM compass_daily WHERE symbol IN :syms AND date = :d""").bindparams(
    bindparam("syms", expanding=True))


def gaps(session: Session, day: date, symbols: list[str] | None = None, *, min_gap: float = 1.0,
         top: int = 40) -> dict:
    """Gap list for ``day`` from stored bars. ``min_gap`` = |gap %| floor (big-ATR gaps always kept)."""
    syms = symbols or universe(session, day)
    prev = ov.prev_session(day)
    lo, hi = ov.window(day)
    daily: dict[str, list] = defaultdict(list)
    for s, d, h, lw, c, v in session.execute(BARS_SQL, {"syms": syms, "d": day, "d0": day - timedelta(days=45)}):
        if c:
            daily[s].append((_d(d), h or c, lw or c, c, v or 0))
    pm: dict[str, list] = defaultdict(list)
    for s, _ts, c, v in session.execute(PM_SQL, {"syms": syms, "src": ov.SOURCE, "lo": lo, "hi": hi}):
        if c:
            pm[s].append((float(c), float(v or 0)))
    flow = {}
    for r, net, call, tot in session.execute(FLOW_SQL, {"syms": syms, "d": prev}):
        flow[r] = {"net": float(net or 0), "call_share": round(100 * float(call or 0) / float(tot), 0) if tot else None}
    walls: dict[str, tuple] = {}
    try:
        for s, cw, pw in session.execute(WALL_SQL, {"syms": syms, "d": prev}):
            walls[s] = (cw, pw)
    except Exception:
        session.rollback()
    earn: dict[str, str] = {}
    try:
        for s, d, _t in session.execute(EARN_SQL, {"prev": prev, "d": day}):
            earn[s] = ("after close " + prev.isoformat()) if _d(d) == prev else "before open"
    except Exception:
        session.rollback()
    th = theme_of()
    rows, no_pm = [], []
    for s in syms:
        bars = [b for b in daily.get(s, []) if b[0] <= prev]
        if not bars or bars[-1][0] != prev:
            continue
        if not pm.get(s):
            no_pm.append(s)
            continue
        hs, ls, cs, vs = [b[1] for b in bars], [b[2] for b in bars], [b[3] for b in bars], [b[4] for b in bars]
        adv = sum(vs[-20:]) / min(20, len(vs)) if vs else None
        rows.append(row(s, cs[-1], pm[s][-1][0], sum(v for _, v in pm[s]), atr(hs, ls, cs), adv, flow.get(s),
                        walls.get(s, (None, None)), earn.get(s), th.get(s, [])))
    keep = [r for r in rows if abs(r["gap_pct"]) >= min_gap or r["big"]]
    keep.sort(key=lambda r: -abs(r["gap_atr"] if r["gap_atr"] is not None else r["gap_pct"] / 2))
    return {"day": day.isoformat(), "prior_session": prev.isoformat(), "asof": _asof(session, syms, lo, hi),
            "scanned": len(syms), "priced": len(rows), "no_premarket": len(no_pm),
            "up": [r for r in keep if r["gap_pct"] > 0][:top], "down": [r for r in keep if r["gap_pct"] < 0][:top]}


def _asof(session: Session, syms: list[str], lo: datetime, hi: datetime) -> str | None:
    try:
        x = session.execute(text("SELECT max(ts) FROM bars_1m WHERE source IN (:src, 'schwab_quote') "
                                 "AND ts >= :lo AND ts < :hi"),
                            {"src": ov.SOURCE, "lo": lo, "hi": hi}).scalar()
    except Exception:
        session.rollback()
        return None
    return None if x is None else str(x)[:16]
