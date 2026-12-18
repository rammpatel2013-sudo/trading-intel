"""one_read_tools.py - created 2026-12-16 (get_day_plan added 2026-12-17). MCP get_one_read: the one-page market read (bottom line, five panels,
level ladder, live-check levels, where our own pages still disagree) exactly as the cockpit Read tab shows it -
read from the cockpit's oneread.json (built 08:15 and 19:05 on the NAS by scheduler/jobs/one_read.py), so the tool
and the page never differ. Descriptor only (rule 4)."""
from __future__ import annotations

from typing import Any


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    @mcp.tool()
    def get_one_read() -> dict[str, Any]:
        """One-page market read (cockpit Read tab, :8899/oneread.html): the bottom line (slow bleed / panic risk /
        calm / bounce-fear-kept / mixed) from how the pieces interact, chips (1-sigma range, next-day size and
        trend-day odds, direction only when a tested rule fires, 0DTE line), five panels - dealers + vanna (house
        gamma flip, walls, ES per vol point), vol internals (same-strike vol vs our fitted beta, wings, IV/RV, COR1M,
        no-put-bid streak), safe to trade, risk story, next-day call + auction - one SPX level ladder, the live-check
        levels and the places our own pages still disagree. A read on risk and range, not a price call."""
        from trading_intel.mcp.cockpit_live import fetch_json

        data, err = fetch_json(settings, "oneread.json")
        if data is None:
            return {"found": False, "reason": f"oneread.json not reachable ({err})"}
        data["found"] = True
        return data

    @mcp.tool()
    def get_day_plan(day: str | None = None) -> dict[str, Any]:
        """Our SPX day plan beside Doc's, as last stored (2026-12-17): the morning card builds it on the new OI, the
        09:45 card on OI + volume, the 12:00 / 14:00 post rebuilds it. Ours = levels drawn the way Doc draws his
        (lid, gate, anchor, chop, A, B, up, rails) + our data (SPY / QQQ agreement, tape side, value area, VWAP,
        house flip), if / then from the exposure. Doc's = his letter's lean, levels by role and road map, for the
        side-by-side only. ``day`` = YYYY-MM-DD (default today ET). No grading (Mithil 12/17)."""
        from datetime import date

        from sqlalchemy import select

        from trading_intel.memory.models import NewsletterScenario as S
        from trading_intel.timeutils import eastern_now

        d = date.fromisoformat(day) if day else eastern_now().date()
        out: dict[str, Any] = {"day": d.isoformat()}
        with session_factory() as s:
            for src in ("OUR_PLAN", "DOC_PLAN"):
                rows = s.execute(select(S).where(S.source == src, S.as_of == d).order_by(S.idx)).scalars()
                out[src] = [{"kind": r.kind, "role": r.role, "level": r.level, "level_hi": r.level_hi,
                             "text": r.trigger, "then": r.consequence, "labels": r.labels} for r in rows]
        return out
