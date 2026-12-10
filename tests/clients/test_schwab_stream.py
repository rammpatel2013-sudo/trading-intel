"""Schwab streamer + history client (2026-12-10): message builders, frame parsing, candles, errors. No network."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime

import httpx
import pytest

from trading_intel.clients import schwab_stream as ss

SI = {"streamerSocketUrl": "wss://x/ws", "schwabClientCustomerId": "C", "schwabClientCorrelId": "K",
      "schwabClientChannel": "N", "schwabClientFunctionId": "F"}


def test_symbol_and_time() -> None:
    assert ss.our_symbol("/ES") == "ES" and ss.our_symbol("/esz26") == "ESZ26"
    assert ss.et_from_ms(1796935860000) == datetime(2026, 12, 10, 15, 51)   # 20:51 UTC = 15:51 ET
    assert ss.et_from_ms(None) is None and ss.et_from_ms(0) is None and ss.et_from_ms(True) is None


def test_login_and_subs_messages() -> None:
    m = json.loads(ss.login_msg(SI, "TOKEN"))["requests"][0]
    assert m["service"] == "ADMIN" and m["command"] == "LOGIN" and m["parameters"]["Authorization"] == "TOKEN"
    assert m["SchwabClientCustomerId"] == "C" and m["parameters"]["SchwabClientChannel"] == "N"
    subs = [json.loads(x)["requests"][0] for x in ss.subs_msgs(SI, ["/ES", "/NQ"])]
    assert [s["service"] for s in subs] == ["LEVELONE_FUTURES", "CHART_FUTURES"]
    assert all(s["parameters"]["keys"] == "/ES,/NQ" for s in subs)


def test_parse_message_l1_bar_resp_notify() -> None:
    raw = json.dumps({
        "response": [{"service": "TIMESALE_FUTURES", "command": "SUBS", "content": {"code": 11, "msg": "nope"}}],
        "data": [{"service": "LEVELONE_FUTURES", "content": [{"key": "/ES", "1": 7066.75, "2": 7067.0, "3": 7067.0,
                                                                "8": 1789629, "9": 2, "99": "x"}, {"nokey": 1}]},
                 {"service": "CHART_FUTURES", "content": [{"key": "/ES", "1": 1796935860000, "2": 7070.5, "3": 7072,
                                                             "4": 7063.5, "5": 7064.5, "6": 6269}]}],
        "notify": [{"heartbeat": "1"}]})
    ev = ss.parse_message(raw)
    kinds = [e["kind"] for e in ev]
    assert kinds == ["resp", "l1", "bar", "notify"]
    assert ev[0]["code"] == 11 and ev[0]["service"] == "TIMESALE_FUTURES"
    assert ev[1]["symbol"] == "ES" and ev[1]["fields"] == {"bid": 7066.75, "ask": 7067.0, "last": 7067.0,
                                                           "total_volume": 1789629, "last_size": 2}
    bar = ev[2]["row"]
    assert bar["ts"] == datetime(2026, 12, 10, 15, 51) and bar["volume"] == 6269 and bar["source"] == "schwab"
    assert ss.parse_message("not json") == []


def test_parse_candles() -> None:
    js = {"candles": [{"open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10, "datetime": 1796935860000},
                      {"open": 1, "close": None, "datetime": 1796935860000}, {"close": 1}]}
    rows = ss.parse_candles("ES", js)
    assert len(rows) == 1 and rows[0]["ts"] == datetime(2026, 12, 10, 15, 51) and rows[0]["symbol"] == "ES"
    assert ss.parse_candles("ES", None) == [] and ss.parse_candles("ES", {"empty": True}) == []


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_streamer_info_and_history_over_mock_http() -> None:
    def ok(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("userPreference"):
            return httpx.Response(200, json={"streamerInfo": [SI]})
        assert req.url.params["symbol"] == "/ES" and req.url.params["frequencyType"] == "minute"
        return httpx.Response(200, json={"candles": [{"open": 1, "high": 1, "low": 1, "close": 1, "volume": 3,
                                                      "datetime": 1796935860000}]})

    with _client(ok) as http:
        assert ss.streamer_info(http, "T") == SI
        assert ss.price_history_1m(http, "T", "/ES")[0]["volume"] == 3

    with _client(lambda r: httpx.Response(200, json={"streamerInfo": []})) as http, pytest.raises(ss.SchwabStreamError):
        ss.streamer_info(http, "T")
    with _client(lambda r: httpx.Response(401, json={})) as http, pytest.raises(ss.SchwabStreamError):
        ss.price_history_1m(http, "T", "/ES")


class _FakeWS:
    def __init__(self, frames: list[str]) -> None:
        self.frames, self.sent = list(frames), []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a) -> None:
        return None

    async def send(self, m: str) -> None:
        self.sent.append(json.loads(m)["requests"][0]["command"])

    async def recv(self) -> str:
        if not self.frames:
            await asyncio.sleep(10)
        return self.frames.pop(0)


def _resp(cmd: str, code: int, svc: str = "ADMIN") -> str:
    return json.dumps({"response": [{"service": svc, "command": cmd, "content": {"code": code}}]})


def test_stream_logs_in_subscribes_and_stops(monkeypatch) -> None:
    import websockets

    l1 = json.dumps({"data": [{"service": "LEVELONE_FUTURES", "content": [{"key": "/ES", "3": 1.0}]}]})
    ws = _FakeWS([_resp("LOGIN", 0), _resp("SUBS", 0, "LEVELONE_FUTURES"), l1])
    monkeypatch.setattr(websockets, "connect", lambda *a, **k: ws)
    got = []

    async def on(evs):
        got.extend(evs)
        return not any(e["kind"] == "l1" for e in evs)

    asyncio.run(ss.stream(SI, "T", ["/ES"], on))
    assert ws.sent == ["LOGIN", "SUBS", "SUBS"] and got[-1]["kind"] == "l1"

    ws2 = _FakeWS([_resp("LOGIN", 3)])
    monkeypatch.setattr(websockets, "connect", lambda *a, **k: ws2)
    with pytest.raises(ss.SchwabStreamError):
        asyncio.run(ss.stream(SI, "T", ["/ES"], on))

    ws3 = _FakeWS([_resp("LOGIN", 0)])
    monkeypatch.setattr(websockets, "connect", lambda *a, **k: ws3)
    with pytest.raises(ss.SchwabStreamError):
        asyncio.run(ss.stream(SI, "T", ["/ES"], on, recv_timeout=0.05))
