#!/usr/bin/env python
"""schwab_full_probe_20261214.py - one-off READ-ONLY probe (built 2026-12-13, run Mon 12/14 in market hours).

Stage 1 step A (project doc claude/stage1-schwab-data-plan-20261213.md) + the weekday half of the futures-options probe
(claude/forward-options-data-plan-20261213.md section 6). Mithil 12/13: "probe API about all info we can get thats imp
for our cockpit"; "yes to nq futures option"; 15:56 "good to go" = everything in one build after this probe.

What it measures (nothing is written to the database):
  REST  1 quotes: indexes, ETFs, stocks, breadth symbols - fields, day volume, quote vs trade time (delay)
        2 1-minute price history: depth in days, pre / post-market included, volume present (SPY, QQQ, NVDA, $SPX)
        3 daily price history depth (SPY)
        4 option chains $SPX / SPY / QQQ / NVDA: contracts, expiries, OI, volume, IV, greeks, time per call
        5 expiration chain, market hours (equity / option / future), movers
        6 futures options in session: contract list per root by symbol-regex (ES / NQ quarterly, EOM, weeklies),
          batch quote sizes (50 / 200 / 500 symbols), live volume + OI, time to quote a whole NQ month
        7 rate: quotes calls per minute until refused (stops at the first 429)
  STREAM (one connection, ~75 s): LEVELONE_EQUITIES, CHART_EQUITY, LEVELONE_OPTIONS, LEVELONE_FUTURES_OPTIONS,
        TIMESALE_EQUITY, TIMESALE_OPTIONS, NASDAQ_BOOK, OPTIONS_BOOK, SCREENER_EQUITY - accepted or refused, updates.
        Schwab allows ONE stream per login and the ES stream (cvxmap-es) holds it 08:00-17:00 -> the bat stops
        cvxmap-es for ~4 minutes and starts it again (run_cvxmap.sh esup).
Result: scripts/cvxmap/data/schwab_full_probe.json (:8899/schwab_full_probe.json) + a short print.
RUN (NAS): sudo bash .../scripts/nas/run_script.sh schwab_full_probe_20261214
"""
from __future__ import annotations

import asyncio
import json
import os
import re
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

OUT = os.path.join(TI, "scripts", "cvxmap", "data", "schwab_full_probe.json")
MD = "https://api.schwabapi.com/marketdata/v1"
QUOTE_SYMS = ["$SPX", "$NDX", "$VIX", "$VIX9D", "$VVIX", "$RUT", "SPY", "QQQ", "IWM", "DIA", "NVDA", "AAPL", "MSFT", "TSLA",
              "AMZN", "META", "GOOGL", "AMD", "MU", "PLTR", "$TICK", "$ADD", "$TRIN", "$VOLD", "$TICK/Q", "$ADDQ"]
HIST_SYMS = ["SPY", "QQQ", "NVDA", "$SPX"]
CHAIN_SYMS = ["$SPX", "SPY", "QQQ", "NVDA"]
# futures-option roots to list: quarterly months on the future + EOM / weekly roots seen 12/13 (QNE) + common CME weeklies
FOP_REGEX = ["./ESZ26.*", "./ESH27.*", "./NQZ26.*", "./NQH27.*", "./EW.*", "./EW1.*", "./EW2.*", "./EW3.*", "./EW4.*",
             "./E1A.*", "./E2A.*", "./E3A.*", "./E4A.*", "./E1C.*", "./E3C.*", "./QNE.*", "./Q1A.*", "./Q2A.*",
             "./Q3A.*", "./Q4A.*", "./Q1C.*", "./Q3C.*", "./MNQ.*", "./MES.*"]
STREAM_EQ = ["SPY", "QQQ", "NVDA", "AAPL"]


