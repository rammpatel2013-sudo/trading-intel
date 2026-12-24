"""MCP readers for Ship 2 #88 — Exposure Board tab.

Three tools powering the 6-panel exposure board:

    get_exposure_by_strike  — Net DEX + GEX by strike, call/put split
    get_vol_drift           — Intraday realized vol (1-min bars) vs live 0DTE ATM IV (cockpit live.json)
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

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.mcp.tools import _iso_day, _iso_ts
from trading_intel.market.book_spot import latest_price
from trading_intel.memory.models import (
    GreeksSnapshot,
    OiChainEod,
)
from trading_intel.market.clean_iv import book_fix
from trading_intel.greeks import wall_def
from trading_intel.timeutils import eastern_now, live_expiry_floor


def stored_level(session: Session, sym: str) -> tuple[float | None, str, dict[str, Any] | None]:
    """(all-expiry flip, where it came from, flips per book). SPX / SPY / QQQ: greeks/session_levels (sd_levels).
    Other names: the nightly greeks_snapshots flip (greeks/flip_point, the same house engine)."""
    from trading_intel.greeks import session_levels as sl

    if sym in sl.SYMBOLS:
        got = sl.read(session, sym)
        if got.get("found"):
            return (got["books"].get("all") or {}).get("flip"), f"house flip, every expiry, {got['source']}", got
        return None, f"house flip not available: {got.get('reason')}", None
    row = session.execute(
        select(GreeksSnapshot.gex_flip, GreeksSnapshot.ts)
        .where(GreeksSnapshot.symbol == sym, GreeksSnapshot.source == "convex", GreeksSnapshot.gex_flip.isnot(None))
        .order_by(GreeksSnapshot.ts.desc()).limit(1)
    ).first()
    if row is None:
        return None, "no stored flip for this name", None
    return round(float(row[0]), 2), f"stored flip, greeks_snapshots {_iso_ts(row[1])}", None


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

    The walls are derived from the same data; gex_flip is read from the stored house flip (``stored_level``).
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

    got = latest_price(session, sym)
    spot = got[0] if got else None

    # 2026-12-23: a stock is read from its full closing chain (same rule as the index, any DTE window)
    from trading_intel.chain_bank.closing import full_beats, full_rows

    full = full_beats(session, sym, ts)
    ts = full or ts
    if ts is None or spot is None:
        return {"symbol": sym, "found": False, "reason": "no chain or spot"}

    book_day = ts.date() if isinstance(ts, datetime) else ts
    floor = live_expiry_floor(book_day)

    rows = full_rows(session, sym, full, dte_max) if full else session.execute(
        select(
            OiChainEod.strike,
            OiChainEod.cp,
            OiChainEod.dxoi,
            OiChainEod.gxoi,
            OiChainEod.oi,
            OiChainEod.expiry,
            OiChainEod.dte,
            OiChainEod.iv,
            OiChainEod.volume,
            OiChainEod.gamma,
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
    fix = None if full else book_fix(session, sym, ts)

    # Aggregate by strike
    strikes: dict[float, dict[str, float]] = {}
    wall_raw: list = []  # (expiry, strike, cp, gxoi, oi) for the ONE wall definition (greeks/wall_def.py)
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
        wall_raw.append(wall_def.Raw(r.expiry, r.strike, r.cp, gx, r.oi, getattr(r, "volume", 0.0),
                                     getattr(r, "gamma", None)))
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

    # Walls: ONE definition for the whole system (2026-12-11; 12/21 official = raw OI, matched-OI
    # view beside it) - call >= spot, put <= spot.
    # (Was: max call_gex / put_gex strike, which gave call wall = put wall = 7000 below spot.)
    walls = wall_def.walls_from_rows(wall_raw, spot=spot)

    # Gamma flip: READ, never summed here (2026-12-20). It used to be a running total of net_gex by strike, which has
    # no crossing when the whole book nets one way (SPY 12/18 came back blank) and is not the price where gamma is zero.
    gex_flip, flip_source, flips = stored_level(session, sym)

    return {
        "symbol": sym,
        "found": True,
        "as_of": _iso_ts(ts),
        "spot": round(spot, 2),
        "dte_max": dte_max,
        "call_wall": walls["call_wall"],
        "put_wall": walls["put_wall"],
        "magnet": walls.get("magnet"),
        "matched_oi_removed": walls["matched_oi_removed"],
        "gex_flip": gex_flip,
        "gex_flip_source": flip_source,
        "flips": flips,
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
    session: Session,  # noqa: ARG001 - kept for server.py
    symbol: str = "SPX",
    *,
    as_of: date | None = None,
    live: dict | None = None,
    bars: list[dict] | None = None,
) -> dict[str, Any]:
    """Intraday volatility drift: how much price really moved today vs what 0DTE options price.

    2026-12-10: real moves come from today's 1-minute bars (FMP via CVForge, one call; falls back to
    the cockpit's last-2-hours price path), the priced side from the cockpit's live 0DTE ATM IV
    (``live.json``). The ``live_gex`` tick table it used to read is no longer fed. Today only - the
    live file holds no history. Descriptor only (rule 4).
    """
    from trading_intel.mcp import live_readers as lr

    sym = symbol.upper()
    today = eastern_now().date()
    if as_of is not None and as_of != today:
        return {"symbol": sym, "found": False, "reason": "today only - the live file keeps no history"}
    if live is None:
        live, err = lr.load_live()
        if live is None:
            return {"symbol": sym, "found": False, "reason": f"cockpit not reachable ({err})"}
    if bars is None:
        bars = lr.load_bars(sym)
    return lr.vol_drift_from(live, sym, bars, today)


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
