"""MCP tool for the leveraged-ETF close flow (2026-11-19). Reads the NAS DB only - no vendor calls.

* ``get_close_flow`` - latest (or a day's) forced-rebalance estimate per index (SPX in ES, NDX in NQ),
  the flip level, strength, per-fund rows and the path through the afternoon.

Wire in server.py:
    from trading_intel.mcp import close_flow_tools
    close_flow_tools.register(mcp, settings, session_factory)
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.etf_flows import close_flow as cf
from trading_intel.memory.models_close_flow import LetfCloseFlow


def close_flow(s: Session, day: str = "", with_funds: bool = True) -> dict[str, Any]:
    d = date.fromisoformat(day) if day else s.execute(select(func.max(LetfCloseFlow.date))).scalar()
    if d is None:
        return {"error": "no close-flow rows yet (letf_close_live runs the last hour before the close)"}
    rows = s.execute(
        select(LetfCloseFlow).where(LetfCloseFlow.date == d).order_by(LetfCloseFlow.ts)
    ).scalars().all()
    out: dict[str, Any] = {"date": str(d), "page": "http://192.168.1.211:8899/close_flow.html", "groups": {}}
    for r in rows:
        g = out["groups"].setdefault(r.grp, {"path": []})
        g["path"].append([r.ts.strftime("%H:%M"), round((r.rebalance_usd or 0) / 1e6, 1)])
        g["latest"] = {
            "ts": r.ts.isoformat(timespec="minutes"), "direction": r.direction, "strength": r.strength,
            "rebalance_usd_m": round((r.rebalance_usd or 0) / 1e6, 1),
            "futures": None if r.futures is None else round(r.futures),
            "future": cf.GROUPS.get(r.grp, {}).get("future", "ES" if r.grp == "VOLCTL" else None),
            "index_last": r.index_last,
            "flip_level": r.index_prev, "index_ret_pct": None if r.index_ret is None else round(r.index_ret * 100, 3),
            "per_1pct_usd_m": None if r.per_1pct_usd is None else round(r.per_1pct_usd / 1e6),
            "n_missing": r.n_missing, "n_index_fallback": r.n_index_fallback,
        }
        if r.grp == "VIX" and r.funds:
            g["latest"]["net_notional_usd_m"] = round(sum(f.get("notional_usd") or 0 for f in r.funds) / 1e6)
            g["latest"]["gross_notional_usd_m"] = round(sum(abs(f.get("notional_usd") or 0) for f in r.funds) / 1e6)
        if r.grp == "VOLCTL" and r.funds:
            g["latest"]["model"] = r.funds[0]
        # 2026-12-07: funds whose share count failed the size check (and what was used instead)
        checks = [f["size_check"] for f in (r.funds or []) if isinstance(f, dict) and f.get("size_check")]
        if checks:
            g["latest"]["size_checks"] = checks
        if with_funds:
            g["funds"] = r.funds
    # 2026-11-25 (monday1 #21): net end-of-day imbalance = every equity LETF group + vol control, at the
    # latest pass. Computed here from the stored rows (never stored itself).
    lat = {k: v["latest"] for k, v in out["groups"].items()}
    eq = [v for k, v in lat.items() if k != "VOLCTL" and cf.is_equity(k)]
    letf = sum(v["rebalance_usd_m"] for v in eq)
    vc = lat.get("VOLCTL", {}).get("rebalance_usd_m")
    tot = letf + (vc or 0.0)
    out["net"] = {"letf_usd_m": round(letf, 1), "vol_control_usd_m": vc, "net_usd_m": round(tot, 1),
                  "direction": "FLAT" if abs(tot) < cf.FLAT_USD / 1e6 else ("BUY" if tot > 0 else "SELL"),
                  "groups": len(eq)}
    return out


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    @mcp.tool()
    def get_close_flow(day: str = "", with_funds: bool = True) -> dict[str, Any]:
        """Leveraged / inverse ETF forced rebalance into the close: per group (SPX -> ES, NDX -> NQ, RUT -> RTY,
        DJI -> YM; semis, tech, Mag7 / other single stocks, financials, bitcoin, gold, silver, other; VIX ETNs
        with net / gross notional), the VOLCTL row (vol-control same-day re-size, model) and ``net`` = all equity
        groups + vol control into the close.
        ``latest.size_checks`` (2026-12-07) = funds whose vendor share count failed the fund-size check and what
        was used instead (quote count, a nearby banked count, or left out).
        the $ to trade (+ buy / - sell), direction, strength (LIGHT / MODERATE / HEAVY / EXTREME), flip level
        (= prior close), $ per 1% move, the per-fund rows and the path every 2 min in the last hour.
        ``day`` YYYY-MM-DD (default latest). Estimate from FMP 1-minute bars; descriptor only."""
        with session_factory() as s:
            return close_flow(s, day, with_funds)
