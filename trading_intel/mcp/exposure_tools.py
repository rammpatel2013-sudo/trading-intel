"""MCP readers for Ship 2 #88 — Exposure Board tab.

Three tools powering the 6-panel exposure board:

    get_exposure_by_strike  — Net DEX + GEX by strike, call/put split
    get_vol_drift           — Intraday realized vol vs 0DTE ATM IV
    get_net_premium_drift   — Cumulative call $ vs put $ flow (tas_daily_flow, root family)

All read from banked NAS data. READ-ONLY, no Convex calls, descriptor only
(FlashAlpha rule 4). No cloud LLM calls (CLAUDE.md rule 7).

Wire in server.py:
    from trading_intel.mcp import exposure_tools as ext

    @mcp.tool()
    def get_exposure_by_strike(symbol: str = "SPX", dte_max: int = 60) -> dict[str, Any]:
        with session_scope() as session:
            return ext.get_exposure_by_strike(session, symbol, dte_max=dte_max)
    ... (same pattern for each)
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.mcp.tools import _iso_day, _iso_ts
from trading_intel.memory.models import (
    GreeksSnapshot,
    LiveGex,
    OiChainEod,
)
from trading_intel.market.clean_iv import book_fix
from trading_intel.timeutils import eastern_now, live_expiry_floor


# ---------------------------------------------------------------------------
# Panel 1+2+3: DEX/GEX by strike (combined — the page splits the view)
# ---------------------------------------------------------------------------

def get_exposure_by_strike(
    session: Session,
    symbol: str = "SPX",
    *,
    dte_max: int = 60,
) -> dict[str, Any]:
    """Per-strike dealer delta exposure (DEX) and gamma exposure (GEX).

    Reads the latest ``oi_chain_eod`` snapshot and returns per-strike:
    - net_dex: dxoi summed across C+P (dealer delta exposure)
    - call_dex / put_dex: dxoi split by side
    - net_gex: call gxoi - put gxoi (naive dealer book: long calls, short puts)
      (2026-11-10 fix: was call + put, i.e. gross, mislabeled as net)
    - gross_gex: call gxoi + put gxoi (size of gamma at the strike, no sign)
    - call_gex / put_gex: gxoi split by side (both positive, vendor gamma x OI)

    The call_wall / put_wall / gex_flip are derived from the same data.
    Units: vendor-scaled (Convex gxoi/dxoi). Descriptor only (rule 4).
    """
    sym = symbol.upper()

    # Latest snapshot timestamp
    ts = session.execute(
        select(OiChainEod.ts)
        .where(OiChainEod.symbol == sym, OiChainEod.source.like("convex%"))
        .order_by(OiChainEod.ts.desc())
        .limit(1)
    ).scalar_one_or_none()

    spot_row = session.execute(
        select(GreeksSnapshot.spot)
        .where(GreeksSnapshot.symbol == sym, GreeksSnapshot.source == "convex")
        .order_by(GreeksSnapshot.ts.desc())
        .limit(1)
    ).first()
    spot = float(spot_row[0]) if spot_row and spot_row[0] is not None else None

    if ts is None or spot is None:
        return {"symbol": sym, "found": False, "reason": "no chain or spot"}

    book_day = ts.date() if isinstance(ts, datetime) else ts
    floor = live_expiry_floor(book_day)

    rows = session.execute(
        select(
            OiChainEod.strike,
            OiChainEod.cp,
            OiChainEod.dxoi,
            OiChainEod.gxoi,
            OiChainEod.oi,
            OiChainEod.expiry,
            OiChainEod.dte,
            OiChainEod.iv,
        ).where(
            OiChainEod.symbol == sym,
            OiChainEod.source.like("convex%"),
            OiChainEod.ts == ts,
            OiChainEod.expiry >= floor,
            OiChainEod.dte <= dte_max,
        )
    ).all()

    if not rows:
        return {"symbol": sym, "found": False, "reason": "empty chain"}

    # 2026-11-21: own IVs on the 08:35 book -> stored dxoi / gxoi rescaled (None for EOD books: unchanged)
    fix = book_fix(session, sym, ts)

    # Aggregate by strike
    strikes: dict[float, dict[str, float]] = {}
    for r in rows:
        k = float(r.strike)
        if k not in strikes:
            strikes[k] = {
                "net_dex": 0.0, "call_dex": 0.0, "put_dex": 0.0,
                "net_gex": 0.0, "call_gex": 0.0, "put_gex": 0.0,
                "total_oi": 0,
            }
        s = strikes[k]
        dx = float(r.dxoi) if r.dxoi is not None else 0.0
        gx = float(r.gxoi) if r.gxoi is not None else 0.0
        if fix is not None:
            dx = float(fix.dxoi(r.expiry, r.strike, r.cp, r.oi, dx) or 0.0)
            gx = float(fix.gxoi(r.expiry, r.strike, r.cp, r.oi, gx) or 0.0)
        oi_val = int(r.oi) if r.oi is not None else 0
        s["net_dex"] += dx
        s["total_oi"] += oi_val
        if str(r.cp).upper().startswith("C"):
            s["call_dex"] += dx
            s["call_gex"] += gx
        else:
            s["put_dex"] += dx
            s["put_gex"] += gx
    for s in strikes.values():
        s["net_gex"] = s["call_gex"] - s["put_gex"]
        s["gross_gex"] = s["call_gex"] + s["put_gex"]

    # Sort by strike, filter to a reasonable range around spot (±15%)
    lo = spot * 0.85
    hi = spot * 1.15
    sorted_strikes = sorted(
        [(k, v) for k, v in strikes.items() if lo <= k <= hi],
        key=lambda x: x[0],
    )

    series = [
        {
            "strike": k,
            "net_dex": round(v["net_dex"], 2),
            "call_dex": round(v["call_dex"], 2),
            "put_dex": round(v["put_dex"], 2),
            "net_gex": round(v["net_gex"], 2),
            "gross_gex": round(v["gross_gex"], 2),
            "call_gex": round(v["call_gex"], 2),
            "put_gex": round(v["put_gex"], 2),
            "total_oi": v["total_oi"],
        }
        for k, v in sorted_strikes
    ]

    # Derived: max call GEX strike (call wall), max put GEX strike (put wall)
    call_wall = max(sorted_strikes, key=lambda x: x[1]["call_gex"], default=None)
    put_wall = max(sorted_strikes, key=lambda x: x[1]["put_gex"], default=None)

    # GEX flip: zero-crossing of CUMULATIVE net_gex (low strike -> high), the crossing
    # nearest spot. (2026-11-10: before the net fix every per-strike value was positive,
    # so this never crossed and gex_flip was always null.)
    gex_flip = None
    cum = 0.0
    prev_k, prev_c = None, None
    best = None
    for k, v in sorted_strikes:
        cum += v["net_gex"]
        if prev_c is not None and prev_c < 0 <= cum:
            x = prev_k + (k - prev_k) * (-prev_c) / (cum - prev_c)
            if best is None or abs(x - spot) < abs(best - spot):
                best = x
        prev_k, prev_c = k, cum
    if best is not None:
        gex_flip = round(best, 1)

    return {
        "symbol": sym,
        "found": True,
        "as_of": _iso_ts(ts),
        "spot": round(spot, 2),
        "dte_max": dte_max,
        "call_wall": call_wall[0] if call_wall else None,
        "put_wall": put_wall[0] if put_wall else None,
        "gex_flip": gex_flip,
        "strikes": series,
        "count": len(series),
        "units": "vendor-scaled dxoi/gxoi; net_gex = call - put (naive)",
        "iv_source": ("own IVs from the 08:35 quote mids (dxoi/gxoi rescaled)" if fix is not None
                      else "vendor"),
    }


# ---------------------------------------------------------------------------
# Panel 5: Volatility Drift — intraday realized vol vs 0DTE ATM IV
# ---------------------------------------------------------------------------

def get_vol_drift(
    session: Session,
    symbol: str = "SPX",
    *,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Intraday volatility drift: realized vol from per-minute spot vs 0DTE ATM IV.

    Uses ``live_gex`` (intraday spot snapshots at ~1min cadence) to compute
    intraday realized vol, and compares it to the 0DTE ATM IV from the morning
    chain. Shows whether the tape is moving more or less than implied.

    Pass ``as_of`` to override the date (defaults to eastern_now().date()).
    Descriptor only (rule 4).
    """
    sym = symbol.upper()

    # Get today's intraday spot ticks from live_gex
    today = as_of or eastern_now().date()
    ticks = session.execute(
        select(LiveGex.ts, LiveGex.spot)
        .where(
            LiveGex.symbol == sym,
            LiveGex.ts >= datetime.combine(today, datetime.min.time()),
        )
        .order_by(LiveGex.ts)
    ).all()

    if len(ticks) < 10:
        return {"symbol": sym, "found": False, "reason": "insufficient intraday ticks"}

    spots = np.array([float(t.spot) for t in ticks if t.spot is not None])
    if len(spots) < 10:
        return {"symbol": sym, "found": False, "reason": "insufficient spot data"}

    # Intraday log returns
    log_ret = np.diff(np.log(spots))

    # Annualized intraday RV: scale by sqrt(252 * minutes_per_day / interval_minutes)
    # Approximate: ~390 minutes in a trading day, ticks at ~1 min intervals
    n_ticks = len(log_ret)
    intervals_per_day = 390  # 6.5 hours * 60
    annual_scale = np.sqrt(252 * intervals_per_day)
    intraday_rv = float(np.std(log_ret, ddof=1) * annual_scale) if n_ticks > 1 else None

    # 0DTE ATM IV from OI chain
    atm_iv = None
    gs = session.execute(
        select(GreeksSnapshot.atm_iv)
        .where(GreeksSnapshot.symbol == sym, GreeksSnapshot.source == "convex")
        .order_by(GreeksSnapshot.ts.desc())
        .limit(1)
    ).scalar_one_or_none()
    if gs is not None:
        atm_iv = float(gs)

    # Drift = realized − implied
    drift = round(intraday_rv - atm_iv, 4) if intraday_rv is not None and atm_iv is not None else None

    return {
        "symbol": sym,
        "found": True,
        "as_of": _iso_day(today),
        "n_ticks": n_ticks,
        "intraday_rv_annualized": round(intraday_rv, 4) if intraday_rv is not None else None,
        "atm_iv_0dte": round(atm_iv, 4) if atm_iv is not None else None,
        "vol_drift": drift,
        "drift_label": (
            "tape hotter than implied" if drift and drift > 0.02
            else "tape cooler than implied" if drift and drift < -0.02
            else "in line" if drift is not None
            else None
        ),
        "units": "annualized vol (decimal)",
    }


