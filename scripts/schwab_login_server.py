"""Phone login for the Schwab market-data API (2026-12-02, Mithil: "can i do it 100% from phone").

Runs on the NAS (``scripts/nas/run_schwab.sh``), published by Tailscale serve at
``https://cockpit.tailbb1c89.ts.net/schwab`` - tailnet only, never the LAN or the internet.

    /schwab            status page: "good until ...", big "Log in to Schwab" button
    /schwab/login      -> Schwab's login page (fresh one-time state)
    /schwab/callback   Schwab sends the phone back here with ?code=...; we swap it for tokens
                       at once (the code dies in about 30 s), save them, Telegram "good until"
    /schwab/healthz    "ok"

``SCHWAB_CALLBACK_URL`` in .env must equal the callback registered on the Schwab app, e.g.
``https://cockpit.tailbb1c89.ts.net/schwab/callback``. Works with or without Tailscale stripping
the ``/schwab`` prefix. ADR-010.

Run:  python scripts/schwab_login_server.py [--port 8182]
"""

from __future__ import annotations

import argparse
import html
import secrets
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import structlog

from trading_intel.clients.schwab_auth import (
    SchwabAuth,
    SchwabAuthError,
    TokenStatus,
    good_until_text,
)

log = structlog.get_logger(__name__)

STATE_TTL_S = 600  # a login link is good for 10 minutes, once


