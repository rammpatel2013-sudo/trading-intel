"""Phone login server (ADR-010): routes, one-time state, the full login round trip over HTTP."""

from __future__ import annotations

import http.client
import importlib.util
import threading
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from trading_intel.clients.schwab_auth import SchwabAuth

_SPEC = importlib.util.spec_from_file_location(
    "schwab_login_server",
    Path(__file__).resolve().parents[1] / "scripts" / "schwab_login_server.py",
)
srv = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(srv)

CB = "https://cockpit.example.ts.net/schwab/callback"


def test_route_with_and_without_prefix():
    assert srv.route("/schwab") == "home" and srv.route("/") == "home"
    assert srv.route("/schwab/login") == "login" and srv.route("/login") == "login"
    assert srv.route("/schwab/callback?code=x&state=y") == "callback"
    assert srv.route("/callback/") == "callback"


def test_state_is_one_time_and_expires():
    now = [0.0]
    book = srv.StateBook(ttl_s=10, clock=lambda: now[0])
    s = book.new()
    assert book.take(s) and not book.take(s)
    s2 = book.new()
    now[0] = 11
    assert not book.take(s2)
    assert not book.take("forged")


@pytest.fixture()
def running(tmp_path):
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"access_token": "A", "refresh_token": "R", "expires_in": 1800}
        )

    auth = SchwabAuth(
        "key",
        "secret",
        CB,
        tmp_path / "tok.json",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        now=lambda: datetime(2026, 12, 6, 18, 2),
    )
    sent: list[str] = []
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), srv.make_handler(auth, srv.StateBook(), sent.append)
    )
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield server.server_address[1], sent, tmp_path
    server.shutdown()


def _get(port: int, path: str) -> http.client.HTTPResponse:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", path)
    return c.getresponse()


def test_full_phone_round_trip(running):
    port, sent, tmp = running
    home = _get(port, "/schwab")
    assert home.status == 200 and b"No Schwab login yet" in home.read()

    login = _get(port, "/schwab/login")
    assert login.status == 302
    state = parse_qs(urlsplit(login.getheader("Location")).query)["state"][0]

    done = _get(port, f"/schwab/callback?code=C0DE%40&state={state}")
    assert done.status == 200 and b"Done" in done.read()
    assert sent == ["✅ Schwab connected - good until Sun Dec 13, 6:02 PM ET."]
    assert (tmp / "tok.json").is_file()

    again = _get(port, f"/schwab/callback?code=C0DE%40&state={state}")  # replay refused
    assert again.status == 400 and b"already used" in again.read()
    assert b"Good until Sun Dec 13, 6:02 PM ET" in _get(port, "/schwab/").read()


def test_forged_or_cancelled_callback_saves_nothing(running):
    port, sent, tmp = running
    assert _get(port, "/schwab/callback?code=X&state=forged").status == 400
    assert _get(port, "/schwab/callback?error=access_denied").status == 400
    assert sent == [] and not (tmp / "tok.json").exists()
    assert _get(port, "/schwab/healthz").read() == b"ok"
