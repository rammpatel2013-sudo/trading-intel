"""Discord webhook poster (2026-12-18, Mithil "Discord post going forward").

One small sync helper for every report that posts a text read to Discord. The webhook URLs live in Settings
(.env); which channel each one is: see memory map-discord-post (DISCORD_INTERNALS_WEBHOOK_URL = "internal",
DISCORD_SIGNALS_WEBHOOK_URL = "signal", DISCORD_VEX_WEBHOOK_URL = "map", DISCORD_WEBHOOK_URL = "schwab").
Never logs the URL (rule 2). A failed post returns False and never raises.
"""
from __future__ import annotations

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


def post_text(url: str, text: str, username: str = "trading-intel") -> bool:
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


def post_files(url: str, text: str, files: list[Any], username: str = "trading-intel") -> bool:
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
            parts.append((f"files[{i}]", (p.name, p.read_bytes(), "image/png")))
        except OSError:
            continue
    if not parts:
        return post_text(url, text, username=username)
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
