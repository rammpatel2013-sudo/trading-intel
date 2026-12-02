"""Schwab OAuth for the market-data API: token store + the phone login (2026-12-02).

Schwab's refresh token lives 7 days and code cannot renew it - only a new browser login
issues one (Schwab API team; every client library documents the same hard cap). This module:

* keeps the 30-minute access token fresh from the refresh token (``access_token()``), and
* runs the browser login: ``authorize_url()`` -> Schwab -> our callback -> ``exchange_code()``.

The callback runs on the NAS behind Tailscale (``scripts/schwab_login_server.py``), so the weekly
login is done from the phone. The Sunday nudge is ``scheduler/jobs/schwab_token_check.py``.
ADR-010. Plain httpx, no schwabdev (rule 1: vendor calls stay in ``clients/``).
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import httpx
import structlog

from trading_intel.errors import DataSourceError
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

AUTH_URL = "https://api.schwabapi.com/v1/oauth/authorize"
TOKEN_URL = "https://api.schwabapi.com/v1/oauth/token"  # noqa: S105 - a URL, not a secret
REFRESH_LIFE = timedelta(days=7)  # hard cap, set by Schwab
ACCESS_MARGIN = timedelta(seconds=60)  # refresh the access token a minute early


class SchwabAuthError(DataSourceError):
    """A Schwab login / token problem. ``needs_login``: only a new browser login fixes it."""

    def __init__(self, msg: str, *, needs_login: bool = False) -> None:
        super().__init__(msg)
        self.needs_login = needs_login


@dataclass(frozen=True)
class TokenStatus:
    """Where the 7-day login stands. Times are naive Eastern (``timeutils``)."""

    has_token: bool
    refresh_expires_at: datetime | None = None
    left: timedelta | None = None

    @property
    def expired(self) -> bool:
        return not self.has_token or self.left is None or self.left <= timedelta(0)


def login_url_from_callback(callback_url: str) -> str:
    """``https://host/schwab/callback`` -> ``https://host/schwab/login`` ("" if not that shape)."""
    base = callback_url.rstrip("/")
    if not base.startswith("https://") or not base.endswith("/callback"):
        return ""
    return base[: -len("/callback")] + "/login"


def good_until_text(when: datetime | None) -> str:
    """``Sun Dec 6, 6:02 PM ET`` (the phone-facing wording)."""
    if when is None:
        return "-"
    hour = when.strftime("%I").lstrip("0") or "12"
    return f"{when.strftime('%a %b')} {when.day}, {hour}:{when.strftime('%M %p')} ET"


class SchwabAuth:
    """Schwab OAuth: build the login link, swap the code for tokens, keep the access token fresh."""

    def __init__(
        self,
        app_key: str,
        app_secret: str,
        callback_url: str,
        token_path: str | Path,
        *,
        http: httpx.Client,
        now: Callable[[], datetime] = eastern_now,
    ) -> None:
        self._key = app_key
        self._secret = app_secret
        self._callback = callback_url
        self._path = Path(token_path)
        self._http = http
        self._now = now

    @property
    def configured(self) -> bool:
        return bool(self._key and self._secret and self._callback)

    @property
    def callback_url(self) -> str:
        return self._callback

    # ── the browser login ──────────────────────────────────────────────
    def authorize_url(self, state: str) -> str:
        """Schwab's login page; it sends the browser back to ``callback_url`` with ``?code=``."""
        query = {
            "response_type": "code",
            "client_id": self._key,
            "redirect_uri": self._callback,
            "state": state,
        }
        return f"{AUTH_URL}?{urlencode(query)}"

    def exchange_code(self, code: str) -> TokenStatus:
        """Swap the one-time login code for tokens (it dies within about 30 s) and save them."""
        data = self._post(
            {"grant_type": "authorization_code", "code": code, "redirect_uri": self._callback}
        )
        if not data.get("refresh_token"):
            raise SchwabAuthError("Schwab login reply had no refresh token", needs_login=True)
        now = self._now()
        self._save(
            {
                "access_token": data["access_token"],
                "refresh_token": data["refresh_token"],
                "access_expires_at": _iso(now + _expires_in(data)),
                "refresh_issued_at": _iso(now),
            }
        )
        status = self.status()
        log.info("schwab.login_ok", good_until=good_until_text(status.refresh_expires_at))
        return status

    # ── day-to-day use ─────────────────────────────────────────────────
    def access_token(self) -> str:
        """A valid access token, refreshed from the refresh token when it is about to lapse."""
        tok = self._load()
        if tok is None:
            raise SchwabAuthError("no Schwab login yet", needs_login=True)
        now = self._now()
        if now >= _parse(tok["refresh_issued_at"]) + REFRESH_LIFE:
            raise SchwabAuthError("Schwab weekly login expired", needs_login=True)
        if now < _parse(tok["access_expires_at"]) - ACCESS_MARGIN:
            return str(tok["access_token"])
        data = self._post({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
        tok["access_token"] = data["access_token"]
        tok["access_expires_at"] = _iso(now + _expires_in(data))
        # A refresh reply can repeat the refresh token, but its 7-day clock does NOT restart,
        # so refresh_issued_at is left alone.
        if data.get("refresh_token"):
            tok["refresh_token"] = data["refresh_token"]
        self._save(tok)
        return str(tok["access_token"])

    def status(self) -> TokenStatus:
        tok = self._load()
        if tok is None:
            return TokenStatus(has_token=False)
        expires = _parse(tok["refresh_issued_at"]) + REFRESH_LIFE
        return TokenStatus(has_token=True, refresh_expires_at=expires, left=expires - self._now())

    # ── internals ──────────────────────────────────────────────────────
    def _post(self, form: dict[str, str]) -> dict:
        basic = base64.b64encode(f"{self._key}:{self._secret}".encode()).decode()
        try:
            resp = self._http.post(
                TOKEN_URL, data=form, headers={"Authorization": f"Basic {basic}"}, timeout=20.0
            )
        except httpx.HTTPError as exc:
            raise SchwabAuthError(f"Schwab token call failed ({type(exc).__name__})") from exc
        if resp.status_code != 200:
            # 400/401 = the code or refresh token was refused -> only a new login helps
            log.warning("schwab.token_http", status=resp.status_code, body=resp.text[:200])
            raise SchwabAuthError(
                f"Schwab refused the token call (HTTP {resp.status_code})",
                needs_login=resp.status_code in (400, 401),
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise SchwabAuthError("Schwab token reply was not JSON") from exc
        if not isinstance(data, dict) or not data.get("access_token"):
            raise SchwabAuthError("Schwab token reply had no access token")
        return data

    def _load(self) -> dict | None:
        if not self._path.is_file():
            return None
        try:
            tok = json.loads(self._path.read_text(encoding="utf-8"))
            _parse(tok["refresh_issued_at"])
            _parse(tok["access_expires_at"])
            return tok if tok.get("refresh_token") else None
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("schwab.token_file_unreadable", path=str(self._path))
            return None

    def _save(self, tok: dict) -> None:
        """Write atomically and owner-only, so a crash never leaves half a token file."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(self._path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(tok, fh)
        os.replace(tmp, self._path)


def _expires_in(data: dict) -> timedelta:
    try:
        return timedelta(seconds=int(data.get("expires_in", 1800)))
    except (TypeError, ValueError):
        return timedelta(seconds=1800)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(str(s))
