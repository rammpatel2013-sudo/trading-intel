"""Chain-history reader — the never-pruned ``oi_chain_daily`` roll-up for one name.

Pure DB read (no vendor calls). Descriptor only (rule 4).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.memory.models import OiChainDaily
from trading_intel.memory.models_compass import CompassDaily

_FIELDS = (
    "spot", "call_oi", "put_oi", "call_volume", "put_volume", "call_oi_change",
    "put_oi_change", "net_gxoi", "call_gxoi", "put_gxoi", "net_dxoi", "net_vxoi",
    "call_wall", "call_wall_gxoi", "put_wall", "put_wall_gxoi", "atm_iv_30d", "n_contracts",
)

NOTE = ("For stocks, open interest, volume, gamma and walls count the full closing chain from 2026-11-24 on (source "
        "cvforge_bank). Earlier days count only strikes near the price, so totals jump there: do not compare across it. "
        "net_gamma is the stock's dealer gamma (compass_daily.gex, from 2026-11-20).")


def build_chain_history(session: Session, symbol: str, *, days: int = 250) -> dict[str, Any]:
    sym = symbol.strip().upper()
    rows = session.execute(
        select(OiChainDaily).where(OiChainDaily.symbol == sym)
        .order_by(OiChainDaily.ts.desc()).limit(max(1, min(int(days), 5000)))
    ).scalars().all()
    if not rows:
        return {"symbol": sym, "found": False}
    gamma = dict(session.execute(select(CompassDaily.date, CompassDaily.gex).where(
        CompassDaily.symbol == sym, CompassDaily.date >= rows[-1].ts, CompassDaily.gex.is_not(None))).all())
    series = [
        {"date": r.ts.isoformat(), "source": r.source, **{f: getattr(r, f) for f in _FIELDS}}
        for r in reversed(rows)
    ]
    for p in series:
        c, q = p["call_oi"], p["put_oi"]
        p["net_gamma"] = gamma.get(date.fromisoformat(p["date"]))
        p["pc_oi_ratio"] = (q / c) if c else None
    return {"symbol": sym, "found": True, "n": len(series), "series": series, "note": NOTE}
