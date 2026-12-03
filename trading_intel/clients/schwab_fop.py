"""Schwab Market Data: ES futures + futures-option quotes (read-only, /quotes only). 2026-12-03.

Schwab names ES options ./<root><month><yy><C|P><strike> (./ESZ26C7400 quarterly, ./EW1Z26C7400 Friday week 1,
./E1AZ26C7400 Monday week 1 ...) and returns bid / ask / mark / last / openInterest / totalVolume per symbol. The chain
endpoint refuses futures, so we ask for symbols directly (invalid ones come back in errors.invalidSymbols). Never raises.
"""

from __future__ import annotations

from typing import Any

import httpx
import structlog

from trading_intel.clients.schwab_auth import SchwabAuth, SchwabAuthError

log = structlog.get_logger(__name__)
QUOTES_URL = "https://api.schwabapi.com/marketdata/v1/quotes"
BATCH = 100


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def parse_row(sym: str, row: Any) -> dict | None:
    """One /quotes entry -> {sym, kind, bid, ask, mark, last, oi, vol, strike, exp_ms}; None when it is not a usable quote."""
    if not isinstance(row, dict):
        return None
    q = row.get("quote") or {}
    ref = row.get("reference") or {}
    kind = row.get("assetMainType")
    exp_ms = _num(ref.get("expirationDate")) or _num(ref.get("futureExpirationDate")) or _num(q.get("expirationDate"))
    return {
        "sym": sym, "kind": kind, "bid": _num(q.get("bidPrice")), "ask": _num(q.get("askPrice")), "mark": _num(q.get("mark")),
        "last": _num(q.get("lastPrice")), "oi": _num(q.get("openInterest")), "vol": _num(q.get("totalVolume")),
        "strike": _num(ref.get("strikePrice")), "exp_ms": exp_ms,
    }


def get_rows(symbols: list[str], *, auth: SchwabAuth | None = None, http: httpx.Client | None = None, timeout: float = 12.0) -> tuple[dict[str, dict], bool]:
    """-> ({symbol: parsed row}, login_ok). Invalid symbols are simply absent."""
    syms = sorted({s for s in symbols if s})
    own = http is None
    client = http or httpx.Client()
    out: dict[str, dict] = {}
    try:
        if auth is None:
            from trading_intel.config import get_settings

            s = get_settings()
            auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL, s.SCHWAB_TOKEN_PATH, http=client)
        if not auth.configured:
            return {}, False
        try:
            token = auth.access_token()
        except SchwabAuthError:
            return {}, False
        for i in range(0, len(syms), BATCH):
            chunk = syms[i : i + BATCH]
            try:
                r = client.get(QUOTES_URL, params={"symbols": ",".join(chunk), "fields": "quote,reference"},
                               headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}, timeout=timeout)
                if r.status_code != 200:
                    log.warning("schwab_fop.status", status=r.status_code)
                    continue
                js = r.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("schwab_fop.http", err=type(exc).__name__)
                continue
            for sym, row in js.items():
                if sym == "errors":
                    continue
                p = parse_row(sym, row)
                if p:
                    out[sym] = p
        return out, True
    except Exception as exc:  # noqa: BLE001
        log.warning("schwab_fop.failed", err=type(exc).__name__)
        return out, bool(out)
    finally:
        if own:
            client.close()
