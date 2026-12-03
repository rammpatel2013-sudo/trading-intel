"""schwab_fop_probe - created 2026-12-03. READ-ONLY. Finds how Schwab names/serves ES futures OPTIONS (symbol format, OI, volume, mark).

GET only: /quotes with candidate option symbols, /instruments symbol-search, and the 400 error text from /chains.
Prints status codes and which fields carry values. Never prints a token. Writes nothing.
Run on the NAS: run_job.sh schwab_fop_probe  (log ~/ti_schwab_fop_probe.log)
"""
from __future__ import annotations

import sys

import httpx

BASE = "https://api.schwabapi.com/marketdata/v1"
CANDS = ["./OESZ26C7400", "./OESZ26P7400", "./OESZ26C7450", "./OESZ26C7500", "./OEW1Z26C7400", "./OEW2Z26C7400",
         "./OEW3Z26C7400", "./OEW4Z26C7400", "./OESH27C7400", "./EW1Z26C7400", "./ESZ26C7400", "/OESZ26C7400"]


def _get(http, token, path, params):
    r = http.get(BASE + path, params=params, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}, timeout=15.0)
    try:
        return r.status_code, r.json(), r.text[:200]
    except ValueError:
        return r.status_code, None, r.text[:200]


def main(argv=None) -> int:
    from trading_intel.clients.schwab_auth import SchwabAuth, SchwabAuthError
    from trading_intel.config import get_settings

    s = get_settings()
    with httpx.Client() as http:
        auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL, s.SCHWAB_TOKEN_PATH, http=http)
        try:
            token = auth.access_token()
        except SchwabAuthError as exc:
            print(f"FOP: no usable Schwab login (needs_login={exc.needs_login})")
            return 0
        code, _js, txt = _get(http, token, "/chains", {"symbol": "/ESZ26"})
        print(f"FOP chains /ESZ26 bare: HTTP {code}; {txt!r}")
        for sym in CANDS:
            code, js, txt = _get(http, token, "/quotes", {"symbols": sym, "fields": "quote,reference"})
            row = js.get(sym) if isinstance(js, dict) else None
            if isinstance(row, dict):
                q = row.get("quote") or {}
                ref = row.get("reference") or {}
                print(f"FOP quote {sym}: HTTP {code}; type={row.get('assetMainType')}/{row.get('assetSubType')}; "
                      f"bid={q.get('bidPrice')} ask={q.get('askPrice')} last={q.get('lastPrice')} mark={q.get('mark')} "
                      f"OI={q.get('openInterest')} vol={q.get('totalVolume')} strike={ref.get('strikePrice')} "
                      f"expiry={ref.get('expirationDate') or ref.get('futureExpirationDate')} qkeys={sorted(q)[:14]}")
            else:
                print(f"FOP quote {sym}: HTTP {code}; no row; {txt[:90]!r}")
        for sym in ("./OES", "/ES", "ES", "./OESZ26"):
            for proj in ("symbol-search", "symbol-regex"):
                code, js, txt = _get(http, token, "/instruments", {"symbol": sym, "projection": proj})
                n = len(js.get("instruments", [])) if isinstance(js, dict) else None
                first = (js.get("instruments") or [{}])[0] if isinstance(js, dict) else {}
                print(f"FOP instruments {sym} {proj}: HTTP {code}; n={n}; first={ {k: first.get(k) for k in ('symbol','assetType','description')} }")
    return 0


if __name__ == "__main__":
    sys.exit(main())
