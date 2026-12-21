"""MCP tools for the post list (2026-12-20): what we send, where it goes, when it runs, and the switch."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastmcp import FastMCP


def register(mcp: "FastMCP", settings: Any, session_factory: Any) -> None:  # noqa: ANN401
    @mcp.tool()
    def get_posts(channel: str | None = None, include_tasks: bool = False) -> dict[str, Any]:
        """Everything trading-intel sends to Discord and Telegram: post name, what it is, channel, on / off, the file that
        makes it, the NAS task that runs it, last send. ``channel`` filters (map, signal, internal, optionflow, volatility,
        schwab, telegram, ...). ``include_tasks`` adds the full NAS Task Scheduler copy. Source: post_routes, dsm_tasks."""
        from trading_intel.posts import store

        with session_factory() as s:
            d = store.listing(s)
        if channel:
            d["posts"] = [p for p in d["posts"] if channel.lower() in p["to"]]
        d["tasks_copied"] = str(d["tasks_copied"] or "")
        if not include_tasks:
            d["tasks"] = f"{len(d['tasks'])} tasks - ask with include_tasks=true"
        return {"found": bool(d["posts"]), **d}

    @mcp.tool()
    def set_post(post: str, to: str | None = None, on: bool | None = None) -> dict[str, Any]:
        """Change where one post goes (``to`` = channel names, comma separated, e.g. "telegram" or "map,telegram") and / or
        switch it ``on`` / off. Use only when Mithil asks for it. Applies everywhere within a minute."""
        from trading_intel.posts import store

        if to is None and on is None:
            return {"ok": False, "reason": "say where (to) or on / off"}
        with session_factory() as s:
            try:
                res = store.switch(s, post.strip().lower(), to, on)
            except ValueError as exc:
                s.rollback()
                return {"ok": False, "reason": str(exc)}
            s.commit()
        return {"ok": True, **res}
