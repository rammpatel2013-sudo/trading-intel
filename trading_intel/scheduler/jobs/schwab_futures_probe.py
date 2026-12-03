"""schwab_futures_probe - created 2026-12-03. READ-ONLY feasibility test for an ES (E-mini S&P futures) option map.

Question: does Schwab Market Data give us (a) /ES futures quotes and (b) a futures OPTION chain with the fields a
gamma map needs (strike, bid/ask, open interest, volume, IV, delta/gamma)? It sends only GET requests to the
market-data quotes and chains endpoints, prints status codes and field names/counts, never a token, and writes nothing.

Run on the NAS:  sudo bash .../scripts/nas/run_job.sh schwab_futures_probe   (log: ~/ti_schwab_futures_probe.log)
"""

from __future__ import annotations

import sys

import httpx

BASE = "https://api.schwabapi.com/marketdata/v1"
FIELDS = ("openInterest", "totalVolume", "volatility", "delta", "gamma", "vega", "theta", "bid", "ask", "mark", "multiplier")


def _get(http: httpx.Client, token: str, path: str, params: dict) -> tuple[int, object]:
    r = http.get(BASE + path, params=params, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}, timeout=15.0)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, None


def _first_contract(chain: dict) -> dict | None:
    for side in ("callExpDateMap", "putExpDateMap"):
        for _exp, strikes in (chain.get(side) or {}).items():
            for _k, rows in strikes.items():
                if rows:
                    return rows[0]
    return None


def main(argv: list[str] | None = None) -> int:
    from trading_intel.clients.schwab_auth import SchwabAuth, SchwabAuthError
    from trading_intel.config import get_settings

    s = get_settings()
    with httpx.Client() as http:
        auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL, s.SCHWAB_TOKEN_PATH, http=http)
        try:
            token = auth.access_token()
        except SchwabAuthError as exc:
            print(f"PROBE: no usable Schwab login (needs_login={exc.needs_login})")
            return 0
        for sym in ("/ES", "/ESZ26"):
            code, js = _get(http, token, "/quotes", {"symbols": sym, "fields": "quote"})
            row = js.get(sym) if isinstance(js, dict) else None
            q = (row or {}).get("quote") if isinstance(row, dict) else None
            print(f"PROBE quotes {sym}: HTTP {code}; type={(row or {}).get('assetMainType') if row else None}; "
                  f"last={(q or {}).get('lastPrice')}; keys={sorted(js)[:3] if isinstance(js, dict) else None}")
        for sym in ("/ES", "/ESZ26", "$SPX"):
            code, js = _get(http, token, "/chains", {"symbol": sym, "contractType": "ALL", "strikeCount": 6, "includeUnderlyingQuote": "true"})
            if not isinstance(js, dict):
                print(f"PROBE chains {sym}: HTTP {code}; no json")
                continue
            calls = js.get("callExpDateMap") or {}
            nstr = sum(len(v) for v in calls.values())
            c = _first_contract(js)
            have = [f for f in FIELDS if c and c.get(f) not in (None, "NaN")] if c else []
            print(f"PROBE chains {sym}: HTTP {code}; status={js.get('status')}; expiries={len(calls)}; call strikes={nstr}; "
                  f"underlying={js.get('underlyingPrice')}; fields with values={have}")
            if not calls and code == 200:
                print(f"PROBE chains {sym}: reply keys={sorted(js)[:8]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