class StateBook:
    """One-time ``state`` values for the login round trip (stops a forged callback)."""

    def __init__(
        self, ttl_s: float = STATE_TTL_S, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._ttl = ttl_s
        self._clock = clock
        self._states: dict[str, float] = {}
        self._lock = threading.Lock()

    def new(self) -> str:
        state = secrets.token_urlsafe(24)
        with self._lock:
            now = self._clock()
            self._states = {s: t for s, t in self._states.items() if t > now}
            self._states[state] = now + self._ttl
        return state

    def take(self, state: str) -> bool:
        with self._lock:
            expires = self._states.pop(state, None)
        return expires is not None and expires > self._clock()


def route(path: str) -> str:
    """``/schwab/login?x=1`` and ``/login`` -> ``login``; ``/schwab`` and ``/`` -> ``home``."""
    p = urlsplit(path).path.rstrip("/")
    if p == "/schwab" or p.startswith("/schwab/"):
        p = p[len("/schwab") :]
    return p.strip("/") or "home"


def _page(title: str, body: str, *, tone: str = "") -> bytes:
    color = {"ok": "#1a7f37", "bad": "#cf222e", "warn": "#9a6700"}.get(tone, "#24292f")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>body{{font:20px/1.45 -apple-system,system-ui,sans-serif;margin:0;padding:28px 22px;
color:#24292f}}
h1{{font-size:28px;margin:0 0 14px;color:{color}}}p{{margin:0 0 16px}}
a.btn{{display:block;text-align:center;background:#0969da;color:#fff;text-decoration:none;
padding:18px;border-radius:12px;font-size:22px;font-weight:600;margin-top:22px}}
.muted{{color:#57606a;font-size:17px}}</style></head><body>{body}</body></html>""".encode()


def _status_lines(st: TokenStatus) -> tuple[str, str]:
    if not st.has_token:
        return "warn", "No Schwab login yet."
    if st.expired:
        return "bad", f"Schwab login expired {html.escape(good_until_text(st.refresh_expires_at))}."
    hours = int(st.left.total_seconds() // 3600) if st.left else 0
    left = f"{hours // 24}d {hours % 24}h left"
    return "ok", f"Good until {html.escape(good_until_text(st.refresh_expires_at))} ({left})."


def make_handler(
    auth: SchwabAuth, states: StateBook, notify: Callable[[str], object]
) -> type[BaseHTTPRequestHandler]:
    """Handler class bound to its collaborators (no module globals - CLAUDE.md DI rule)."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "schwab-login"

        def do_GET(self) -> None:
            name = route(self.path)
            if name == "healthz":
                self._send(200, b"ok", "text/plain")
            elif name == "home":
                self._home()
            elif name == "login":
                self._login()
            elif name == "callback":
                self._callback(parse_qs(urlsplit(self.path).query))
            else:
                self._send(404, _page("Not found", "<h1>Not found</h1>", tone="bad"))

        def _home(self) -> None:
            tone, line = _status_lines(auth.status())
            body = (
                f"<h1>Schwab data</h1><p>{line}</p>"
                '<a class="btn" href="/schwab/login">Log in to Schwab</a>'
                '<p class="muted">Log in once a week (Sunday). It takes about 20 seconds.</p>'
            )
            self._send(200, _page("Schwab data", body, tone=tone))

        def _login(self) -> None:
            if not auth.configured:
                body = (
                    "<h1>Not set up</h1>"
                    "<p>SCHWAB_APP_KEY / SECRET / CALLBACK_URL missing in .env.</p>"
                )
                self._send(500, _page("Not set up", body, tone="bad"))
                return
            self.send_response(302)
            self.send_header("Location", auth.authorize_url(states.new()))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def _callback(self, q: dict[str, list[str]]) -> None:
            code = (q.get("code") or [""])[0]
            state = (q.get("state") or [""])[0]
            if q.get("error") or not code:
                why = html.escape((q.get("error") or ["no code"])[0])
                self._fail(f"Schwab did not finish the login ({why}).")
                return
            if not states.take(state):
                self._fail("This login link is old or was already used.")
                return
            try:
                st = auth.exchange_code(code)
            except SchwabAuthError as exc:
                log.warning("schwab.callback_failed", err=str(exc))
                self._fail(html.escape(str(exc)) + ".")
                return
            until = good_until_text(st.refresh_expires_at)
            notify(f"✅ Schwab connected - good until {until}.")
            body = (
                f"<h1>Done ✅</h1><p>Schwab data is good until <b>{html.escape(until)}</b>.</p>"
                '<p class="muted">You can close this page.</p>'
            )
            self._send(200, _page("Schwab connected", body, tone="ok"))

        def _fail(self, why: str) -> None:
            button = '<a class="btn" href="/schwab/login">Try again</a>'
            body = f"<h1>Login not saved</h1><p>{why}</p>{button}"
            self._send(400, _page("Login not saved", body, tone="bad"))

        def _send(
            self, status: int, payload: bytes, ctype: str = "text/html; charset=utf-8"
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt: str, *args: object) -> None:
            # the query string carries the one-time login code - never write it to the log
            code = args[1] if len(args) > 1 else ""
            log.info("schwab.http", path=urlsplit(self.path).path, status=code)

    return Handler


def main(argv: list[str] | None = None) -> int:
    import httpx

    from trading_intel.clients.telegram import TelegramClient
    from trading_intel.config import get_settings

    ap = argparse.ArgumentParser(prog="schwab_login_server")
    # all interfaces INSIDE the container; Docker publishes it on the NAS as 127.0.0.1 only
    ap.add_argument("--host", default="0.0.0.0")  # noqa: S104
    ap.add_argument("--port", type=int, default=8182)
    a = ap.parse_args(argv)

    s = get_settings()
    auth = SchwabAuth(
        s.SCHWAB_APP_KEY,
        s.SCHWAB_APP_SECRET.get_secret_value(),
        s.SCHWAB_CALLBACK_URL,
        s.SCHWAB_TOKEN_PATH,
        http=httpx.Client(),
    )
    telegram = TelegramClient(s)
    handler = make_handler(auth, StateBook(), telegram.send_message)
    server = ThreadingHTTPServer((a.host, a.port), handler)
    log.info(
        "schwab.login_server_up",
        port=a.port,
        callback=s.SCHWAB_CALLBACK_URL,
        configured=auth.configured,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