def get(http: httpx.Client, token: str, url: str, params: dict | None = None) -> tuple[int, object, float]:
    t0 = time.time()
    r = http.get(url, params=params or {}, timeout=30,
                 headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        js: object = r.json()
    except ValueError:
        js = r.text[:300]
    return r.status_code, js, round(time.time() - t0, 2)


def step(res: dict, name: str, fn) -> None:
    """Run one probe step; record any exception instead of stopping (a probe keeps every refusal)."""
    t0 = time.time()
    try:
        res[name] = fn()
    except Exception as exc:  # noqa: BLE001
        res[name] = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
    res.setdefault("_secs", {})[name] = round(time.time() - t0, 1)
    print(f"step {name} done in {res['_secs'][name]} s", flush=True)


def ms_et(ms) -> str | None:
    try:
        return ss.et_from_ms(ms).strftime("%m-%d %H:%M:%S")
    except Exception:  # noqa: BLE001
        return None


def main() -> int:
    s = get_settings()
    res: dict = {"run": datetime.now().isoformat(timespec="seconds")}
    http = httpx.Client()
    auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                      s.SCHWAB_TOKEN_PATH, http=http)
    token = auth.access_token()
    now_ms = time.time() * 1000

    def quotes() -> dict:
        code, js, sec = get(http, token, QUOTES_URL, {"symbols": ",".join(QUOTE_SYMS), "fields": "quote,reference,fundamental"})
        out = {"http": code, "secs": sec, "symbols": {}}
        if isinstance(js, dict):
            out["errors"] = js.get("errors")
            for k, v in js.items():
                if k == "errors" or not isinstance(v, dict):
                    continue
                q = v.get("quote") or {}
                out["symbols"][k] = {
                    "asset": v.get("assetMainType"), "realtime": v.get("realtime"), "last": q.get("lastPrice"),
                    "bid": q.get("bidPrice"), "ask": q.get("askPrice"), "bid_size": q.get("bidSize"), "ask_size": q.get("askSize"),
                    "volume": q.get("totalVolume"), "mark": q.get("mark"), "nav": q.get("nAV"),
                    "quote_time": ms_et(q.get("quoteTime")), "trade_time": ms_et(q.get("tradeTime")),
                    "delay_s": round((now_ms - q["quoteTime"]) / 1000, 1) if q.get("quoteTime") else None,
                    "fields": sorted(q)[:60]}
        return out

    def hist1m() -> dict:
        out = {}
        for sym in HIST_SYMS:
            row = {}
            for label, params in (("10d ext", {"periodType": "day", "period": 10, "frequencyType": "minute", "frequency": 1,
                                               "needExtendedHoursData": "true"}),
                                  ("max", {"periodType": "day", "period": 10, "frequencyType": "minute", "frequency": 1,
                                           "startDate": int((time.time() - 400 * 86400) * 1000), "needExtendedHoursData": "true"})):
                code, js, sec = get(http, token, ss.HIST_URL, {"symbol": sym, **params})
                c = (js or {}).get("candles") if isinstance(js, dict) else None
                if c:
                    first, last = c[0], c[-1]
                    pre = sum(1 for x in c if ss.et_from_ms(x["datetime"]).hour < 9 or
                              (ss.et_from_ms(x["datetime"]).hour == 9 and ss.et_from_ms(x["datetime"]).minute < 30))
                    row[label] = {"http": code, "secs": sec, "bars": len(c), "first": ms_et(first["datetime"]),
                                  "last": ms_et(last["datetime"]), "pre_open_bars": pre,
                                  "volume_nonzero": sum(1 for x in c if x.get("volume"))}
                else:
                    row[label] = {"http": code, "secs": sec, "bars": 0, "reply": str(js)[:200]}
                time.sleep(0.4)
            out[sym] = row
        code, js, sec = get(http, token, ss.HIST_URL, {"symbol": "SPY", "periodType": "year", "period": 20,
                                                       "frequencyType": "daily", "frequency": 1})
        c = (js or {}).get("candles") if isinstance(js, dict) else None
        out["SPY daily"] = {"http": code, "bars": len(c or []), "first": ms_et(c[0]["datetime"]) if c else None}
        return out

    def chains() -> dict:
        out = {}
        for sym in CHAIN_SYMS:
            for label, params in (("near 20 strikes", {"strikeCount": 20}), ("full", {})):
                code, js, sec = get(http, token, f"{MD}/chains", {"symbol": sym, "includeUnderlyingQuote": "true", **params})
                if isinstance(js, dict) and js.get("status") == "SUCCESS":
                    n = 0
                    exps = set()
                    sample = None
                    with_vol = with_iv = 0
                    for side in ("callExpDateMap", "putExpDateMap"):
                        for exp, strikes in (js.get(side) or {}).items():
                            exps.add(exp.split(":")[0])
                            for _k, lst in strikes.items():
                                for o in lst:
                                    n += 1
                                    with_vol += bool(o.get("totalVolume"))
                                    with_iv += bool(o.get("volatility") and o.get("volatility") > 0)
                                    if sample is None and o.get("totalVolume"):
                                        sample = {k: o.get(k) for k in ("symbol", "bid", "ask", "last", "totalVolume",
                                                                        "openInterest", "volatility", "delta", "gamma",
                                                                        "theta", "vega", "quoteTimeInLong", "tradeTimeInLong")}
                    out[f"{sym} {label}"] = {"http": code, "secs": sec, "contracts": n, "expiries": len(exps),
                                             "with_volume": with_vol, "with_iv": with_iv, "sample": sample,
                                             "underlying_price": js.get("underlyingPrice")}
                else:
                    out[f"{sym} {label}"] = {"http": code, "secs": sec, "reply": str(js)[:300]}
                time.sleep(0.5)
        return out

    def misc() -> dict:
        out = {}
        code, js, sec = get(http, token, f"{MD}/expirationchain", {"symbol": "$SPX"})
        lst = (js or {}).get("expirationList") if isinstance(js, dict) else None
        out["expirationchain $SPX"] = {"http": code, "n": len(lst or []), "first": (lst or [None])[0]}
        code, js, sec = get(http, token, f"{MD}/markets", {"markets": "equity,option,future"})
        out["markets"] = {"http": code, "reply": js if code == 200 else str(js)[:300]}
        for idx in ("$SPX", "$COMPX"):
            code, js, sec = get(http, token, f"{MD}/movers/{idx}", {"sort": "VOLUME"})
            out[f"movers {idx}"] = {"http": code, "n": len((js or {}).get("screeners") or []) if isinstance(js, dict) else 0,
                                    "reply": str(js)[:200]}
        return out

    def fop() -> dict:
        out = {"lists": {}, "batch": {}, "month_quote": {}}
        allsyms: dict[str, list[str]] = {}
        for rx in FOP_REGEX:
            code, js, sec = get(http, token, f"{MD}/instruments", {"symbol": rx, "projection": "symbol-regex"})
            ins = (js or {}).get("instruments") if isinstance(js, dict) else None
            syms = [i.get("symbol", "").split(":")[0] for i in (ins or []) if i.get("assetType") == "FUTURE_OPTION"]
            allsyms[rx] = syms
            roots = sorted({re.sub(r"[CP]\d.*$", "", x) for x in syms})[:12]
            out["lists"][rx] = {"http": code, "secs": sec, "n": len(syms), "roots": roots}
            time.sleep(0.3)
        nq = allsyms.get("./NQZ26.*") or []
        for size in (50, 200, 500):
            batch = nq[:size]
            if not batch:
                break
            code, js, sec = get(http, token, QUOTES_URL, {"symbols": ",".join(batch), "fields": "quote"})
            got = [v for k, v in (js.items() if isinstance(js, dict) else []) if k != "errors" and isinstance(v, dict)]
            vol = sum(1 for v in got if (v.get("quote") or {}).get("totalVolume"))
            out["batch"][str(size)] = {"http": code, "secs": sec, "returned": len(got), "with_volume": vol,
                                       "errors": str((js or {}).get("errors"))[:200] if isinstance(js, dict) else str(js)[:200]}
            time.sleep(0.5)
        t0 = time.time()
        n_ok = n_vol = 0
        top = []
        for i in range(0, len(nq), 200):
            code, js, _ = get(http, token, QUOTES_URL, {"symbols": ",".join(nq[i:i + 200]), "fields": "quote"})
            if isinstance(js, dict):
                for k, v in js.items():
                    q = (v or {}).get("quote") if isinstance(v, dict) else None
                    if q:
                        n_ok += 1
                        if q.get("totalVolume"):
                            n_vol += 1
                            top.append((q.get("totalVolume"), k, q.get("openInterest"), q.get("lastPrice")))
        top.sort(reverse=True)
        out["month_quote"] = {"contracts": len(nq), "quoted": n_ok, "with_volume": n_vol, "secs": round(time.time() - t0, 1),
                              "top_volume": top[:8]}
        return out

    def rate() -> dict:
        t0 = time.time()
        n = 0
        refused = None
        while time.time() - t0 < 30:
            code, js, _ = get(http, token, QUOTES_URL, {"symbols": "SPY", "fields": "quote"})
            n += 1
            if code == 429:
                refused = {"after_calls": n, "secs": round(time.time() - t0, 1), "reply": str(js)[:200]}
                break
        return {"calls": n, "secs": round(time.time() - t0, 1), "per_min": round(n / max(time.time() - t0, 1) * 60),
                "refused": refused}

    step(res, "quotes", quotes)
    step(res, "hist", hist1m)
    step(res, "chains", chains)
    step(res, "misc", misc)
    step(res, "fop", fop)
    step(res, "rate", rate)

    top = ((res.get("fop") or {}).get("month_quote") or {}).get("top_volume") or []
    fop_keys = [t[1] for t in top[:6]]  # busiest NQ Dec options right now
    opt_keys = []
    sample = ((res.get("chains") or {}).get("SPY near 20 strikes") or {}).get("sample") or {}
    if sample.get("symbol"):
        opt_keys.append(sample["symbol"])
    si = ss.streamer_info(http, token)
    st: dict = {"resp": [], "updates": {}, "samples": {}, "error": None}

    async def run_stream() -> None:
        import websockets

        async with websockets.connect(si["streamerSocketUrl"], max_size=2**23, ping_interval=20) as ws:
            await ws.send(ss.login_msg(si, token))
            st["resp"].append(json.loads(await ws.recv()).get("response"))
            f = ",".join(str(i) for i in range(0, 52))
            subs = [("LEVELONE_EQUITIES", ",".join(STREAM_EQ)), ("CHART_EQUITY", ",".join(STREAM_EQ)),
                    ("TIMESALE_EQUITY", ",".join(STREAM_EQ)), ("NASDAQ_BOOK", "QQQ,NVDA"),
                    ("SCREENER_EQUITY", "$SPX_VOLUME_0,NASDAQ_VOLUME_0")]
            if opt_keys:
                subs += [("LEVELONE_OPTIONS", ",".join(opt_keys)), ("TIMESALE_OPTIONS", ",".join(opt_keys)),
                         ("OPTIONS_BOOK", ",".join(opt_keys))]
            if fop_keys:
                subs.append(("LEVELONE_FUTURES_OPTIONS", ",".join(fop_keys)))
            for i, (svc, keys) in enumerate(subs, start=1):
                await ws.send(ss._req(si, i, svc, "SUBS", {"keys": keys, "fields": f}))
            t_end = time.time() + 75
            while time.time() < t_end:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=15)
                except TimeoutError:
                    st["resp"].append("15 s silence")
                    continue
                m = json.loads(raw)
                for r in m.get("response") or []:
                    st["resp"].append({"service": r.get("service"), "command": r.get("command"), "content": r.get("content")})
                for d in m.get("data") or []:
                    for c in d.get("content") or []:
                        k = f'{d.get("service")} {c.get("key")}'
                        st["updates"][k] = st["updates"].get(k, 0) + 1
                        if len(st["samples"].setdefault(k, [])) < 2:
                            st["samples"][k].append(str(c)[:600])

    t0 = time.time()
    try:
        asyncio.run(run_stream())
    except Exception as exc:  # noqa: BLE001
        st["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    res["stream"] = st
    res.setdefault("_secs", {})["stream"] = round(time.time() - t0, 1)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, default=str)
    short = {
        "quotes": {k: (v.get("asset"), v.get("last"), v.get("volume"), v.get("delay_s"))
                   for k, v in ((res.get("quotes") or {}).get("symbols") or {}).items()},
        "chains": {k: (v.get("http"), v.get("contracts"), v.get("expiries"), v.get("with_volume"), v.get("secs"))
                   for k, v in (res.get("chains") or {}).items() if isinstance(v, dict)},
        "fop_lists": {k: v.get("n") for k, v in ((res.get("fop") or {}).get("lists") or {}).items()},
        "fop_month": (res.get("fop") or {}).get("month_quote"),
        "rate": res.get("rate"),
        "stream_services": sorted({k.split(" ")[0] for k in st["updates"]}),
        "stream_error": st["error"],
        "secs": res.get("_secs"),
    }
    print(json.dumps(short, indent=1, default=str)[:6000])
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
