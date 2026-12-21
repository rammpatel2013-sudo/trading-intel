"""Telegram delivery — push digests / reports to a chat via a bot.

Mirrors ``clients/discord.py``: a bot token + chat_id from ``Settings`` and thin Bot API
calls. ``send_message`` pushes the digest text (HTML), ``send_document`` attaches the
report file (HTML / PDF). Degrades to a no-op (returns ``False``) when unconfigured, so a
missing token never breaks a job.

One-time setup: create a bot with ``@BotFather`` -> ``TELEGRAM_BOT_TOKEN``; message the
bot once and read the chat id from ``https://api.telegram.org/bot<token>/getUpdates`` ->
``TELEGRAM_CHAT_ID``. Both live in ``.env`` (rule 2 — secrets only in .env).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import structlog

from trading_intel.config import Settings
from trading_intel.posts import routes
from trading_intel.posts.routes import job_name

log = structlog.get_logger(__name__)

_API = "https://api.telegram.org/bot{token}/{method}"

# 2026-12-20: which posts are on and where they go = the ``post_routes`` table (trading_intel/posts/). The old
# MUTED_JOBS list and the TELEGRAM_MUTE / TELEGRAM_UNMUTE switches are gone: one place decides.


def is_muted(job: str | None = None) -> bool:
    """True when the table has this post switched off."""
    r = routes.resolve(job) if job is not None else routes.resolve(job_name())
    return r is not None and (not r.on or not r.to)


_MAX_TEXT = 4096  # Telegram sendMessage cap
_MAX_CAPTION = 1024


class TelegramClient:
    """Thin Telegram Bot API sender (message + document)."""

    def __init__(self, settings: Settings, post: str | None = None) -> None:
        # post = its name in post_routes; not given -> the name of the running job
        self._settings: Any = settings
        self._post = post
        # TELEGRAM_BOT_TOKEN is a SecretStr; unwrap it. Empty -> None -> no-op.
        token = getattr(settings, "TELEGRAM_BOT_TOKEN", None)
        if hasattr(token, "get_secret_value"):
            token = token.get_secret_value()
        self._token: str | None = token or None
        chat = getattr(settings, "TELEGRAM_CHAT_ID", None)
        self._chat_id: str | None = str(chat) if chat else None

    @property
    def enabled(self) -> bool:
        return bool(self._token and self._chat_id)

    def _route(self, raw: Any, text: str, files: list[Any]) -> bool:  # noqa: ANN401
        """Send where ``post_routes`` says: ``raw`` = this chat, or the same thing translated for Discord."""
        from trading_intel.posts import deliver

        key = self._post or job_name()
        if is_muted(key):
            log.info("telegram.muted", job=key)
            return False
        r = routes.resolve(key)
        if r is None:
            ok = raw()
            routes.record(key, "telegram", ok)
            return ok
        md = deliver.to_markdown(text)
        return deliver.fan_out(r, self._settings, telegram=raw,
                               discord=lambda url: deliver.to_discord(url, md, files, deliver.shown_as(key)))

    def send_message(self, text: str, *, parse_mode: str = "HTML", preview: bool = False) -> bool:
        """A text message (Telegram HTML), sent where the table says."""
        return self._route(lambda: self.raw_message(text, parse_mode=parse_mode, preview=preview), text, [])

    def send_document(self, path: str | Path, *, caption: str = "") -> bool:
        """One file with a caption, sent where the table says."""
        return self._route(lambda: self.raw_document(path, caption=caption), caption, [path])

    def send_photo(self, path: str | Path, *, caption: str = "") -> bool:
        """One picture with a caption, sent where the table says."""
        return self._route(lambda: self.raw_photo(path, caption=caption), caption, [path])

    def send_album(self, paths: list[str | Path], *, caption: str = "") -> bool:
        """2-10 pictures as one post, sent where the table says."""
        return self._route(lambda: self.raw_album(paths, caption=caption), caption, list(paths))

    def raw_message(self, text: str, *, parse_mode: str = "HTML", preview: bool = False) -> bool:
        """Send a text message (HTML by default). No-op + ``False`` if unconfigured."""
        if not self.enabled:
            log.debug("telegram.disabled")
            return False
        url = _API.format(token=self._token, method="sendMessage")
        payload = {
            "chat_id": self._chat_id,
            "text": text[:_MAX_TEXT],
            "parse_mode": parse_mode,
            "disable_web_page_preview": not preview,
        }
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(url, json=payload)
            ok = resp.status_code == 200
            if not ok:
                log.warning(
                    "telegram.send_message_failed", status=resp.status_code, body=resp.text[:200]
                )
            return ok
        except httpx.HTTPError as exc:
            log.warning("telegram.send_message_error", err=str(exc))
            return False

    def raw_document(self, path: str | Path, *, caption: str = "") -> bool:
        """Attach a file (the report HTML/PDF). No-op + ``False`` if unconfigured/missing."""
        p = Path(path)
        if not self.enabled or not p.is_file():
            return False
        url = _API.format(token=self._token, method="sendDocument")
        try:
            with httpx.Client(timeout=60.0) as client, p.open("rb") as fh:
                resp = client.post(
                    url,
                    data={"chat_id": self._chat_id, "caption": caption[:_MAX_CAPTION]},
                    files={"document": (p.name, fh)},
                )
            ok = resp.status_code == 200
            if not ok:
                log.warning(
                    "telegram.send_document_failed", status=resp.status_code, body=resp.text[:200]
                )
            return ok
        except (httpx.HTTPError, OSError) as exc:
            log.warning("telegram.send_document_error", err=str(exc))
            return False

    def raw_photo(self, path: str | Path, *, caption: str = "") -> bool:
        """Send an image (report PNG preview) so it renders inline in Telegram."""
        p = Path(path)
        if not self.enabled or not p.is_file():
            return False
        url = _API.format(token=self._token, method="sendPhoto")
        try:
            with httpx.Client(timeout=60.0) as client, p.open("rb") as fh:
                resp = client.post(
                    url,
                    data={"chat_id": self._chat_id, "caption": caption[:_MAX_CAPTION], "parse_mode": "HTML"},
                    files={"photo": (p.name, fh)},
                )
            ok = resp.status_code == 200
            if not ok:
                log.warning("telegram.send_photo_failed", status=resp.status_code, body=resp.text[:200])
            return ok
        except (httpx.HTTPError, OSError) as exc:
            log.warning("telegram.send_photo_error", err=str(exc))
            return False

    def raw_album(self, paths: list[str | Path], *, caption: str = "") -> bool:
        """Send 2-10 images as ONE album (sendMediaGroup), caption on the first image.

        2026-12-18, two-books card. One image falls back to ``raw_photo``."""
        ps = [Path(x) for x in paths if Path(x).is_file()][:10]
        if not self.enabled or not ps:
            return False
        if len(ps) == 1:
            return self.raw_photo(ps[0], caption=caption)
        media = [{"type": "photo", "media": f"attach://p{i}"} for i in range(len(ps))]
        media[0].update({"caption": caption[:_MAX_CAPTION], "parse_mode": "HTML"})
        url = _API.format(token=self._token, method="sendMediaGroup")
        handles = []
        try:
            handles = [p.open("rb") for p in ps]
            with httpx.Client(timeout=90.0) as client:
                resp = client.post(
                    url,
                    data={"chat_id": self._chat_id, "media": json.dumps(media)},
                    files={
                        f"p{i}": (p.name, fh)
                        for i, (p, fh) in enumerate(zip(ps, handles, strict=True))
                    },
                )
            ok = resp.status_code == 200
            if not ok:
                log.warning(
                    "telegram.send_album_failed", status=resp.status_code, body=resp.text[:200]
                )
            return ok
        except (httpx.HTTPError, OSError) as exc:
            log.warning("telegram.send_album_error", err=str(exc))
            return False
        finally:
            for fh in handles:
                fh.close()
