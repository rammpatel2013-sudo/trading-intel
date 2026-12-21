"""Send one post to every channel its route names (2026-12-20). Text is translated between the two apps.

Discord speaks markdown (**bold**), Telegram speaks HTML (<b>bold</b>); a post keeps its look when it is moved.
Discord takes 10 files / 10 MB a message, so longer sets go out in parts and a bigger file is named, not sent.
"""
from __future__ import annotations

import html
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import structlog

from trading_intel.posts import registry, routes

log = structlog.get_logger(__name__)
PER_MESSAGE, DISCORD_MB = 10, 9.5
PICTURES = {".png", ".jpg", ".jpeg", ".webp"}


def to_markdown(t: str) -> str:
    """Telegram HTML -> Discord markdown."""
    t = re.sub(r"<pre[^>]*>(.*?)</pre>", lambda m: "```\n" + re.sub(r"<[^>]+>", "", m[1]).strip("\n") + "\n```", t, flags=re.S)
    t = re.sub(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', r"[\2](\1)", t, flags=re.S)
    for tag, mk in (("b", "**"), ("strong", "**"), ("i", "*"), ("em", "*"), ("u", "__"), ("s", "~~"), ("code", "`")):
        t = re.sub(rf"</?{tag}>", mk, t)
    return html.unescape(re.sub(r"</?[a-z][^<>]*>", "", t))


def to_html(t: str) -> str:
    """Discord markdown -> Telegram HTML."""
    t = html.escape(t, quote=False)
    t = re.sub(r"```\w*\n?(.*?)```", r"<pre>\1</pre>", t, flags=re.S)
    t = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"__(.+?)__", r"<u>\1</u>", t)
    t = re.sub(r"(?<![\w*])[*_]([^*_\n]+)[*_](?![\w*])", r"<i>\1</i>", t)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', t)


def to_discord(url: str, text: str, files: Sequence[Any], username: str) -> bool:
    from trading_intel.clients import discord

    ok, small, big = True, [], []
    for f in map(Path, files):
        if f.is_file():
            (small if f.stat().st_size <= DISCORD_MB * 1e6 else big).append(f)
    if big:
        text += "\n(" + ", ".join(f.name for f in big) + " is too big for Discord. It is on the NAS.)"
    if not small:
        return discord.raw_text(url, text, username)
    parts, size = [[]], 0.0
    for f in small:
        mb = f.stat().st_size / 1e6
        if parts[-1] and (len(parts[-1]) == PER_MESSAGE or size + mb > DISCORD_MB):
            parts.append([])
            size = 0.0
        parts[-1].append(f)
        size += mb
    lead = discord.chunks(text)                                  # a long text goes first, its last piece with the files
    for piece in lead[:-1]:
        ok = discord.raw_text(url, piece, username) and ok
    for i, part in enumerate(parts):
        ok = discord.raw_files(url, lead[-1] if i == 0 and lead else "", part, username) and ok
    return ok


def to_telegram(settings: Any, text: str, files: Sequence[Any]) -> bool:  # noqa: ANN401
    from trading_intel.clients.telegram import TelegramClient

    tg = TelegramClient(settings)
    fs = [Path(f) for f in files if Path(f).is_file()]
    pics, docs = [f for f in fs if f.suffix.lower() in PICTURES], [f for f in fs if f.suffix.lower() not in PICTURES]
    body, ok = to_html(text), True
    if body.strip() and (not pics or len(body) > 1000):
        ok, body = tg.raw_message(body), ""
    for i in range(0, len(pics), PER_MESSAGE):
        ok = tg.raw_album(pics[i:i + PER_MESSAGE], caption=body if i == 0 else "") and ok
    for f in docs:
        ok = tg.raw_document(f) and ok
    return ok


def fan_out(route: routes.Route, settings: Any, *, telegram: Callable[[], bool],  # noqa: ANN401
            discord: Callable[[str], bool]) -> bool:
    """Run the right sender for each channel. True when at least one took it (a caller that tries again after a
    failure must not post twice where it worked); the row's ``last_ok`` is True only when all did."""
    if not route.on or not route.to:
        log.info("posts.off", post=route.post)
        return False
    done = []
    for c in route.to:
        if c.kind == "telegram":
            good = telegram()
        elif c.kind == "discord":
            url = routes.secret(c.secret_name, settings)
            if not url:
                log.warning("posts.channel_has_no_address", post=route.post, channel=c.name, env_line=c.secret_name)
            good = bool(url) and discord(url)
        else:
            log.warning("posts.channel_cannot_receive", post=route.post, channel=c.name)
            good = False
        done.append(good)
    routes.record(route.post, ",".join(c.name for c in route.to), all(done))
    return any(done)


def shown_as(post: str, username: str = "") -> str:
    """Name on the Discord message: the caller's, else the post's own, else its title."""
    p = registry.BY_NAME.get(post)
    return username or ((p.sender or p.title) if p else "") or "trading-intel"


def send(post: str, text: str, files: Sequence[Any] = (), *, settings: Any = None) -> bool:  # noqa: ANN401
    """THE way to send a new post: name it, give Discord-style text and the files. The table decides the rest.
    A post that is switched off counts as done (True), so its job does not keep trying."""
    if settings is None:
        from trading_intel.config import get_settings

        settings = get_settings()
    r = routes.resolve(post)
    if r is None:
        log.error("posts.not_listed", post=post)
        return False
    if not r.on:
        log.info("posts.off", post=post)
        return True
    return fan_out(r, settings, telegram=lambda: to_telegram(settings, text, files),
                   discord=lambda url: to_discord(url, text, files, shown_as(post)))
