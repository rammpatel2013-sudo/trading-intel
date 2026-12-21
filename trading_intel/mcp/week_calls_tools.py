"""MCP tools for the weekly / monthly SPX calls (2026-12-20): read the sheets, record a judgment view beside the NAS."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastmcp import FastMCP


def record(session: Any, now: Any, who: str, kind: str, odds: dict[str, float | None], reason: str) -> dict[str, Any]:  # noqa: ANN401
    """Store one view on the newest locked sheet of ``kind``. Refused after the open, twice, or without a sheet."""
    from datetime import date, datetime, time

    from trading_intel.scheduler.jobs import week_calls as job
    from trading_intel.strategies import week_calls as wc

    who = who.strip()
    if kind not in job.KINDS or not who or who.upper().startswith("NAS"):
        return {"ok": False, "reason": "kind is week or month, and who names the caller (not NAS)"}
    bad = [k for k, v in odds.items() if v is not None and not 0 < v < 100]
    if bad or all(v is None for v in odds.values()):
        return {"ok": False, "reason": "give at least one chance between 1 and 99 (percent)"}
    plans = [p for p in job.rows_of(session, wc.SIGNAL_CALLS) if p["kind"] == kind]
    if not plans:
        return {"ok": False, "reason": f"the NAS has not locked a {kind} sheet yet"}
    p = max(plans, key=lambda x: x["first"])
    if now >= datetime.combine(date.fromisoformat(p["first"]), time(9, 30)):
        return {"ok": False, "reason": f"too late: that {kind} already opened on {p['first']}"}
    if any(job.key(v) == job.key(p) and v["who"].lower() == who.lower() for v in job.rows_of(session, wc.SIGNAL_VIEW)):
        return {"ok": False, "reason": f"{who} already has a locked view for this {kind}"}
    v = {"who": who, "kind": kind, "first": p["first"], "reason": reason[:500], "locked_at": now.isoformat(timespec="minutes"),
         **{k: None if x is None else round(x / 100, 3) for k, x in odds.items()}}
    job.store(session, wc.SIGNAL_VIEW, now, v)
    return {"ok": True, "view": v, "sheet": p}


def register(mcp: "FastMCP", settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    @mcp.tool()
    def get_week_calls(kind: str = "week", last: int = 4) -> dict[str, Any]:
        """Locked weekly or monthly SPX calls (``kind`` week / month), their results, and the running record of the NAS rules
        and of every judgment caller. Points above zero = better than option prices. Source: signals (WEEK_CALLS*)."""
        from trading_intel.scheduler.jobs import week_calls as job
        from trading_intel.strategies import week_calls as wc

        with session_factory() as s:
            plans, marks, views = (job.rows_of(s, k) for k in (wc.SIGNAL_CALLS, wc.SIGNAL_MARK, wc.SIGNAL_VIEW))
        flat = [{"who": x["who"], "kind": m["kind"], "start": m["start"], "rows": x["rows"]} for m in marks for x in m["sets"]]

        def pick(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [r for r in rows if r["kind"] == kind][-max(1, min(last, 60)):]

        return {"found": bool(plans), "sheets": pick(plans), "results": pick(marks), "views": pick(views), "record": wc.board(flat)}

    @mcp.tool()
    def record_week_view(who: str, kind: str, reason: str, up: float | None = None, bigger: float | None = None,
                         up_then: float | None = None, down_then: float | None = None) -> dict[str, Any]:
        """Lock a judgment view beside the NAS sheet, scored the same way on its own line. ``who`` = Claude, Gamma Lab,
        VolSignals ... Chances in percent: ``up`` closes higher, ``bigger`` moves more than the straddle, ``up_then`` /
        ``down_then`` the target follows if that line breaks. Leave out what the caller did not say. Only before the
        window's first 09:30 open, once per caller. Use only when Mithil asked for it or for the approved Sunday calls."""
        from trading_intel.timeutils import eastern_now

        with session_factory() as s:
            return record(s, eastern_now().replace(tzinfo=None), who, kind,
                          {"up": up, "bigger": bigger, "up_then": up_then, "down_then": down_then}, reason)
