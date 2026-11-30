"""MCP get_net_drift (created 2026-11-25) - intraday net drift from our tape. See trading_intel/flow/net_drift.py."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from trading_intel.flow.net_drift import net_drift


def get_net_drift(
    session: Session,
    symbol: str = "SPX",
    day: str = "",
    *,
    expiry: str = "0dte",
    until: str = "",
    every: int = 5,
) -> dict[str, Any]:
    d = date.fromisoformat(day) if day else None
    res = net_drift(session, symbol, d, expiry="all" if expiry == "all" else "0dte", until=until or None)
    step = max(1, int(every or 1))
    ser = res.pop("series")
    res["series"] = [
        {"minute": r["minute"], "spot": r["spot"], "call": round(r["call"]), "put": round(r["put"]),
         "net_contracts": r["net_contracts"]}
        for i, r in enumerate(ser) if i % step == 0 or i == len(ser) - 1
    ]
    cx = res.pop("convex")
    res["convex_last"] = cx[-1] if cx else None
    res["page"] = "http://192.168.1.211:8899/net_drift.html"
    return res
