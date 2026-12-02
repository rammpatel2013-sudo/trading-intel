"""Schwab OAuth token store + login (ADR-010). No network: httpx.MockTransport."""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from trading_intel.clients.schwab_auth import (
    REFRESH_LIFE,
    SchwabAuth,
    SchwabAuthError,
    good_until_text,
    login_url_from_callback,
)

CB = "https://cockpit.example.ts.net/schwab/callback"
T0 = datetime(2026, 12, 6, 18, 2)


class Clock:
    def __init__(self, t: datetime) -> None:
        self.t = t

    def __call__(self) -> datetime:
        return self.t


def _auth(tmp_path, handler, clock=None):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return SchwabAuth("key", "secret", CB, tmp_path / "tok.json", http=http, now=clock or Clock(T0))


def _ok(**extra):
    def handler(req: httpx.Request) -> httpx.Response:
        body = {"access_token": "A1", "refresh_token": "R1", "expires_in": 1800, **extra}
        return httpx.Response(200, json=body)

    return handler


def test_authorize_url_carries_callback_and_state(tmp_path):
    url = _auth(tmp_path, _ok()).authorize_url("st8")
    q = parse_qs(urlsplit(url).query)
    assert url.startswith("https://api.schwabapi.com/v1/oauth/authorize?")
    assert q["client_id"] == ["key"] and q["redirect_uri"] == [CB] and q["state"] == ["st8"]


def test_exchange_code_saves_owner_only_token_and_7_day_clock(tmp_path):
    seen = {}

    def handler(req):
        seen["form"] = parse_qs(req.content.decode())
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(
            200, json={"access_token": "A1", "refresh_token": "R1", "expires_in": 1800}
        )

    auth = _auth(tmp_path, handler)
    st = auth.exchange_code("C0DE@")
    assert seen["form"]["grant_type"] == ["authorization_code"]
    assert seen["form"]["code"] == ["C0DE@"] and seen["form"]["redirect_uri"] == [CB]
    assert seen["auth"].startswith("Basic ")
    assert st.has_token and not st.expired
    assert st.refresh_expires_at == T0 + REFRESH_LIFE
    tok = json.loads((tmp_path / "tok.json").read_text())
    assert tok["refresh_token"] == "R1" and tok["refresh_issued_at"] == "2026-12-06T18:02:00"
    if os.name == "posix":
        assert stat.S_IMODE((tmp_path / "tok.json").stat().st_mode) == 0o600


def test_access_token_cached_then_refreshed_without_resetting_7_days(tmp_path):
    calls = []

    def handler(req):
        form = parse_qs(req.content.decode())
        calls.append(form["grant_type"][0])
        n = len(calls)
        return httpx.Response(
            200, json={"access_token": f"A{n}", "refresh_token": "R1", "expires_in": 1800}
        )

    clock = Clock(T0)
    auth = _auth(tmp_path, handler, clock)
    auth.exchange_code("c")
    assert auth.access_token() == "A1"  # still fresh: no call
    clock.t = T0 + timedelta(minutes=29, seconds=30)  # inside the 60 s margin
    assert auth.access_token() == "A2"
    assert calls == ["authorization_code", "refresh_token"]
    assert auth.status().refresh_expires_at == T0 + REFRESH_LIFE  # clock not reset


def test_expired_week_needs_login_without_calling_schwab(tmp_path):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(
            200, json={"access_token": "A", "refresh_token": "R", "expires_in": 1800}
        )

    clock = Clock(T0)
    auth = _auth(tmp_path, handler, clock)
    auth.exchange_code("c")
    clock.t = T0 + REFRESH_LIFE
    with pytest.raises(SchwabAuthError) as ei:
        auth.access_token()
    assert ei.value.needs_login and len(calls) == 1
    assert auth.status().expired


def test_refused_refresh_means_login(tmp_path):
    clock = Clock(T0)
    replies = iter(
        [
            httpx.Response(
                200, json={"access_token": "A", "refresh_token": "R", "expires_in": 1800}
            ),
            httpx.Response(400, json={"error": "invalid_grant"}),
        ]
    )
    auth = _auth(tmp_path, lambda req: next(replies), clock)
    auth.exchange_code("c")
    clock.t = T0 + timedelta(hours=2)
    with pytest.raises(SchwabAuthError) as ei:
        auth.access_token()
    assert ei.value.needs_login


def test_network_error_is_wrapped(tmp_path):
    def handler(req):
        raise httpx.ConnectError("down")

    with pytest.raises(SchwabAuthError) as ei:
        _auth(tmp_path, handler).exchange_code("c")
    assert not ei.value.needs_login and isinstance(ei.value.__cause__, httpx.ConnectError)


def test_no_or_broken_token_file(tmp_path):
    auth = _auth(tmp_path, _ok())
    assert not auth.status().has_token and auth.status().expired
    (tmp_path / "tok.json").write_text("{not json")
    assert not auth.status().has_token
    with pytest.raises(SchwabAuthError) as ei:
        auth.access_token()
    assert ei.value.needs_login


def test_helpers():
    assert login_url_from_callback(CB) == "https://cockpit.example.ts.net/schwab/login"
    assert login_url_from_callback("https://127.0.0.1") == ""
    assert good_until_text(datetime(2026, 12, 13, 18, 2)) == "Sun Dec 13, 6:02 PM ET"
    assert good_until_text(datetime(2026, 12, 13, 0, 5)) == "Sun Dec 13, 12:05 AM ET"
    assert good_until_text(None) == "-"
