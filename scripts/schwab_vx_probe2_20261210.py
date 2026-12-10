#!/usr/bin/env python
"""schwab_vx_probe2_20261210.py - one-off READ-ONLY probe #2 (2026-12-10 18:1x). Probe #1 got errors for /VX, /VXZ26,
/VXF27, /VXG27 (Schwab "errors" reply, text not kept). Mithil 18:06 sent the thinkorswim format /VX + month code + 2-digit
year. This tries every spelling we know (exchange tag :XCBF, 1-digit year, no slash) and keeps Schwab's own error text;
for any spelling that answers it pulls 1-minute history depth; 30 s of stream for /VXZ26, /VXF27, /VXMZ26 (+ /ES control). Nothing written to the DB.
Result: scripts/cvxmap/data/schwab_vx_probe2.json (:8899/schwab_vx_probe2.json).
RUN (NAS): sudo bash .../scripts/nas/run_script.sh schwab_vx_probe2_20261210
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

OUT = os.path.join(TI, "scripts", "cvxmap", "data", "schwab_vx_probe2.json")
SPELLINGS = ["/VXZ26", "/VXZ26:XCBF", "/VX:XCBF", "/VXZ6", "/VXZ6:XCBF", "VXZ26", "/VXF27:XCBF", "/VXF7",
             "/VXM", "/VXMZ26", "/VXMZ26:XCBF", "/ESZ26", "/ESZ26:XCME"]   # last two = known-good controls


def raw_get(http: httpx.Client, token: str, url: str, params: dict) -> tuple[int, object]:
    r = http.get(url, params=params, timeout=15, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text[:300]


def main() -> int:
    s = get_settings()
    res: dict = {"run": datetime.now().isoformat(timespec="seconds"), "quotes": {}, "history": {}, "stream": {}}
    good: list[str] = []
    with httpx.Client() as http:
        auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                          s.SCHWAB_TOKEN_PATH, http=http)
        token = auth.access_token()
        for sym in SPELLINGS:
            code, js = raw_get(http, token, QUOTES_URL, {"symbols": sym, "fields": "quote,reference"})
            q = js.get(sym) if isinstance(js, dict) else None
            if q is None and isinstance(js, dict):
                q = next((v for k, v in js.items() if k != "errors"), None)
            qq = (q or {}).get("quote") or {}
            ok = bool(qq.get("lastPrice") or qq.get("closePrice"))
            res["quotes"][sym] = {"http": code, "ok": ok, "keys": list(js)[:5] if isinstance(js, dict) else None,
                                  "last": qq.get("lastPrice"), "close": qq.get("closePrice"),
                                  "total_volume": qq.get("totalVolume"),
                                  "desc": ((q or {}).get("reference") or {}).get("description"),
                                  "errors": js.get("errors") if isinstance(js, dict) else js}
            if ok and not sym.startswith("/ES"):
                good.append(sym)
            time.sleep(0.3)
        for sym in good + ["/ESZ26"]:
            for label, params in (("1d_1min", {"periodType": "day", "period": 1, "frequencyType": "minute", "frequency": 1}),
                                  ("10d_1min", {"periodType": "day", "period": 10, "frequencyType": "minute", "frequency": 1})):
                code, js = raw_get(http, token, ss.HIST_URL, dict(params, symbol=sym))
                c = (js or {}).get("candles") or [] if isinstance(js, dict) else []
                res["history"][f"{sym} {label}"] = {"http": code, "n": len(c),
                                                    "first": str(ss.et_from_ms(c[0]["datetime"])) if c else None,
                                                    "last": str(ss.et_from_ms(c[-1]["datetime"])) if c else None,
                                                    "volume_sum": sum((x.get("volume") or 0) for x in c),
                                                    "errors": None if c else (js if not isinstance(js, dict) else js.get("errors") or js.get("empty"))}
                time.sleep(0.4)
        # the stream may serve contracts that /quotes refuses: always try the plain contract keys too (probe #1 streamed
        # only "/VX"); /ES keeps the socket busy so a silent VX key shows as 0 updates, not a time-out
        keys = list(dict.fromkeys(good[:2] + ["/VXZ26", "/VXF27", "/VXMZ26", "/VXZ26:XCBF", "/ES"]))
        st = {"keys": keys, "l1": {}, "bars": [], "resp": [], "error": None}
        t_end = time.time() + 30

        async def on_events(evs: list[dict]) -> bool:
            for e in evs:
                if e["kind"] == "resp":
                    st["resp"].append({k: e.get(k) for k in ("service", "command", "code", "msg")})
                elif e["kind"] == "l1":
                    st["l1"][e["symbol"]] = st["l1"].get(e["symbol"], 0) + 1
                elif e["kind"] == "bar":
                    st["bars"].append({"symbol": e["row"]["symbol"], "ts": str(e["row"]["ts"]), "volume": e["row"]["volume"]})
            return time.time() < t_end

        try:
            asyncio.run(ss.stream(ss.streamer_info(http, token), token, keys, on_events, recv_timeout=40.0))
        except Exception as exc:  # noqa: BLE001 - a probe records every refusal
            st["error"] = str(exc)[:200]
        res["stream"] = st
        res["good"] = good
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, default=str)
    print(json.dumps({"good": good, "quotes": {k: (v["ok"], v["http"], str(v["errors"])[:80]) for k, v in res["quotes"].items()},
                      "stream_l1": st["l1"], "stream_error": st["error"]}, indent=1, default=str))
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
