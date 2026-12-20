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
        pass/fail, what it needs to pass, arrow vs last session, data date and a stale flag; and ``swing_gate`` =
        the Swing Go/No-Go (2026-12-10, rules frozen by a pre-registered 1988-2026 back-test): GO / SMALL / NO from
        five recession checks (yield curve un-inverted, Sahm rule, jobless claims, Baa credit spread, Chicago Fed NFCI)
        and the S&P 200-day trend, each with its cross-check (ok True = a second number agrees: the "✱" mark), the
        history odds of a -10% drop within 60 sessions for each state, and what would flip the verdict; plus
        ``swing_gate.dix_row`` = SqueezeMetrics' DIX warning (DIX <= 40% with the S&P within 2% of its 52-week high),
        display only: not tested by us and not in the score.
        ``swing_gate.breadth_row`` (2026-12-19) = equal-weight breadth: RSP (average S&P 500 stock) and QQEW (average
        Nasdaq-100 stock) vs their 200-day; on False on a GO day turns the verdict into SMALL (case SMALL_NARROW,
        2008-2026 test: 23% vs 9% chance of a -10% drop within 60 sessions); ``breadth_alert`` = the Telegram line
        sent only on the session the broad / narrow state flips.
        Same data as the page :8899/safety.html. Conditions, not trade signals."""
        from trading_intel.market import trade_safety as ts

        with session_factory() as s:
            return ts.assemble(ts.collect(s))
