"""Schwab streamer + 1-minute history for futures (2026-12-10, ADR-010). Read-only market data.

Mithil 12/10: "we should have futures volume". The 12/10 probe (scripts/schwab_es_probe_20261210.py) measured:
* LEVELONE_FUTURES - one update about every 1 s per symbol, trades lumped together (~80 ES contracts per update);
  the last price sits on the bid or the ask ~93% of the time, so each update's volume can be called buy or sell.
* CHART_FUTURES - one finished 1-minute OHLCV bar per minute.
* /pricehistory - 1-minute bars for /ES back to the 18:00 open of the night before (a continuous front month).
* TIMESALE_FUTURES - refused ("Service not available"): Schwab has no per-trade tape.

Everything that talks to Schwab is here (CLAUDE.md rule 1); the collector (scripts/cvxmap/es_stream.py) gets plain
dicts back. Tokens come from ``schwab_auth.SchwabAuth``; nothing here logs or stores one.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime
from typing import Any

import httpx
import structlog

from trading_intel.errors import DataSourceError
from trading_intel.timeutils import EASTERN

log = structlog.get_logger(__name__)

PREF_URL = "https://api.schwabapi.com/trader/v1/userPreference"  # read-only: streamer login details
HIST_URL = "https://api.schwabapi.com/marketdata/v1/pricehistory"
TIMEOUT = 15.0

# LEVELONE_FUTURES field numbers (Schwab streamer guide) -> our names
L1_FIELDS = {"1": "bid", "2": "ask", "3": "last", "4": "bid_size", "5": "ask_size", "8": "total_volume",
             "9": "last_size", "10": "quote_ms", "11": "trade_ms"}
L1_REQUEST = "0,1,2,3,4,5,8,9,10,11"
BAR_REQUEST = "0,1,2,3,4,5,6"  # CHART_FUTURES: key, bar time ms, open, high, low, close, volume
# 2026-12-13 (Mithil: "why we r not finding volume from schwab ... not using it to full extent"): stock / ETF 1-minute
# bars WITH volume ride the same socket. CHART_EQUITY fields: 0 key, 1 sequence (minutes since 07:00), 2 open, 3 high,
# 4 low, 5 close, 6 volume, 7 bar time ms, 8 chart day. (2026-12-23: read one field off until today, so SPY / QQQ / IWM /
# DIA had the minute counter as open and the close as volume; stored rows: foundation_heal --stream.) OPTIONAL: a refused CHART_EQUITY subscription is logged, never stops ES/NQ.
EQ_BAR_REQUEST = "0,1,2,3,4,5,6,7,8"
OPTIONAL_SERVICES = {"CHART_EQUITY"}


class SchwabStreamError(DataSourceError):
    """Streamer login / subscription refused, or no streamer details for this app."""


def et_from_ms(ms: float | int | None) -> datetime | None:
    """Schwab epoch milliseconds -> naive Eastern wall clock (DB rule 5)."""
    if not isinstance(ms, (int, float)) or isinstance(ms, bool) or ms <= 0:
        return None
    return datetime.fromtimestamp(ms / 1000.0, EASTERN).replace(tzinfo=None)


def our_symbol(key: str) -> str:
    """Schwab key -> our symbol (DB rule 8): '/ES' -> 'ES', '/ESZ26' -> 'ESZ26', '$SPX' -> 'SPX', 'spy' -> 'SPY'."""
    return key.lstrip("/").lstrip("$").upper()


# ── REST ───────────────────────────────────────────────────────────────────────────────────────────────────
def _get(http: httpx.Client, token: str, url: str, params: dict | None = None) -> Any:
    try:
        r = http.get(url, params=params or {}, timeout=TIMEOUT,
                     headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise SchwabStreamError(f"Schwab GET failed: {type(exc).__name__}") from exc
    if r.status_code != 200:
        raise SchwabStreamError(f"Schwab GET {url.rsplit('/', 1)[-1]}: HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as exc:
        raise SchwabStreamError("Schwab reply was not JSON") from exc


def streamer_info(http: httpx.Client, token: str) -> dict:
    """The streamer socket URL + client ids (GET /userPreference)."""
    js = _get(http, token, PREF_URL)
    lst = (js or {}).get("streamerInfo") if isinstance(js, dict) else None
    if not lst:
        raise SchwabStreamError("userPreference has no streamerInfo (app needs the Accounts and Trading product)")
    si = lst[0]
    need = ("streamerSocketUrl", "schwabClientCustomerId", "schwabClientCorrelId", "schwabClientChannel",
            "schwabClientFunctionId")
    if any(not si.get(k) for k in need):
        raise SchwabStreamError("streamerInfo is missing a field")
    return si


def parse_candles(symbol: str, js: Any) -> list[dict]:
    """/pricehistory reply -> bars_1m rows (ts = naive Eastern bar start, source 'schwab')."""
    out = []
    for c in (js or {}).get("candles") or [] if isinstance(js, dict) else []:
        ts = et_from_ms(c.get("datetime"))
        if ts is None or c.get("close") is None:
            continue
        out.append({"symbol": symbol, "ts": ts, "source": "schwab", "open": c.get("open"), "high": c.get("high"),
                    "low": c.get("low"), "close": c.get("close"), "volume": c.get("volume")})
    return out


def equity_history_1m(http: httpx.Client, token: str, key: str) -> list[dict]:
    """Today's 1-minute bars for a stock / ETF incl. pre-market (one request; volume included)."""
    js = _get(http, token, HIST_URL, {"symbol": key, "periodType": "day", "period": 1, "frequencyType": "minute",
                                      "frequency": 1, "needExtendedHoursData": "true"})
    return parse_candles(our_symbol(key), js)


