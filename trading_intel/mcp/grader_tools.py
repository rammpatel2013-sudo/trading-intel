"""grader_tools.py - created 2026-12-02. MCP tools for the trade grader (trading_intel/grader).

    grade_trade   grade one option trade (legs like "+1 P350 -2 P340 +1 P330") - 8-part grade, exits,
                  sizing to a loss budget, simulated odds; writes the phone card under reports/grader/
    find_trades   give a symbol, get candidate trades from three families (Delta / Theta / Vol) graded and
                  ranked, plus the phone card of the top pick
Reads the foundational database (chain snapshot, daily bars, walls, gamma, skew) and FMP 4-hour / 1-hour bars
through CVForge at read time (not stored). Descriptors, not signals (rule 4).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from trading_intel.timeutils import eastern_now

REPO = Path(__file__).resolve().parents[2]


def _cv(settings: Any) -> Any:  # noqa: ANN401
    from trading_intel.clients.cvforge import CVForgeClient

    try:
        return CVForgeClient(settings, timeout=30.0)
    except Exception:
        return None


def _write(symbol: str, kind: str, page: str) -> str:
    out = REPO / "reports" / "grader"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{symbol.upper()}_{kind}_{eastern_now():%Y%m%d_%H%M}.html"
    path.write_text(page, encoding="utf-8")
    return str(path)


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    """Wire the grader tools into the MCP server (called from server.py)."""
    from trading_intel.grader import run_find, run_grade

    def _d(x: str | None) -> date | None:
        return date.fromisoformat(x) if x else None

    @mcp.tool()
    def grade_trade(symbol: str, legs: str, expiry: str | None = None, budget: float = 250.0) -> dict[str, Any]:
        """Grade an option trade before entry. ``legs`` like "+1 P350 -2 P340 +1 P330" (qty, C/P, strike);
        ``expiry`` YYYY-MM-DD (default: the expiry 21-50 days out closest to 35). Returns the 0-100 grade with
        a plain reason per part (price vs fair, option price level, skew, time decay, odds, dealer levels,
        trend 4H/D/W, liquidity), max gain/loss, break-evens, take-profit and stop prices, lots sized so the
        stop costs about ``budget`` dollars, simulated odds of hitting the target first, and ``path`` = the
        phone card. Descriptor, not a signal."""
        with session_factory() as session:
            res, page = run_grade(session, _cv(settings), symbol, legs, expiry=_d(expiry), budget=budget)
        res["path"] = _write(symbol, "grade", page)
        return res

    @mcp.tool()
    def find_trades(symbol: str, expiry: str | None = None, budget: float = 250.0, top: int = 12) -> dict[str, Any]:
        """Best risk/reward option trades for a symbol: builds candidates in three families - Delta (debit
        spreads / flies on the wall levels), Theta (credit spreads outside the walls, condor, iron fly) and Vol
        (straddle / strangle) - grades each 0-100 and ranks them, with exits and sizing for a ``budget``-dollar
        stop. ``path`` = phone card of the top pick with the ranking. Descriptor, not a signal."""
        with session_factory() as session:
            res, page = run_find(session, _cv(settings), symbol, expiry=_d(expiry), budget=budget, top=top)
        res["path"] = _write(symbol, "find", page)
        return res
