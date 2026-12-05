"""auction_tools.py - created 2026-12-05. MCP tool get_auction_read: the "Auction and options read for S&P and
Nasdaq" built live (same code as the 08:10 job, scheduler/jobs/auction_read.py), returned as data - the levels, the
line, the four scenarios with their triggers, the weighed evidence and the read in plain words, for ES and NQ.
The world tape (~45 FMP calls) is skipped unless ``with_world``. Nothing is written or sent. Descriptor, not a
signal (rule 4); no AI inside (rule 7).
"""
from __future__ import annotations

from typing import Any

import structlog

log = structlog.get_logger(__name__)


def auction_read(session: Any, cv: Any, with_world: bool = False, market: str = "both") -> dict[str, Any]:  # noqa: ANN401
    from trading_intel.auction import context as cx
    from trading_intel.clients.cboe import CboeClient
    from trading_intel.scheduler.jobs import auction_read as ar

    if not with_world:
        orig = cx.world
        cx.world = lambda cv_, now, gaps: {}  # noqa: ARG005
    try:
        data = ar.build(session, cv, CboeClient(), None, bank=cv is not None)
    finally:
        if not with_world:
            cx.world = orig
    keep = {"ES", "NQ"} if market == "both" else {market.upper()}
    return {"built": data["built"], "gaps": data["gaps"], "event_today": data.get("event_today"),
            "tally": data.get("tally"),
            "markets": {k: ar.slim(m) for k, m in data["markets"].items() if k in keep},
            "vol": data.get("vol"), "calendar": data.get("calendar")[:8] if data.get("calendar") else [],
            "world": data.get("world") if with_world else "skipped (with_world=False)"}


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    """Wire get_auction_read into the MCP server (called from server.py)."""
    if session_factory is None:
        return

    @mcp.tool()
    def get_auction_read(market: str = "both", with_world: bool = False) -> dict[str, Any]:
        """Auction and options read for S&P (ES / SPX) and Nasdaq (NQ / NDX), built now: cash-session value areas and
        POCs, overnight range, unfilled gaps, poor highs / lows, the desk gamma flips / pin / walls / one-sigma from
        the closing chain, the level ladder, THE LINE, the four scenarios (continuation / pullback / counter-auction /
        excess) with their triggers, the weighed evidence and the lean. ``market`` = ES, NQ or both. The page
        itself is scripts/cvxmap/data/auction.html (:8899/auction.html), built 08:10 on the NAS. Descriptor only."""
        from trading_intel.clients.cvforge import CVForgeClient
        from trading_intel.errors import DataSourceError

        try:
            cv = CVForgeClient(settings, timeout=60.0)
        except DataSourceError as exc:
            log.warning("auction_tools.no_cvforge", error=str(exc)[:100])
            cv = None
        with session_factory() as s:
            return auction_read(s, cv, with_world=with_world, market=market)