def price_history_1m(http: httpx.Client, token: str, key: str) -> list[dict]:
    """1-minute bars for a futures key since the last 18:00 open (one request)."""
    js = _get(http, token, HIST_URL, {"symbol": key, "periodType": "day", "period": 1,
                                      "frequencyType": "minute", "frequency": 1})
    return parse_candles(our_symbol(key), js)


# ── streamer messages ──────────────────────────────────────────────────────────────────────────────────────
def _req(si: dict, rid: int, service: str, command: str, params: dict) -> str:
    return json.dumps({"requests": [{
        "service": service, "requestid": str(rid), "command": command,
        "SchwabClientCustomerId": si["schwabClientCustomerId"], "SchwabClientCorrelId": si["schwabClientCorrelId"],
        "parameters": params}]})


def login_msg(si: dict, token: str) -> str:
    return _req(si, 0, "ADMIN", "LOGIN", {"Authorization": token, "SchwabClientChannel": si["schwabClientChannel"],
                                          "SchwabClientFunctionId": si["schwabClientFunctionId"]})


def subs_msgs(si: dict, keys: Iterable[str], eq_keys: Iterable[str] = ()) -> list[str]:
    k = ",".join(keys)
    out = [_req(si, 1, "LEVELONE_FUTURES", "SUBS", {"keys": k, "fields": L1_REQUEST}),
           _req(si, 2, "CHART_FUTURES", "SUBS", {"keys": k, "fields": BAR_REQUEST})]
    eq = ",".join(eq_keys)
    if eq:
        out.append(_req(si, 3, "CHART_EQUITY", "SUBS", {"keys": eq, "fields": EQ_BAR_REQUEST}))
    return out


def parse_message(raw: str | bytes) -> list[dict]:
    """One streamer frame -> events: {'kind': 'resp'|'l1'|'bar'|'notify', ...}. Unknown content is skipped."""
    try:
        m = json.loads(raw)
    except (ValueError, TypeError):
        return []
    out: list[dict] = []
    for r in m.get("response") or []:
        c = r.get("content") or {}
        out.append({"kind": "resp", "service": r.get("service"), "command": r.get("command"),
                    "code": c.get("code"), "msg": c.get("msg")})
    for d in m.get("data") or []:
        svc = d.get("service")
        for c in d.get("content") or []:
            key = c.get("key")
            if not key:
                continue
            if svc == "LEVELONE_FUTURES":
                f = {name: c[num] for num, name in L1_FIELDS.items() if num in c}
                out.append({"kind": "l1", "symbol": our_symbol(key), "fields": f})
            elif svc == "CHART_FUTURES":
                ts = et_from_ms(c.get("1"))
                if ts is not None and c.get("5") is not None:
                    out.append({"kind": "bar", "row": {"symbol": our_symbol(key), "ts": ts, "source": "schwab",
                                                       "open": c.get("2"), "high": c.get("3"), "low": c.get("4"),
                                                       "close": c.get("5"), "volume": c.get("6")}})
            elif svc == "CHART_EQUITY":
                ts = et_from_ms(c.get("7"))
                if ts is not None and c.get("5") is not None:
                    out.append({"kind": "eqbar", "row": {"symbol": our_symbol(key), "ts": ts, "source": "schwab",
                                                         "open": c.get("2"), "high": c.get("3"), "low": c.get("4"),
                                                         "close": c.get("5"), "volume": c.get("6")}})
    if m.get("notify"):
        out.append({"kind": "notify"})
    return out


async def stream(si: dict, token: str, keys: list[str], on_events: Callable[[list[dict]], Awaitable[bool]],
                 *, recv_timeout: float = 30.0, eq_keys: Iterable[str] = ()) -> None:
    """Log in, subscribe, and hand every frame's events to ``on_events`` until it returns False.

    Raises ``SchwabStreamError`` on a refused login/subscription or a silent socket; the caller reconnects."""
    import websockets  # shipped in the image via uvicorn[standard]

    async with websockets.connect(si["streamerSocketUrl"], max_size=2**22, ping_interval=20) as ws:
        await ws.send(login_msg(si, token))
        for ev in parse_message(await ws.recv()):
            if ev["kind"] == "resp" and ev["command"] == "LOGIN" and ev["code"] != 0:
                raise SchwabStreamError(f"streamer login refused: code {ev['code']}")
        for msg in subs_msgs(si, keys, eq_keys):
            await ws.send(msg)
        log.info("schwab_stream.subscribed", keys=keys)
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=recv_timeout)
            except TimeoutError as exc:
                raise SchwabStreamError(f"no streamer data for {recv_timeout:.0f} s") from exc
            evs = parse_message(raw)
            subs = [e for e in evs if e["kind"] == "resp" and e["command"] == "SUBS" and e["code"] not in (0, None)]
            for e in subs:
                if e["service"] in OPTIONAL_SERVICES:   # 2026-12-13: an optional extra never stops the feed
                    log.warning("schwab_stream.optional_refused", service=e["service"], code=e["code"], msg=e["msg"])
                    evs.append({"kind": "optional_refused", "service": e["service"], "code": e["code"]})
            bad = [e for e in subs if e["service"] not in OPTIONAL_SERVICES]
            if bad:
                raise SchwabStreamError(f"subscription refused: {bad[0]['service']} code {bad[0]['code']}")
            if not await on_events(evs):
                return
