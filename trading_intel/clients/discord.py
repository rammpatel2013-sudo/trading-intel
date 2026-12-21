"""Discord webhook poster (2026-12-18, Mithil "Discord post going forward").

2026-12-20: WHERE a post goes is the ``post_routes`` table (trading_intel/posts/). New code calls
``trading_intel.posts.deliver.send("<post>", text, files)``. ``post_text`` / ``post_files`` below stay for older
callers: they look the post up too (by ``post``, the sender name or the running job) and use the given URL only
for a post that is not listed. ``raw_text`` / ``raw_files`` do the actual sending.
Never logs the URL (rule 2). A failed post returns False and never raises.
"""
from __future__ import annotations

from mimetypes import guess_type
from typing import Any

import structlog

log = structlog.get_logger(__name__)
LIMIT = 1990  # Discord's message cap is 2000 characters


def webhook(settings: Any, name: str) -> str:  # noqa: ANN401
    """The URL for one Settings field (e.g. 'DISCORD_INTERNALS_WEBHOOK_URL'); '' when not set."""
    v = getattr(settings, name, None)
    if v is None:
        return ""
    try:
        v = v.get_secret_value()
    except AttributeError:
        pass
    return str(v or "").strip()


def chunks(text: str, limit: int = LIMIT) -> list[str]:
    """Split on blank lines (then lines) so no message passes the cap."""
    out: list[str] = []
    cur = ""
    for block in text.split("\n\n"):
        piece = block if not cur else "\n\n" + block
        if len(cur) + len(piece) <= limit:
            cur += piece
            continue
        if cur:
            out.append(cur)
        cur = ""
        for line in block.split("\n"):
            add = line if not cur else "\n" + line
            if len(cur) + len(add) > limit:
                if cur:
                    out.append(cur)
                cur = line[:limit]
            else:
                cur += add
    if cur:
        out.append(cur)
    return out


def _routed(url: str, text: str, files: list[Any], username: str, post: str | None) -> bool:
    from trading_intel.config import get_settings
    from trading_intel.posts import deliver, routes

    raw = (lambda u: raw_files(u, text, files, username)) if files else (lambda u: raw_text(u, text, username))
    r = routes.resolve(post, username)
    if r is None:
        return raw(url)
    if not r.on:
        log.info("posts.off", post=r.post)
        return True                                              # nothing left to do for the caller
    try:
        settings = get_settings()
    except Exception:  # noqa: BLE001 - secrets are then read from the environment / .env
        settings = None
    return deliver.fan_out(r, settings, discord=raw, telegram=lambda: deliver.to_telegram(settings, text, files))


def post_text(url: str, text: str, username: str = "trading-intel", post: str | None = None) -> bool:
    """Post one text read to wherever ``post_routes`` says (``url`` only for a post that is not listed)."""
    return _routed(url, text, [], username, post) if text.strip() else False


def post_files(url: str, text: str, files: list[Any], username: str = "trading-intel", post: str | None = None) -> bool:
    """The same with files attached."""
    return _routed(url, text, list(files), username, post)


def raw_text(url: str, text: str, username: str = "trading-intel") -> bool:
    """Post one text read (split into several messages if long). True when every message went through."""
    if not url or not text.strip():
        return False
    import httpx

    ok = True
    for part in chunks(text):
        try:
            r = httpx.post(url, json={"username": username, "content": part}, timeout=30)
            if r.status_code >= 300:
                log.warning("discord.post_failed", status=r.status_code)
                ok = False
        except Exception as exc:  # noqa: BLE001 - a post must never stop the job
            log.warning("discord.post_failed", error=type(exc).__name__)
            ok = False
    return ok


def raw_files(url: str, text: str, files: list[Any], username: str = "trading-intel") -> bool:
    """Post one message with images attached (2026-12-19, bottom watch cards; Discord allows up to 10 files).
    ``files`` = paths. Falls back to text only when no file can be read. True when Discord accepted it."""
    if not url:
        return False
    import json
    from pathlib import Path

    import httpx

    parts = []
    for i, f in enumerate(files[:10]):
        try:
            p = Path(f)
            parts.append((f"files[{i}]", (p.name, p.read_bytes(), guess_type(p.name)[0] or "application/octet-stream")))
        except OSError:
            continue
    if not parts:
        return raw_text(url, text, username=username)
    body = {"username": username, "content": text[:LIMIT]}
    try:
        r = httpx.post(url, data={"payload_json": json.dumps(body)}, files=parts, timeout=60)
        if r.status_code >= 300:
            log.warning("discord.post_failed", status=r.status_code)
            return False
        return True
    except Exception as exc:  # noqa: BLE001 - a post must never stop the job
        log.warning("discord.post_failed", error=type(exc).__name__)
        return False
