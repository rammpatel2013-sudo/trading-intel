"""lean_tools.py - created 2026-12-04. MCP get_flow_lean: which way the rule-following funds lean (vol-control, CTA,
dealer hedges + the calm / front-stress gates) and the 63-session flow calendar, from trading_intel/flows/flow_lean.py.
DB only, no vendor calls. Same read as the Risk page card and the daily brief. Descriptor only (rule 4)."""
from __future__ import annotations

from typing import Any


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401, ARG001
    if session_factory is None:
        return

    @mcp.tool()
    def get_flow_lean(calendar: bool = False) -> dict[str, Any]:
        """Which way the rule-following funds lean before the open: five layers (vol-control funds, CTA trend funds,
        dealer hedges, calm gate VIX vs realized, front stress VIX9D/VIX) each g/a/r/n with a plain line, the
        headline (lean up / down / none), the gate it depends on, a day-trade and a swing line, and the end of the
        expiry-decay support window. calendar=True adds the 63 sessions (calm-path vol-control buying, 1M / 3M
        roll-offs, OPEX, VIX expiry, quarter-end collar roll, half / year-end trading-time weights)."""
        from trading_intel.flows.flow_lean import collect

        with session_factory() as s:
            out = collect(s) or {"found": False, "reason": "too little index history"}
        if not calendar:
            out.pop("calendar", None)
        return out
