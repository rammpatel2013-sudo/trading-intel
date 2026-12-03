"""Schwab quotes: fake HTTP, no network, no real tokens."""

from __future__ import annotations

import httpx

from trading_intel.clients.schwab_auth import SchwabAuthError
from trading_intel.clients.schwab_quotes import get_quotes, parse_quotes

OK = {
    "SPY": {"assetMainType": "EQUITY", "quote": {"lastPrice": 600.5, "bidPrice": 600.4, "askPrice": 600.6,
                                                  "closePrice": 598.0, "quoteTime": 1796000000000}},
    "AMZN": {"assetMainType": "EQUITY", "quote": {"lastPrice": 250.0, "closePrice": 248.0}},
    "ZZZZ": {"assetMainType": "EQUITY", "quote": {}},
}  # fmt: skip


class FakeAuth:
    configured = True

    def __init__(self, err: bool = False) -> None:
        self.err = err

    def access_token(self) -> str:
        if self.err:
            raise SchwabAuthError("expired", needs_login=True)
        return "fake-token"


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parse_drops_empty_and_shapes_fields():
    q = parse_quotes(OK)
    assert set(q) == {"SPY", "AMZN"}
    assert q["SPY"]["last"] == 600.5 and q["SPY"]["close"] == 598.0 and q["SPY"]["ts"].startswith("2026")
    assert q["AMZN"]["bid"] is None and q["AMZN"]["ts"] is None


def test_get_quotes_ok_sends_bearer_and_symbols():
    seen = {}

    def h(req):
        seen["auth"] = req.headers["authorization"]
        seen["syms"] = req.url.params["symbols"]
        seen["path"] = req.url.path
        return httpx.Response(200, json=OK)

    q = get_quotes(["spy", "AMZN", "spy"], auth=FakeAuth(), http=_client(h))
    assert q["SPY"]["last"] == 600.5
    assert seen["syms"] == "AMZN,SPY" and seen["auth"] == "Bearer fake-token"
    assert seen["path"] == "/marketdata/v1/quotes"


def test_no_login_returns_empty_without_calling_schwab():
    def h(req):
        raise AssertionError("must not call Schwab")

    assert get_quotes(["SPY"], auth=FakeAuth(err=True), http=_client(h)) == {}


def test_http_errors_return_empty():
    assert get_quotes(["SPY"], auth=FakeAuth(), http=_client(lambda r: httpx.Response(401))) == {}
    assert get_quotes(["SPY"], auth=FakeAuth(), http=_client(lambda r: httpx.Response(200, text="x"))) == {}

    def boom(req):
        raise httpx.ConnectTimeout("slow")

    assert get_quotes(["SPY"], auth=FakeAuth(), http=_client(boom)) == {}


def test_empty_symbols_and_unconfigured():
    assert get_quotes([], auth=FakeAuth()) == {}
    a = FakeAuth()
    a.configured = False
    assert get_quotes(["SPY"], auth=a, http=_client(lambda r: httpx.Response(200, json=OK))) == {}
