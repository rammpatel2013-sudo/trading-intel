"""MCP tool: weekly RSI + MACD divergence scan (2026-12-03). Reads divergence.json from the cockpit server (same file the
cockpit Divergence tab reads; built nightly by jobs/divergence_scan.py). No vendor call, no DB. Descriptor only.
Page: http://192.168.1.211:8899/cvx_cockpit.html -> Divergence tab (also divergence.html).
"""

from __future__ import annotations

from typing import Any

from trading_intel.mcp.cockpit_live import fetch_json

PAGE = "http://192.168.1.211:8899/divergence.html"
KEYS = ("sym", "name", "sector", "industry", "side", "status", "grade", "last", "trigger", "to_trigger", "moved",
        "d1", "px1", "rsi1", "d2", "px2", "rsi2", "rsi_now", "line", "hist", "extreme", "weeks_apart", "dvol")


def scan(o: dict, *, side: str = "", status: str = "", grade: str = "", name: str = "", n: int = 30,
         sort: str = "") -> dict[str, Any]:
    """Pure (tested): filter / sort divergence.json rows. Chart arrays only for a single-name lookup."""
    out: dict[str, Any] = {"asof": o.get("asof"), "week_partial": o.get("week_partial"), "page": PAGE,
                           "universe": o.get("universe"), "count": o.get("count"), "filter": o.get("filter"),
                           "rules": o.get("rules"),
                           "read": "bull = lower price low with higher RSI low (selling fading); bear = mirror at highs. "
                                   "grade A = RSI + MACD line + MACD bars agree, B = RSI + one. trigger = weekly close "
                                   "beyond the swing week's high (bull) / low (bear). A setup list, not a tested edge."}
    rows = o.get("rows") or []
    q = name.strip().upper()
    if q:
        hit = [r for r in rows if (r.get("sym") or "").upper() == q]
        out["rows"] = [{**{k: r.get(k) for k in KEYS}, "chart": r.get("chart")} for r in hit]
        if not hit:
            out["note"] = f"{q} has no weekly divergence tonight (or is outside the $5-50 liquid universe)"
        return out
    if side:
        rows = [r for r in rows if r.get("side") == side.strip().lower()]
    if status:
        rows = [r for r in rows if r.get("status") == status.strip().lower()]
    if grade:
        rows = [r for r in rows if r.get("grade") == grade.strip().upper()]
    if sort == "near":
        rows = sorted(rows, key=lambda r: abs(r.get("to_trigger") or 999))
    elif sort == "dvol":
        rows = sorted(rows, key=lambda r: -(r.get("dvol") or 0))
    out.update({"total": len(rows), "rows": [{k: r.get(k) for k in KEYS} for r in rows[:n]]})
    return out


def register(mcp: Any, settings: Any, session_factory: Any) -> None:
    @mcp.tool()
    def get_divergence_scan(side: str = "", status: str = "", grade: str = "", name: str = "", n: int = 30,
                            sort: str = "") -> dict[str, Any]:
        """Weekly RSI(14) + MACD(12/26/9) divergence scan on liquid stocks priced $5-50 (20-day avg >= 1M shares and
        >= $20M a day, no funds). ``side`` bull / bear; ``status`` confirmed (weekly close already beyond the trigger)
        / waiting / late (already moved 25%+ from the swing point); ``grade`` A (RSI + MACD line + MACD bars) / B;
        ``name`` = one ticker with its 52-week chart arrays; ``sort`` near (closest to trigger) / dvol; default order
        = side, status, grade, dollar volume. Each row: the two swing points (d1/px1/rsi1 -> d2/px2/rsi2), trigger
        price, % to trigger, % moved since the swing. Built nightly; descriptor only, not a tested edge."""
        o, err = fetch_json(settings, "divergence.json")
        if o is None:
            return {"error": f"divergence.json not reachable ({err})", "page": PAGE}
        return scan(o, side=side, status=status, grade=grade, name=name, n=max(1, min(int(n), 200)), sort=sort)
