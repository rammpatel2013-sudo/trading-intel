"""bars_tools.py - created 2026-12-04. MCP tool get_bars: intraday price candles for any symbol.

    get_bars   1min / 5min / 15min / 30min / 1hour / 4hour open-high-low-close-volume bars from FMP
               historical-chart through the CVForge passthrough - the same call the trade grader makes
               (trading_intel/grader/inputs.fmp_bars). Asked for: AMD 4-hour chart for box / breakout reads.
Read at call time, never stored (rule 8: bars_1m stays the one owner table for banked minute bars).
Descriptor, not a signal (rule 4).
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import structlog

from trading_intel.errors import DataSourceError
from trading_intel.timeutils import eastern_today

log = structlog.get_logger(__name__)

INTERVALS = ("1min", "5min", "15min", "30min", "1hour", "4hour")
MAX_ROWS = 1500
SOURCE = "FMP historical-chart via CVForge (read at call time, not stored)"


def _cv(settings: Any) -> Any:  # noqa: ANN401
    from trading_intel.clients.cvforge import CVForgeClient

    try:
        return CVForgeClient(settings, timeout=30.0)
    except DataSourceError as exc:  # no key in .env -> the tool answers with an error instead of crashing
        log.warning("bars_tools.cvforge_unavailable", error=str(exc)[:120])
        return None


def bars(cv: Any, symbol: str, interval: str = "4hour", days: int = 30,  # noqa: ANN401
         start: str | None = None, end: str | None = None) -> dict[str, Any]:
    """Bars oldest first as rows {t, o, h, l, c, v}; ``t`` = bar start, Eastern wall clock."""
    sym = symbol.strip().upper()
    if interval not in INTERVALS:
        return {"symbol": sym, "error": f"interval must be one of: {', '.join(INTERVALS)}"}
    if cv is None:
        return {"symbol": sym, "error": "CVForge is not available (CVFORGE_API_KEY missing in .env)"}
    try:
        hi = date.fromisoformat(end) if end else eastern_today()
        lo = date.fromisoformat(start) if start else hi - timedelta(days=max(1, int(days)))
    except ValueError:
        return {"symbol": sym, "error": "start / end must be YYYY-MM-DD"}
    if lo > hi:
        return {"symbol": sym, "error": "start is after end"}

    from trading_intel.grader.inputs import fmp_bars

    df = fmp_bars(cv, sym, interval, lo, hi)
    rows = [
        {"t": ts.strftime("%Y-%m-%d %H:%M"), "o": round(float(r["o"]), 4), "h": round(float(r["h"]), 4),
         "l": round(float(r["l"]), 4), "c": round(float(r["c"]), 4),
         "v": int(r["v"]) if r["v"] == r["v"] else None}
        for ts, r in df.iterrows()
    ]
    truncated = len(rows) > MAX_ROWS
    if truncated:
        rows = rows[-MAX_ROWS:]
    out: dict[str, Any] = {"symbol": sym, "interval": interval, "from": lo.isoformat(), "to": hi.isoformat(),
                           "n": len(rows), "truncated": truncated, "bars": rows, "source": SOURCE}
    if rows:
        out["range"] = {"high": max(r["h"] for r in rows), "low": min(r["l"] for r in rows),
                        "first_open": rows[0]["o"], "last_close": rows[-1]["c"]}
    else:
        out["note"] = "no bars returned (vendor outage, market closed for the whole range, or unknown symbol)"
    return out


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    """Wire get_bars into the MCP server (called from server.py)."""

    @mcp.tool()
    def get_prices(symbol: str, day: str | None = None) -> dict[str, Any]:
        """Every stored price of one stock for one session (``day`` YYYY-MM-DD, default the newest finished one), each
        from the one table that owns it: open, close, regular high / low, pre-market high / low (04:00-09:30), after-hours
        high / low (close-20:00), all-time high / low and highest / lowest close with the day (``on``) and how far back our
        history goes (``since``; "all-time" means since then). A blank says why. Use this, never a price inside another
        table. Descriptor, not a signal."""
        from trading_intel.market.prices import day_card

        try:
            d = date.fromisoformat(day) if day else None
        except ValueError:
            return {"symbol": symbol.upper(), "error": "day must be YYYY-MM-DD"}
        with session_factory() as s:
            return json.loads(json.dumps(day_card(s, symbol.strip(), d), default=str))

    @mcp.tool()
    def get_bars(symbol: str, interval: str = "4hour", days: int = 30,
                 start: str | None = None, end: str | None = None) -> dict[str, Any]:
        """Intraday price candles for one symbol: ``interval`` 1min / 5min / 15min / 30min / 1hour / 4hour,
        the last ``days`` calendar days (or ``start`` / ``end`` YYYY-MM-DD). Returns bars oldest first as
        {t, o, h, l, c, v} (t = bar start, Eastern time) plus the high / low of the whole range. Max 1,500
        bars (newest kept; ``truncated`` says so). Live from FMP through CVForge, not stored. Descriptor,
        not a signal."""
        return bars(_cv(settings), symbol, interval, days, start, end)
