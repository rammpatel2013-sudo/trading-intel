"""Schwab option chain, read only (2026-12-22): used to CHECK our stored chain, never as a source (docs: data_sources).

``get_chain("SPY", d0, d1)`` -> {(expiry, strike, "C" / "P"): {bid, ask, oi}}; ``regular_last([...])`` -> {symbol: the
regular session's last price}. Both return {} on any problem (no login, network, odd reply) - a check that can't run
says so, it never fails a job."""
from __future__ import annotations

from datetime import date
from typing import Any

import httpx
import structlog

from trading_intel.clients.schwab_auth import SchwabAuth, SchwabAuthError
from trading_intel.clients.schwab_quotes import QUOTES_URL, _num

log = structlog.get_logger(__name__)
CHAINS_URL = "https://api.schwabapi.com/marketdata/v1/chains"


def parse_chain(js: Any) -> dict[tuple[date, float, str], dict[str, float | None]]:
    out: dict = {}
    if not isinstance(js, dict) or js.get("status") != "SUCCESS":
        return out
    for side, cp in (("callExpDateMap", "C"), ("putExpDateMap", "P")):
        for exp, strikes in (js.get(side) or {}).items():
            try:
                e = date.fromisoformat(str(exp).split(":")[0])
            except ValueError:
                continue
            for k, lst in (strikes or {}).items():
                for o in lst or []:
                    if not o.get("nonStandard"):
                        out[(e, float(k), cp)] = {"bid": _num(o.get("bid")), "ask": _num(o.get("ask")), "oi": _num(o.get("openInterest"))}
    return out


def parse_regular(js: Any) -> dict[str, float]:
    out = {}
    for sym, row in js.items() if isinstance(js, dict) else ():
        v = _num(((row or {}).get("regular") or {}).get("regularMarketLastPrice")) if isinstance(row, dict) else None
        if v:
            out[str(sym).upper().replace("/", "-")] = v
    return out


def _get(auth: SchwabAuth, url: str, params: dict) -> Any:
    try:
        with httpx.Client(timeout=30.0) as http:
            r = http.get(url, params=params, headers={"Authorization": f"Bearer {auth.access_token()}"})
            r.raise_for_status()
            return r.json()
    except (SchwabAuthError, httpx.HTTPError, ValueError) as exc:
        log.warning("schwab_chain.unreachable", url=url.rsplit("/", 1)[-1], error=str(exc)[:120])
        return None


def get_chain(auth: SchwabAuth, symbol: str, d0: date, d1: date, strikes: int = 30) -> dict:
    return parse_chain(_get(auth, CHAINS_URL, {"symbol": symbol, "strikeCount": strikes, "fromDate": d0.isoformat(),
                                               "toDate": d1.isoformat()}))


def regular_last(auth: SchwabAuth, symbols: list[str]) -> dict[str, float]:
    return parse_regular(_get(auth, QUOTES_URL, {"symbols": ",".join(symbols), "fields": "quote,regular"}))
