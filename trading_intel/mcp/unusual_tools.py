"""unusual_tools.py - created 2026-12-05. MCP tool get_unusual_contracts: the history of MOD-like flow.

    get_unusual_contracts   flagged single-stock contracts for one session (default: the newest) or a whole window,
                            filtered by size, times open interest, share of the name's normal day, premium, calls /
                            puts, a name, or BUILD only. Reads tas_unusual_contract (written live by tas_capture_job,
                            rule v1 in trading_intel/flow/unusual_contracts.py) and fills the next-day OI check when
                            the next chain-bank close has landed.
[stated] Mithil 12/05: "just history that i can call using mcp". Descriptor, not a signal (rule 4).
2026-12-07: date_from / date_to (any range back to 2026-06-18 - history rows from the end-of-day chain, source
"eod_chain"; live rows "convex_tape") and stock_history=True (every session a stock had flags, with what followed).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select

from trading_intel.flow import unusual_context as C
from trading_intel.flow import unusual_contracts as U
from trading_intel.memory.models import TasUnusualContract


def _num(v: Any) -> Any:  # noqa: ANN401
    return round(v, 2) if isinstance(v, float) else v


def unusual(session: Any, *, day: str | None = None, days: int = 1, symbol: str | None = None,  # noqa: ANN401
            min_lots: int = 0, min_x_oi: float = 0.0, min_pct_name: float = 0.0, min_premium: float = 0.0,
            cp: str | None = None, build_only: bool = False, min_dte: int = 0, min_otm_pct: float | None = None,
            min_peak_pct: float = 0.0, min_informed: int = 0, min_confluence: int = 0,
            limit: int = 100, date_from: str | None = None, date_to: str | None = None,
            stock_history: bool = False, picks_only: bool = False) -> dict[str, Any]:
    if stock_history:
        return _stock_history(session, symbol, date_from, date_to, limit)
    end = session.execute(select(TasUnusualContract.trade_date).order_by(
        TasUnusualContract.trade_date.desc()).limit(1)).scalar()
    if day:
        end = date.fromisoformat(day)
    if end is None:
        return {"found": False, "note": "no flagged contracts stored yet (collection started 2026-12-07)"}
    q = select(TasUnusualContract.trade_date).where(TasUnusualContract.trade_date <= end)
    if date_from or date_to:
        lo = date.fromisoformat(date_from) if date_from else date(2026, 6, 18)
        hi = date.fromisoformat(date_to) if date_to else end
        q = select(TasUnusualContract.trade_date).where(TasUnusualContract.trade_date >= lo,
                                                        TasUnusualContract.trade_date <= hi)
        days = 400
    if symbol:
        q = q.where(TasUnusualContract.symbol == symbol.upper())
    sessions = [d for (d,) in session.execute(q.distinct().order_by(TasUnusualContract.trade_date.desc())
                                              .limit(max(1, int(days)))).all()]
    for d in sessions:                       # next-day OI check, if the next close has landed
        try:
            U.fill_next_oi(session, d)
        except Exception:  # noqa: BLE001 - reading must not fail on the fill
            session.rollback()
    rows = []
    for d in sessions:
        day_all = U.day_rows(session, d)
        C.mark_picks(day_all)
        for r in day_all:
            if picks_only and not r.get("pick"):
                continue
            if symbol and r["symbol"] != symbol.upper():
                continue
            if cp and r["cp"] != cp.upper()[:1]:
                continue
            if build_only and not r["build"]:
                continue
            if (r["lots"] or 0) < min_lots or (r["x_oi"] or 0) < min_x_oi or (r["premium_usd"] or 0) < min_premium:
                continue
            if min_pct_name and (r["pct_name"] is None or r["pct_name"] < min_pct_name):
                continue
            if (r["dte"] or 0) < min_dte:
                continue
            if min_otm_pct is not None and (r["otm_pct"] is None or r["otm_pct"] < min_otm_pct):
                continue
            if min_peak_pct and (100.0 * (r["peak_min_lots"] or 0) / max(r["lots"] or 1, 1)) < min_peak_pct:
                continue
            if (r.get("informed") or 0) < min_informed or (r.get("confluence") or 0) < min_confluence:
                continue
            rows.append({k: _num(v) for k, v in r.items() if k not in ("ingested_at", "rule", "ctx_at")})
    rows.sort(key=lambda d: (not d.get("pick"), -(d.get("informed") or 0), not d.get("build"), -(d.get("x_oi") or 0)))
    rows = rows[:max(1, int(limit))]
    return {"found": bool(rows), "sessions": [d.isoformat() for d in sessions], "count": len(rows),
            "rule": f"{U.RULE}: >= {U.MIN_LOTS} lots, >= {U.X_OI:g}x open interest before the day, >= "
                    f"{U.NAME_SHARE * 100:g}% of the name's normal day (no normal day on file: >= {U.NO_BASE_LOTS} lots)",
            "columns": "lots = contracts that day from every print; buy/sell_lots = at the ask / at the bid; oi_prev = "
                       "open interest before the day; x_oi = lots / oi_prev; pct_name = lots as % of the name's 20-day "
                       "average option contracts; otm_pct = % out of the money; peak_min_lots / peak_min_prints / peak_min_ts = "
                       "the busiest single minute (lots, trades, time) - many clips in one minute = an order worked "
                       "in pieces; build = flagged the session before or the line traded >= its OI on an earlier day; "
                       "informed (0-8) + informed_tags = MOD-like pattern (otm, bought, single-leg, no earnings near, "
                       "calm stock, worked / repeated, 7-150 days, big for the stock) - a pattern, not proof; "
                       "pick = v2 short list (one per stock per session: >= 5x OI, >= 15% OTM, 30-150 days, >= $250k, "
                       "big for the stock, no earnings near, mostly bought on live rows) - a short list, not a signal; "
                       "confluence (0-5) = flow + trend (trend / trend_ok, ext_atr) + market gate + a gamma / vanna "
                       "level between price and strike + not stretched; invalid_px = 20-day low (calls) / high (puts); "
                       "next_earn (earn_est = estimated); move_1d / move_5d = what the stock did next; "
                       "oi_next / oi_read = next session's open interest (opened / closed / mixed); source convex_tape = live "
                       "count of every print, eod_chain = history from the end-of-day chain (premium = volume x closing "
                       "mid; no busiest minute / trades / spread legs; bought-sold only from prints >= $25k since 9/22)",
            "rows": rows}


def _stock_history(session: Any, symbol: str | None, date_from: str | None, date_to: str | None,  # noqa: ANN401
                   limit: int) -> dict[str, Any]:
    """Every session ``symbol`` had flagged contracts: count, MOD-like count, the biggest line, what followed."""
    if not symbol:
        return {"found": False, "note": "stock_history needs symbol"}
    q = select(TasUnusualContract).where(TasUnusualContract.symbol == symbol.upper())
    if date_from:
        q = q.where(TasUnusualContract.trade_date >= date.fromisoformat(date_from))
    if date_to:
        q = q.where(TasUnusualContract.trade_date <= date.fromisoformat(date_to))
    by: dict[date, list] = {}
    for r in session.execute(q).scalars():
        by.setdefault(r.trade_date, []).append(r)
    out = []
    for d in sorted(by, reverse=True)[:max(1, int(limit))]:
        rs = by[d]
        top = max(rs, key=lambda r: (r.informed or 0, r.premium_usd or 0))
        cols = TasUnusualContract.__table__.c.keys()
        pick = any(C.pick_ok({k: getattr(r, k) for k in cols}) for r in rs)
        out.append({"date": d.isoformat(), "flags": len(rs), "modlike": sum(1 for r in rs if (r.informed or 0) >= 6), "pick": pick,
                    "calls": sum(1 for r in rs if r.cp == "C"), "puts": sum(1 for r in rs if r.cp == "P"),
                    "premium_usd": round(sum(r.premium_usd or 0 for r in rs)),
                    "top": f"{top.expiry.isoformat()} {top.strike:g}{top.cp} {top.lots} lots, {top.x_oi}x OI, "
                           f"MOD-like {top.informed}", "source": top.source,
                    "close": top.close_day, "move_1d": top.move_1d, "move_5d": top.move_5d})
    return {"found": bool(out), "symbol": symbol.upper(), "sessions": len(by), "rows": out}


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401, ARG001
    """Wire get_unusual_contracts into the MCP server (called from server.py)."""

    @mcp.tool()
    def get_unusual_contracts(day: str | None = None, days: int = 1, symbol: str | None = None,
                              min_lots: int = 0, min_x_oi: float = 0.0, min_pct_name: float = 0.0,
                              min_premium: float = 0.0, cp: str | None = None, build_only: bool = False,
                              min_dte: int = 0, min_otm_pct: float | None = None, min_peak_pct: float = 0.0,
                              min_informed: int = 0, min_confluence: int = 0, limit: int = 100,
                              date_from: str | None = None, date_to: str | None = None,
                              stock_history: bool = False, picks_only: bool = False) -> dict[str, Any]:
        """MOD-like unusual single-stock option contracts caught from EVERY tape print (not only $25k prints).
        Rule v1: >= 100 lots, >= 3x the open interest before the day, >= 5% of the name's normal day. ``day``
        YYYY-MM-DD (default newest session) and ``days`` sessions back; filters: symbol, min_lots, min_x_oi,
        min_pct_name (%), min_premium ($), cp 'C'/'P', build_only (flagged on the session before too), min_dte,
        min_otm_pct (% out of the money), min_peak_pct (share of the day's lots in its busiest minute), min_informed
        (MOD-like pattern score 0-8; 6+ = the pattern seen before deal news), min_confluence (0-5). Rows come sorted
        by the MOD-like score. Each row also carries trend, levels, earnings, and what the stock did next. Each row has
        lots, bought / sold lots, premium, open interest before and the next day (opened / closed), % of the name's
        normal day, % out of the money, days to expiry and the time it was flagged. ``date_from`` / ``date_to``
        (YYYY-MM-DD) = any range back to 2026-06-18 (history rows, source eod_chain, from the end-of-day chain).
        ``stock_history=True`` with ``symbol`` = every session that stock had flags (count, MOD-like count, top line,
        move 1 / 5 days after). ``picks_only=True`` = only the v2 PICKS (about 7 a live day: the biggest line
        per stock that is >= 5x OI, >= 15% out of the money, 30-150 days, >= $250k premium, big for the stock, no
        earnings near, mostly bought). Rows sort picks first. Descriptor, not a signal."""
        with session_factory() as s:
            return unusual(s, day=day, days=days, symbol=symbol, min_lots=min_lots, min_x_oi=min_x_oi,
                           min_pct_name=min_pct_name, min_premium=min_premium, cp=cp, build_only=build_only,
                           min_dte=min_dte, min_otm_pct=min_otm_pct, min_peak_pct=min_peak_pct,
                           min_informed=min_informed, min_confluence=min_confluence, limit=limit,
                           date_from=date_from, date_to=date_to, stock_history=stock_history,
                           picks_only=picks_only)