# ---------------------------------------------------------------------------
# Panel 6: Net Drift Premium — cumulative call $ vs put $ flow
# ---------------------------------------------------------------------------

def get_net_premium_drift(
    session: Session,
    symbol: str = "SPX",
    *,
    days: int = 5,
) -> dict[str, Any]:
    """Net premium drift: cumulative call vs put premium over the last ``days`` sessions.

    2026-11-23: reads ``tas_daily_flow`` (the option-tape roll-up, our owner table for daily flow)
    summed over the root family (SPX = SPX + SPXW + SPXO). It used to read the 15:30
    ``flow_snapshots`` pull, which filed $0 calls / $0 puts on 11/23 while the tape held $10B.

    Descriptor only (rule 4).
    """
    from trading_intel.flow.roots import root_family
    from trading_intel.memory.models import TasDailyFlow

    sym = symbol.upper()
    roots = root_family(sym)
    days_c = max(1, min(int(days), 30))

    day_rows = session.execute(
        select(TasDailyFlow.trade_date)
        .where(TasDailyFlow.root.in_(roots))
        .group_by(TasDailyFlow.trade_date)
        .order_by(TasDailyFlow.trade_date.desc())
        .limit(days_c)
    ).scalars().all()
    if not day_rows:
        return {"symbol": sym, "found": False, "reason": "no tas_daily_flow data"}

    sums = session.execute(
        select(
            TasDailyFlow.trade_date,
            func.sum(TasDailyFlow.call_notional),
            func.sum(TasDailyFlow.put_notional),
        )
        .where(TasDailyFlow.root.in_(roots), TasDailyFlow.trade_date.in_(list(day_rows)))
        .group_by(TasDailyFlow.trade_date)
        .order_by(TasDailyFlow.trade_date)
    ).all()

    series = []
    cum_call = 0.0
    cum_put = 0.0
    for d, cn, pn in sums:
        cn = float(cn or 0.0)
        pn = float(pn or 0.0)
        cum_call += cn
        cum_put += pn
        series.append({
            "date": _iso_day(d),
            "call_notional": round(cn, 2),
            "put_notional": round(pn, 2),
            "net": round(cn - pn, 2),
            "cum_call": round(cum_call, 2),
            "cum_put": round(cum_put, 2),
            "cum_net": round(cum_call - cum_put, 2),
        })

    latest = series[-1]
    return {
        "symbol": sym,
        "roots": list(roots),
        "found": True,
        "as_of": series[-1]["date"],
        "days": days_c,
        "cum_call_notional": latest["cum_call"],
        "cum_put_notional": latest["cum_put"],
        "cum_net": latest["cum_net"],
        "bias": (
            "call-heavy" if latest["cum_net"] > 0
            else "put-heavy" if latest["cum_net"] < 0
            else "balanced"
        ),
        "series": series,
        "count": len(series),
        "units": "$ option premium traded (tape roll-up, prints over the capture floor)",
    }
