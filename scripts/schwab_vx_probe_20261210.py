#!/usr/bin/env python
"""schwab_vx_probe_20261210.py - one-off READ-ONLY probe (2026-12-10). Mithil 16:45 "test, and if successful build it":
can Schwab feed the VIX map with the VIX FUTURE (real futures volume at each price, overnight + pre-market, history for
the demand / supply zones) and the VIX index?

Checks (all through trading_intel/clients/schwab_*, rule 1; no Convex calls, nothing written to the DB):
  1. /quotes  $VIX, /VX, /VXZ26, /VXF27, /VXG27 - which symbols answer, last price, total volume, quote time.
  2. /pricehistory 1-minute: /VX, /VXF27, $VIX with period 1 / 10 days and an explicit start 120 / 400 days back -
     how many bars, first / last bar, how many carry volume.  Daily bars for 1 year.
  3. streamer 60 s: LEVELONE_FUTURES + CHART_FUTURES for /VX - updates, volume added, bars.
Result: scripts/cvxmap/data/schwab_vx_probe.json (served at :8899/schwab_vx_probe.json) + a summary on stdout.
RUN (NAS): sudo bash .../scripts/nas/run_script.sh schwab_vx_probe_20261210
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

OUT = os.path.join(TI, "scripts", "cvxmap", "data", "schwab_vx_probe.json")
QSYMS = ["$VIX", "/VX", "/VXZ26", "/VXF27", "/VXG27"]
HKEYS = ["/VX", "/VXF27", "$VIX"]


def candles_summary(js: object) -> dict:
    c = (js or {}).get("candles") or [] if isinstance(js, dict) else []
    if not c:
        return {"n": 0, "empty": (js or {}).get("empty") if isinstance(js, dict) else None}
    ts = [ss.et_from_ms(x.get("datetime")) for x in c]
    vols = [x.get("volume") or 0 for x in c]
    days = sorted({t.date().isoformat() for t in ts if t})
    return {"n": len(c), "first": str(ts[0]), "last": str(ts[-1]), "days": len(days), "first_day": days[0],
            "with_volume": sum(1 for v in vols if v), "volume_sum": sum(vols),
            "sample_last": {k: c[-1].get(k) for k in ("open", "high", "low", "close", "volume")}}


def main() -> int:
    s = get_settings()
    res: dict = {"run": datetime.now().isoformat(timespec="seconds"), "quotes": {}, "history": {}, "stream": {}}
    with httpx.Client() as http:
        auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                          s.SCHWAB_TOKEN_PATH, http=http)
        token = auth.access_token()
        # 1. quotes, one symbol at a time so one refusal does not hide the others
        for sym in QSYMS:
            try:
                js = ss._get(http, token, QUOTES_URL, {"symbols": sym, "fields": "quote,reference"})
                q = next(iter(js.values())) if isinstance(js, dict) and js else {}
                qq, ref = q.get("quote") or {}, q.get("reference") or {}
                res["quotes"][sym] = {"ok": bool(qq), "key": next(iter(js)) if js else None,
                                      "last": qq.get("lastPrice"), "total_volume": qq.get("totalVolume"),
                                      "time": str(ss.et_from_ms(qq.get("quoteTime") or qq.get("tradeTime"))),
                                      "desc": ref.get("description"), "exchange": ref.get("exchange"),
                                      "product": ref.get("product") or ref.get("futureActiveSymbol"),
                                      "error": q.get("errors") if isinstance(q, dict) else None}
            except Exception as exc:  # noqa: BLE001 - a probe records every refusal
                res["quotes"][sym] = {"ok": False, "error": str(exc)[:160]}
            time.sleep(0.3)
        # 2. 1-minute history depth
        now_ms = int(time.time() * 1000)
        for key in HKEYS:
            for label, params in (("1d_1min", {"periodType": "day", "period": 1, "frequencyType": "minute", "frequency": 1}),
                                  ("10d_1min", {"periodType": "day", "period": 10, "frequencyType": "minute", "frequency": 1}),
                                  ("start120d_1min", {"frequencyType": "minute", "frequency": 1, "endDate": now_ms,
                                                      "startDate": now_ms - 120 * 86400000}),
                                  ("start400d_1min", {"frequencyType": "minute", "frequency": 1, "endDate": now_ms,
                                                      "startDate": now_ms - 400 * 86400000}),
                                  ("1y_daily", {"periodType": "year", "period": 1, "frequencyType": "daily", "frequency": 1})):
                try:
                    js = ss._get(http, token, ss.HIST_URL, dict(params, symbol=key))
                    res["history"][f"{key} {label}"] = candles_summary(js)
                except Exception as exc:  # noqa: BLE001
                    res["history"][f"{key} {label}"] = {"error": str(exc)[:160]}
                time.sleep(0.4)
        # 3. streamer 60 s
        st = {"l1": 0, "vol_added": 0.0, "bars": [], "resp": [], "last": None, "error": None}
        prev: dict = {}
        t_end = time.time() + 60

        async def on_events(evs: list[dict]) -> bool:
            for e in evs:
                if e["kind"] == "resp":
                    st["resp"].append({k: e.get(k) for k in ("service", "command", "code", "msg")})
                elif e["kind"] == "l1":
                    st["l1"] += 1
                    f = e["fields"]
                    tv = f.get("total_volume")
                    if isinstance(tv, (int, float)):
                        if e["symbol"] in prev and tv >= prev[e["symbol"]]:
                            st["vol_added"] += tv - prev[e["symbol"]]
                        prev[e["symbol"]] = tv
                    st["last"] = {k: f.get(k) for k in ("last", "bid", "ask", "total_volume")}
                elif e["kind"] == "bar":
                    r = e["row"]
                    st["bars"].append({"ts": str(r["ts"]), "close": r["close"], "volume": r["volume"]})
            return time.time() < t_end

        try:
            si = ss.streamer_info(http, token)
            asyncio.run(ss.stream(si, token, ["/VX"], on_events, recv_timeout=70.0))
        except Exception as exc:  # noqa: BLE001
            st["error"] = str(exc)[:200]
        res["stream"] = st
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, default=str)
    print(json.dumps({"quotes": {k: (v.get("ok"), v.get("last"), v.get("total_volume")) for k, v in res["quotes"].items()},
                      "history": {k: (v.get("n"), v.get("days"), v.get("first_day"), v.get("with_volume"))
                                  for k, v in res["history"].items()},
                      "stream": {k: st[k] for k in ("l1", "vol_added", "error")} | {"bars": len(st["bars"])}},
                     indent=1, default=str))
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
