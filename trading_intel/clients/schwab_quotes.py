"""Schwab Market Data: read-only equity quotes (ADR-010). Quotes endpoint only - no account/order/trader API.

``get_quotes(["SPY", "AMZN"])`` -> ``{"SPY": {last, bid, ask, close, ts}}``. It never raises: no login, an
expired login, a network error or a bad symbol just leaves that symbol (or everything) out, so the caller
falls back to end-of-day prices. Tokens come from ``clients/schwab_auth.SchwabAuth`` (NAS token file).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx
import structlog

from trading_intel.clients.schwab_auth import SchwabAuth, SchwabAuthError

log = structlog.get_logger(__name__)

QUOTES_URL = "https://api.schwabapi.com/marketdata/v1/quotes"  # read-only market data
TIMEOUT = 5.0
BATCH = 100  # symbols per request


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _ts(ms: Any) -> str | None:
    n = _num(ms)
    return datetime.fromtimestamp(n / 1000, timezone.utc).isoformat(timespec="seconds") if n else None


def parse_quotes(payload: Any) -> dict[str, dict[str, Any]]:
    """Schwab quotes JSON -> {symbol: {last, bid, ask, close, ts}}; entries without a last price are dropped.
    2026-12-12 (D18 price owner): futures ('/ESH27') kept too, for the calculated live price after the close."""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(payload, dict):
        return out
    for sym, row in payload.items():
        q = row.get("quote") if isinstance(row, dict) else None
        if not isinstance(q, dict) or row.get("assetMainType", "EQUITY") not in ("EQUITY", "ETF", "INDEX", "FUTURE"):
            continue
        last = _num(q.get("lastPrice"))
        if last is None:
            continue
        out[str(sym).upper()] = {
            "last": last,
            "bid": _num(q.get("bidPrice")),
            "ask": _num(q.get("askPrice")),
            "close": _num(q.get("closePrice")),
            "ts": _ts(q.get("quoteTime") or q.get("tradeTime")),
        }
    return out


MARKET_BATCH = 200  # symbols per request for the whole-market pull (2026-12-22 probe: 200 answered in 0.3 s, 500 refused)


def to_schwab(sym: str) -> str:
    """Our BRK-B is Schwab's BRK/B."""
    return sym.replace("-", "/")


def parse_market(payload: Any) -> dict[str, dict[str, Any]]:
    """Schwab quotes JSON -> {our symbol: {last, open, high, low, close, vol, t}} for the whole-market scan.
    ``close`` = yesterday's close; ``t`` = epoch ms of the last trade."""
    out: dict[str, dict[str, Any]] = {}
    for sym, row in payload.items() if isinstance(payload, dict) else ():
        q = row.get("quote") if isinstance(row, dict) else None
        if not isinstance(q, dict) or _num(q.get("lastPrice")) is None:
            continue
        out[str(sym).upper().replace("/", "-")] = {
            "last": _num(q.get("lastPrice")), "open": _num(q.get("openPrice")), "high": _num(q.get("highPrice")),
            "low": _num(q.get("lowPrice")), "close": _num(q.get("closePrice")), "vol": _num(q.get("totalVolume")),
            "t": _num(q.get("tradeTime"))}
    return out


def get_market(symbols: list[str], *, auth: SchwabAuth, http: httpx.Client, batch: int = MARKET_BATCH,
               timeout: float = 15.0) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """One pull of the whole list, one request at a time. Returns (quotes, {answer: requests}) so the caller sees every
    refusal. Stops at the first "slow down" (429): the live price feed shares this login."""
    out: dict[str, dict[str, Any]] = {}
    seen: dict[str, int] = {}
    head = {"Authorization": f"Bearer {auth.access_token()}", "Accept": "application/json"}
    for i in range(0, len(symbols), batch):
        try:
            r = http.get(QUOTES_URL, params={"symbols": ",".join(to_schwab(s) for s in symbols[i:i + batch]),
                                             "fields": "quote", "indicative": "false"}, headers=head, timeout=timeout)
            code = str(r.status_code)
            if r.status_code == 200:
                out.update(parse_market(r.json()))
        except (httpx.HTTPError, ValueError) as exc:
            code = type(exc).__name__
        seen[code] = seen.get(code, 0) + 1
        if code == "429":
            break
    return out, seen


def get_quotes(
    symbols: list[str], *, auth: SchwabAuth | None = None, http: httpx.Client | None = None
) -> dict[str, dict[str, Any]]:
    """Live equity quotes, or {} / fewer symbols when Schwab is unavailable. Never raises."""
    syms = sorted({s.strip().upper() for s in symbols if s and s.strip()})
    if not syms:
        return {}
    own = http is None
    client = http or httpx.Client()
    try:
        if auth is None:
            from trading_intel.config import get_settings

            s = get_settings()
            auth = SchwabAuth(
                s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                s.SCHWAB_TOKEN_PATH, http=client,
            )  # fmt: skip
        if not auth.configured:
            log.info("schwab_quotes.not_configured")
            return {}
        try:
            token = auth.access_token()
        except SchwabAuthError as exc:
            log.info("schwab_quotes.no_token", needs_login=exc.needs_login)
            return {}
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(syms), BATCH):
            chunk = syms[i : i + BATCH]
            try:
                r = client.get(
                    QUOTES_URL,
                    params={"symbols": ",".join(chunk), "fields": "quote", "indicative": "false"},
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    timeout=TIMEOUT,
                )
            except httpx.HTTPError as exc:
                log.warning("schwab_quotes.http_error", err=type(exc).__name__)
                continue
            if r.status_code != 200:
                log.warning("schwab_quotes.status", status=r.status_code)
                continue
            try:
                out.update(parse_quotes(r.json()))
            except ValueError:
                log.warning("schwab_quotes.not_json")
        return out
    except Exception as exc:  # noqa: BLE001 - the price feed must never break the tab
        log.warning("schwab_quotes.failed", err=type(exc).__name__)
        return {}
    finally:
        if own:
            client.close()
