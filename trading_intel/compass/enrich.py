"""Compass enrichment (2026-11-22, migration 0075) - more columns on the ONE per-name daily table, compass_daily.

Called by the Compass build for every name (scheduler/jobs/compass.py). Mithil 11/22 17:57: combine dark pool,
the option tape bank and skew with volume profile in the scanner; single database, single source of truth.

  volume shelves  vp_poc_3m / vp_val_3m / vp_vah_3m and the 1-year trio from the daily bars Compass already reads
                  (equity/volume_levels.py: volume spread over each day's high-low, busiest price, 70% value area)
  dollar volume   dv_usd, dv_rank (1 = biggest day in the bars window, ~13 months), dv_days, dv_x20, dv_last_comp
  option tape     tas_prem_usd (premium traded), tas_buy_pct (share bought at the ask), tas_net_delta_usd (buy + /
                  sell -), tas_net_cp_usd (call minus put premium) - from tas_daily_flow (owner: the TAS roll-up)
  convexity       one of the cx_up / cx_down / cx_rich / cx_avoid scanner flags (equity/convexity.py rules) using
                  this row + the stage from equity_stages (owner) + next earnings from earnings_events (owner)

Nothing here is copied into another table. Descriptors only (rule 4).
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.equity import convexity as cx
from trading_intel.equity import volume_levels as vl

INDEX_LEVELS = ("SPY", "QQQ", "IWM", "DIA")
UNUSUAL_RANK, UNUSUAL_MIN_DAYS, UNUSUAL_MIN_USD, UNUSUAL_TOP = 10, 200, 2e7, 40
STAGE_STALE_DAYS = 5


def load_tas(session: Session, day: date) -> dict[str, dict]:
    from trading_intel.memory.models import TasDailyFlow

    q = select(TasDailyFlow.root, TasDailyFlow.total_notional, TasDailyFlow.pct_buy, TasDailyFlow.net_dollar_delta,
               TasDailyFlow.net_premium_call_put).where(TasDailyFlow.trade_date == day)
    return {str(root).upper(): {"tas_prem_usd": tot, "tas_buy_pct": pb, "tas_net_delta_usd": nd, "tas_net_cp_usd": cp}
            for root, tot, pb, nd, cp in session.execute(q)}


def load_stages(session: Session, day: date) -> dict[str, dict]:
    from trading_intel.memory.models_equity import EquityStage

    d = session.execute(select(func.max(EquityStage.date)).where(EquityStage.date <= day)).scalar()
    if d is None or d < day - timedelta(days=STAGE_STALE_DAYS):
        return {}
    q = select(EquityStage.symbol, EquityStage.code, EquityStage.wstage, EquityStage.mrs).where(EquityStage.date == d)
    return {s: {"code": c, "wstage": w, "mrs": m} for s, c, w, m in session.execute(q)}


def load_earnings(session: Session, day: date) -> dict[str, date]:
    from trading_intel.memory.models import EarningsEvent

    q = select(EarningsEvent.symbol, func.min(EarningsEvent.date)).where(
        EarningsEvent.date >= day, EarningsEvent.date <= day + timedelta(days=cx.EARN_DAYS)).group_by(EarningsEvent.symbol)
    return {s: d for s, d in session.execute(q)}


def level_cols(bars: pd.DataFrame | None) -> tuple[dict, dict | None]:
    """(compass_daily columns, full levels dict incl. profile bars) from one name's daily bars (oldest first)."""
    if bars is None or len(bars) < 10:
        return {}, None
    b = bars.sort_values("date")
    a = lambda c: pd.to_numeric(b[c], errors="coerce").to_numpy(float)  # noqa: E731
    lv = vl.levels_for(list(b["date"]), a("high"), a("low"), a("close"), a("volume"))
    m3, y1, dv = lv.get("m3") or {}, lv.get("y1") or {}, lv.get("dv") or {}
    cols = {"vp_poc_3m": m3.get("poc"), "vp_val_3m": m3.get("val"), "vp_vah_3m": m3.get("vah"),
            "vp_poc_1y": y1.get("poc"), "vp_val_1y": y1.get("val"), "vp_vah_1y": y1.get("vah"),
            "dv_usd": dv.get("dv"), "dv_x20": dv.get("x_avg20"), "dv_rank": dv.get("rank"), "dv_days": dv.get("n"),
            "dv_last_comp": date.fromisoformat(dv["last_comp"]) if dv.get("last_comp") else None,
            "vp_where": lv.get("where")}
    return cols, lv


def enrich(r: dict, bars: pd.DataFrame | None, tas: dict | None, stage: dict | None, next_earn: date | None,
           day: date) -> dict | None:
    """Add the 0075 columns + the cx_* flag to one compass row in place. Returns the full levels dict (or None)."""
    cols, lv = level_cols(bars)
    r.update(cols)
    if tas:
        r.update({k: (None if v is None or not np.isfinite(float(v)) else float(v)) for k, v in tas.items()})
    merged = {**r, **(stage or {})}
    b, _why, sc = cx.bucket(merged, day, next_earn)
    if b is not None:
        r.setdefault("flags", []).append(cx.FLAG[b])
        r["cx_score"] = sc
    r["stage_code"], r["wstage"], r["mrs"] = (stage or {}).get("code"), (stage or {}).get("wstage"), (stage or {}).get("mrs")
    return lv


def levels_block(rows: list[dict], full: dict[str, dict]) -> dict:
    """compass.json "levels": the index funds' shelves (with profile bars) + names with a top-10 dollar-volume day."""
    by = {r["symbol"]: r for r in rows}
    index = []
    for s in INDEX_LEVELS:
        if s in full and full[s]:
            index.append({"symbol": s, "ret1": by.get(s, {}).get("ret1"), **full[s]})
    unusual = [{"symbol": r["symbol"], "grp": r.get("grp"), "rank": r["dv_rank"], "n": r.get("dv_days"),
                "dv": r.get("dv_usd"), "x_avg20": r.get("dv_x20"),
                "last_comp": r["dv_last_comp"].isoformat() if r.get("dv_last_comp") else None,
                "ret1": r.get("ret1"), "where": r.get("vp_where"), "poc": r.get("vp_poc_3m"),
                "dark_z": r.get("dark_z"), "tas_buy_pct": r.get("tas_buy_pct"), "call_share": r.get("call_share")}
               for r in rows if r.get("dv_rank") and r["dv_rank"] <= UNUSUAL_RANK
               and (r.get("dv_days") or 0) >= UNUSUAL_MIN_DAYS and (r.get("dv_usd") or 0) >= UNUSUAL_MIN_USD]
    unusual.sort(key=lambda u: (u["rank"], -(u["dv"] or 0)))
    return {"index": index, "unusual": unusual[:UNUSUAL_TOP], "n_unusual": len(unusual),
            "window_days": max((r.get("dv_days") or 0) for r in rows) if rows else 0}
