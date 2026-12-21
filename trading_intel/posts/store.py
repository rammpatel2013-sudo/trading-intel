"""Read and change the post list (2026-12-20). Used by the ``posts`` job, the MCP tools and the list page."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import select

from trading_intel.memory.models_posts import DsmTask, PostChannel, PostRoute
from trading_intel.posts import registry, routes
from trading_intel.timeutils import eastern_now


def _now() -> datetime:
    return eastern_now().replace(tzinfo=None, microsecond=0)


def sync(session: Any) -> dict[str, int]:  # noqa: ANN401
    """Code list -> tables: add what is new, refresh the descriptions. NEVER touches send_to / enabled of a row
    that exists, nor a channel's address line: those belong to the table."""
    now, new = _now(), 0
    for name, kind, sec, note in registry.CHANNELS:
        if session.get(PostChannel, name) is None:
            session.add(PostChannel(name=name, kind=kind, secret_name=sec, note=note, ingested_at=now))
    for p in registry.POSTS:
        r = session.get(PostRoute, p.post)
        if r is None:
            r = PostRoute(post=p.post, send_to=p.first_to, enabled=p.first_on, ingested_at=now, title=p.title)
            session.add(r)
            new += 1
        r.title, r.what, r.code, r.runs_in, r.fixed = p.title, p.what, p.code, ", ".join(p.jobs), p.fixed
    session.flush()
    return {"posts": len(registry.POSTS), "new": new}


def channels(session: Any) -> dict[str, PostChannel]:  # noqa: ANN401
    return {c.name: c for c in session.execute(select(PostChannel)).scalars()}


def switch(session: Any, post: str, to: str | None = None, on: bool | None = None) -> dict[str, Any]:  # noqa: ANN401
    """Point one post at other channels and / or turn it on or off. ValueError says what is wrong."""
    r = session.get(PostRoute, post)
    if r is None:
        near = [n for n in session.execute(select(PostRoute.post)).scalars() if post.lower() in n]
        raise ValueError(f"no post called '{post}'" + (f". Did you mean: {', '.join(near)}" if near else ""))
    if r.fixed:
        raise ValueError(f"'{post}' is listed only: it is not sent through this table")
    before = {"to": r.send_to, "on": r.enabled}
    if to is not None:
        want, have = routes.names(to), channels(session)
        bad = [n for n in want if n not in have or have[n].kind == "bot"]
        if not want or bad:
            ok = ", ".join(sorted(n for n, c in have.items() if c.kind != "bot"))
            raise ValueError(f"no such channel: {', '.join(bad) or '(empty)'}. Channels: {ok}")
        r.send_to = ", ".join(dict.fromkeys(want))
    if on is not None:
        r.enabled = on
    r.changed_at = _now()
    session.flush()
    return {"post": post, "title": r.title, "before": before, "after": {"to": r.send_to, "on": r.enabled}}


def move(session: Any, old: str, new: str) -> list[str]:  # noqa: ANN401
    """Every post that goes to ``old`` goes to ``new`` instead."""
    out = []
    for r in session.execute(select(PostRoute).where(PostRoute.fixed.is_(False)).order_by(PostRoute.post)).scalars():
        cur = routes.names(r.send_to)
        if old.lower() in cur:
            switch(session, r.post, ",".join(new if n == old.lower() else n for n in cur))
            out.append(r.post)
    return out


def add_channel(session: Any, name: str, secret_name: str, note: str = "") -> None:  # noqa: ANN401
    """A new Discord channel, or a new address line for one that exists. The address itself goes in .env."""
    name = name.strip().lower().lstrip("#")
    if not re.fullmatch(r"[a-z0-9_-]{2,32}", name):
        raise ValueError("channel name: small letters, digits, - or _")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{3,63}", secret_name):
        raise ValueError("give the NAME of the .env line (for example DISCORD_PLAN_WEBHOOK_URL), never the address")
    c = session.get(PostChannel, name)
    if c is None:
        c = PostChannel(name=name, kind="discord", ingested_at=_now(), secret_name=secret_name)
        session.add(c)
    c.secret_name, c.note = secret_name, note or c.note
    session.flush()


def runs(post_jobs: list[str], tasks: list[DsmTask]) -> list[DsmTask]:
    """The NAS tasks whose command starts one of the post's jobs."""
    out = []
    for t in tasks:
        cmd = t.command or ""
        if any(re.search(rf"(?<![\w-]){re.escape(j)}(?![\w-])", cmd) for j in post_jobs):
            out.append(t)
    return out


def listing(session: Any) -> dict[str, Any]:  # noqa: ANN401
    """Everything the page and the MCP tool show. No addresses, no secrets."""
    tasks = list(session.execute(select(DsmTask).where(DsmTask.removed_at.is_(None)).order_by(DsmTask.run_time)).scalars())
    order = {p.post: i for i, p in enumerate(registry.POSTS)}
    rows, used = [], {}
    for r in sorted(session.execute(select(PostRoute)).scalars(), key=lambda r: order.get(r.post, 999)):
        ts = runs([j.strip() for j in (r.runs_in or r.post).split(",") if j.strip()], tasks)
        for t in ts:
            used.setdefault(t.task_id, []).append(r.title)
        rows.append({"post": r.post, "title": r.title, "what": r.what, "to": routes.names(r.send_to), "on": bool(r.enabled),
                     "code": r.code, "runs_in": r.runs_in, "fixed": bool(r.fixed),
                     "tasks": [{"name": t.name, "time": t.run_time, "days": t.days, "on": t.enabled} for t in ts],
                     "last_sent": r.last_sent_at.isoformat(sep=" ", timespec="minutes") if r.last_sent_at else None,
                     "last_ok": r.last_ok})
    return {"channels": [{"name": c.name, "kind": c.kind, "env_line": c.secret_name, "note": c.note}
                         for c in channels(session).values()],
            "posts": rows,
            "tasks": [{"id": t.task_id, "name": t.name, "on": t.enabled, "time": t.run_time, "days": t.days, "kind": t.kind,
                       "command": t.command, "last_run": t.last_run, "status": t.last_status, "posts": used.get(t.task_id, [])}
                      for t in tasks],
            "tasks_copied": max((t.ingested_at for t in tasks if t.ingested_at), default=None)}
