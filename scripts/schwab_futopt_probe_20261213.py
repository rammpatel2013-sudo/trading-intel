#!/usr/bin/env python
"""schwab_futopt_probe_20261213.py - one-off READ-ONLY probe (2026-12-13, replaces schwab_esopt_probe_20261210). Mithil 12/13 15:29
"yes to nq futures option, u can check now also" + 12/10 23:16 "Yes along with vix future":
can Schwab give E-mini S&P AND E-mini NASDAQ-100 (NQ) OPTIONS (the IB Whale's Feb 6900 / 7300 put spread) - price, volume, open interest - and
re-check VIX futures (probes #1 / #2 got nothing for /VX).

Tries, keeping Schwab's own reply each time:
  1. /quotes for ES option spellings (./ESG27P6900 = Schwab's documented futures-option format "./" root month year
     C/P strike, plus variants) and for /VXF27 /VXG27; full quote fields kept for anything that answers.
  2. /chains for /ES (futures chains are probably not served - recorded either way).
  3. 60 s of streamer: LEVELONE_FUTURES_OPTIONS for every ES option key + LEVELONE_FUTURES for /ES (control) and /VX.
Nothing is written to the DB. Result: scripts/cvxmap/data/schwab_futopt_probe.json (:8899/schwab_futopt_probe.json).
RUN (NAS): sudo bash .../scripts/nas/run_script.sh schwab_futopt_probe_20261213
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime

TI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TI)
os.chdir(TI)

import httpx  # noqa: E402

from trading_intel.clients import schwab_stream as ss  # noqa: E402
from trading_intel.clients.schwab_auth import SchwabAuth  # noqa: E402
from trading_intel.clients.schwab_quotes import QUOTES_URL  # noqa: E402
from trading_intel.config import get_settings  # noqa: E402

OUT = os.path.join(TI, "scripts", "cvxmap", "data", "schwab_futopt_probe.json")
CHAINS_URL = "https://api.schwabapi.com/marketdata/v1/chains"
INSTR_URL = "https://api.schwabapi.com/marketdata/v1/instruments"
# Feb 2027 = month code G (serial month on the March future); H = March quarterly; Z = Dec quarterly (12/18)
# month codes: Z = Dec (quarterly, 12/18), F = Jan, G = Feb (serial, on the March future), H = Mar (quarterly)
# ES ~7,065 and NQ ~26,350 on 12/11; ES strikes every 5, NQ every 10 near the money
ES_OPT = ["./ESZ26P7000", "./ESZ26C7100", "./ESF27P6900", "./ESG27P6900", "./ESG27P7300", "./ESH27P6900",
          "./ESZ6P7000", "./ESZ26P7000:XCME", "/ESZ26P7000", "./EWG27P6900"]
NQ_OPT = ["./NQZ26C26500", "./NQZ26P26000", "./NQF27C26500", "./NQG27P25500", "./NQH27P26000", "./NQH27C27000",
          "./NQZ6C26500", "./NQZ26C26500:XCME", "/NQZ26C26500", "./MNQZ26C26500", "./QNEZ26C26500"]
FUT_OPT = ES_OPT + NQ_OPT
VX = ["/VXF27", "/VXG27", "/VXF27:XCBF"]
CONTROL = ["/ESZ26", "/ESH27", "/NQZ26", "/NQH27"]


def raw_get(http: httpx.Client, token: str, url: str, params: dict) -> tuple[int, object]:
    r = http.get(url, params=params, timeout=20, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text[:300]


def quote(http: httpx.Client, token: str, sym: str) -> dict:
    code, js = raw_get(http, token, QUOTES_URL, {"symbols": sym, "fields": "quote,reference"})
    q = js.get(sym) if isinstance(js, dict) else None
    if q is None and isinstance(js, dict):
        q = next((v for k, v in js.items() if k != "errors"), None)
    qq = (q or {}).get("quote") or {}
    ok = bool(qq.get("lastPrice") or qq.get("closePrice") or qq.get("bidPrice") or qq.get("askPrice") or qq.get("mark"))
    return {"http": code, "ok": ok, "asset": (q or {}).get("assetMainType"), "quote": qq if ok else None,
            "reference": (q or {}).get("reference") if ok else None,
            "errors": None if ok else (js.get("errors") if isinstance(js, dict) else js)}


def main() -> int:
    s = get_settings()
    res: dict = {"run": datetime.now().isoformat(timespec="seconds"), "quotes": {}, "chains": {}, "instruments": {},
                 "stream": {}}
    with httpx.Client() as http:
        auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                          s.SCHWAB_TOKEN_PATH, http=http)
        token = auth.access_token()
        for sym in FUT_OPT + VX + CONTROL:
            res["quotes"][sym] = quote(http, token, sym)
            time.sleep(0.3)
        for label, params in (("/ES put 6900", {"symbol": "/ES", "contractType": "PUT", "strike": 6900}),
                              ("/ES all", {"symbol": "/ES", "strikeCount": 4}),
                              ("/ESH27", {"symbol": "/ESH27", "strikeCount": 4}),
                              ("/NQ all", {"symbol": "/NQ", "strikeCount": 4}),
                              ("/NQZ26", {"symbol": "/NQZ26", "strikeCount": 4})):
            code, js = raw_get(http, token, CHAINS_URL, params)
            res["chains"][label] = {"http": code, "status": js.get("status") if isinstance(js, dict) else None,
                                    "keys": list(js)[:8] if isinstance(js, dict) else None,
                                    "errors": js.get("errors") if isinstance(js, dict) else js}
            time.sleep(0.4)
        for sym, proj in (("ES", "symbol-search"), ("/ES", "symbol-search"), ("./ESG27.*", "symbol-regex"), ("NQ", "symbol-search"),
                          ("/NQ", "symbol-search"), ("./NQZ26.*", "symbol-regex")):
            code, js = raw_get(http, token, INSTR_URL, {"symbol": sym, "projection": proj})
            ins = (js or {}).get("instruments") if isinstance(js, dict) else None
            res["instruments"][f"{sym} {proj}"] = {"http": code, "n": len(ins or []),
                                                   "first": [(i.get("symbol"), i.get("assetType"), i.get("description"))
                                                             for i in (ins or [])[:8]],
                                                   "errors": None if ins else js}
            time.sleep(0.4)
        si = ss.streamer_info(http, token)
    st = {"opt_keys": FUT_OPT, "resp": [], "updates": {}, "samples": {}, "error": None}

    async def run_stream() -> None:
        import websockets

        async with websockets.connect(si["streamerSocketUrl"], max_size=2**22, ping_interval=20) as ws:
            await ws.send(ss.login_msg(si, token))
            st["resp"].append(json.loads(await ws.recv()).get("response"))
            fields = ",".join(str(i) for i in range(0, 41))
            await ws.send(ss._req(si, 1, "LEVELONE_FUTURES_OPTIONS", "SUBS", {"keys": ",".join(FUT_OPT), "fields": fields}))
            await ws.send(ss._req(si, 2, "LEVELONE_FUTURES", "SUBS", {"keys": "/ES,/NQ,/VXF27,/VXG27", "fields": fields}))
            t_end = time.time() + 60
            while time.time() < t_end:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=15)
                except TimeoutError:
                    st["resp"].append("15 s silence")
                    continue
                m = json.loads(raw)
                for r in m.get("response") or []:
                    st["resp"].append({"service": r.get("service"), "command": r.get("command"),
                                       "content": r.get("content")})
                for d in m.get("data") or []:
                    for c in d.get("content") or []:
                        k = f'{d.get("service")} {c.get("key")}'
                        st["updates"][k] = st["updates"].get(k, 0) + 1
                        if len(st["samples"].setdefault(k, [])) < 3:
                            st["samples"][k].append(c)

    try:
        asyncio.run(run_stream())
    except Exception as exc:  # noqa: BLE001 - a probe records every refusal
        st["error"] = str(exc)[:300]
    res["stream"] = st
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, default=str)
    short = {k: (v["ok"], v["http"], v["asset"],
                 {f: (v["quote"] or {}).get(f) for f in ("lastPrice", "mark", "totalVolume", "openInterest")}
                 if v["ok"] else str(v["errors"])[:70]) for k, v in res["quotes"].items()}
    print(json.dumps({"quotes": short, "chains": {k: (v["http"], v["status"]) for k, v in res["chains"].items()},
                      "instruments": {k: (v["http"], v["n"], v["first"][:3]) for k, v in res["instruments"].items()},
                      "stream_updates": st["updates"], "stream_error": st["error"]}, indent=1, default=str))
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
