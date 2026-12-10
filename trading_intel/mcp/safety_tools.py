"""safety_tools.py - created 2026-12-03. MCP get_trade_safety: the "How safe to trade?" read (market / SPX 0DTE /
week swing) from trading_intel/market/trade_safety.py. DB only, no vendor calls. Descriptor only (rule 4)."""
from __future__ import annotations

from typing import Any


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401, ARG001
    if session_factory is None:
        return

    @mcp.tool()
    def get_trade_safety() -> dict[str, Any]:
        """How safe to trade? Three verdicts (market healing, SPX 0DTE, week swing in stocks) as green / amber / red,
        the ten-line healing checklist, the SPX level ladder (gamma flip, CTA lines, dealer support, week range,
        Bull/Bear Line), 0DTE + swing conditions, flow + event calendar, the history odds from the 12/03 test, and
        ``heal`` = the 16-row market repair checklist (Stockbee breadth, 52-week highs/lows, NYMO/NASI, VIX/VXN/RVX vs
        50-day, VIX/VIX3M, 10 vs 21-day trend on SPX/Nasdaq/IWM/NYSE/RSP, Nasdaq + semis leadership) - each row with
        pass/fail, what it needs to pass, arrow vs last session, data date and a stale flag.
        Same data as the page :8899/safety.html. Conditions, not trade signals."""
        from trading_intel.market import trade_safety as ts

        with session_factory() as s:
            return ts.assemble(ts.collect(s))
