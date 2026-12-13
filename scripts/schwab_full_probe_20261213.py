#!/usr/bin/env python
"""schwab_full_probe_20261213.py - one-off READ-ONLY probe (2026-12-13, the one build, Stage 1 A).

Mithil 12/13 14:12: "probe API about all info we can get thats imp for our cockpit". Everything the Schwab market-data
REST API can give the cockpit, what it answers, how fresh, how deep, how fast, and where it says no. Nothing is written
to the database; no Convex calls. Live stream checks (stock 1-minute bars) are done by the ES stream itself from the
next session (CHART_EQUITY on the same socket, scripts/cvxmap/es_stream.py) - Schwab allows one stream per login.

  1. quotes      indexes ($SPX $NDX $RUT $VIX $VIX9D $VIX1D $VVIX $SKEW), breadth ($TICK $ADD $TRIN $VOLD $TICKQ $ADDQ),
                 ETFs (SPY QQQ IWM DIA TLT GLD), stocks (AAPL NVDA MSFT TSLA AMZN): last, bid/ask + sizes, day volume,
                 quote time vs trade time (delay), ETF NAV, 52-week, per symbol
  2. history     1-minute: SPY / QQQ / AAPL / $SPX - 10 days with extended hours, and an explicit 60-day start (depth,
                 pre-market / after-hours present, volume present). Daily: 20 years
  3. chains      $SPX / SPY / QQQ, 0-40 days, all strikes: contracts, expiries, fields present (OI, volume, IV, greeks,
                 bid/ask, quote time), seconds per call, size; plus the expiration list
  4. hours       official market hours (equity, option, future) for today and the next session
  5. movers      $SPX / $COMPX by volume and by percent change
  6. instruments AAPL fundamentals (shares, dividend, ...)
  7. limits      60 quote calls at 1 per second: answers vs refusals (HTTP 429), median / max seconds
Result: scripts/cvxmap/data/schwab_full_probe.json (served at :8899/schwab_full_probe.json) + a summary on stdout.
RUN (NAS): sudo bash .../scripts/nas/run_script.sh schwab_full_probe_20261213
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from datetime import datetime, timedelta

TI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TI)
os.chdir(TI)

import httpx  # noqa: E402

from trading_intel.clients import schwab_stream as ss  # noqa: E402
from trading_intel.clients.schwab_auth import SchwabAuth  # noqa: E402
from trading_intel.config import get_settings  # noqa: E402
from trading_intel.timeutils import eastern_now  # noqa: E402

OUT = os.path.join(TI, "scripts", "cvxmap", "data", "schwab_full_probe.json")
BASE = "https://api.schwabapi.com/marketdata/v1"
QSYMS = ["$SPX", "$NDX", "$RUT", "$VIX", "$VIX9D", "$VIX1D", "$VVIX", "$SKEW", "$TICK", "$ADD", "$TRIN", "$VOLD",
         "$TICKQ", "$ADDQ", "SPY", "QQQ", "IWM", "DIA", "TLT", "GLD", "AAPL", "NVDA", "MSFT", "TSLA", "AMZN"]
HSYMS = ["SPY", "QQQ", "AAPL", "$SPX"]
CSYMS = ["$SPX", "SPY", "QQQ"]


def get(http, token, path, params=None):
    t0 = time.monotonic()
    r = http.get(BASE + path, params=params or {}, timeout=60,
                 headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    dt_s = round(time.monotonic() - t0, 2)
    try:
        js = r.json()
    except ValueError:
        js = None
    return r.status_code, js, dt_s, len(r.content)


def ms(v):
    return str(ss.et_from_ms(v)) if isinstance(v, (int, float)) and v > 0 else None


def quotes(http, token, now_ms):
    out = {}
    code, js, sec, size = get(http, token, "/quotes", {"symbols": ",".join(QSYMS), "fields": "quote,reference,fundamental"})
    out["_call"] = {"http": code, "seconds": sec, "bytes": size}
    for sym in QSYMS:
        q = (js or {}).get(sym) if isinstance(js, dict) else None
        if not isinstance(q, dict):
            out[sym] = {"ok": False}
            continue
        qq, ref, fu = q.get("quote") or {}, q.get("reference") or {}, q.get("fundamental") or {}
        qt, tt = qq.get("quoteTime"), qq.get("tradeTime")
        out[sym] = {"ok": bool(qq), "type": q.get("assetMainType"), "last": qq.get("lastPrice"), "bid": qq.get("bidPrice"),
                    "ask": qq.get("askPrice"), "bid_size": qq.get("bidSize"), "ask_size": qq.get("askSize"),
                    "volume": qq.get("totalVolume"), "quote_time": ms(qt), "trade_time": ms(tt),
                    "age_s": round((now_ms - max(qt or 0, tt or 0)) / 1000, 1) if (qt or tt) else None,
                    "nav": qq.get("nAV") or fu.get("nav"), "high52": qq.get("52WeekHigh"), "low52": qq.get("52WeekLow"),
                    "exchange": ref.get("exchangeName"), "desc": ref.get("description")}
    return out


def candles(js):
    c = (js or {}).get("candles") or [] if isinstance(js, dict) else []
    if not c:
        return {"n": 0}
    ts = [ss.et_from_ms(x.get("datetime")) for x in c]
    days = sorted({t.date().isoformat() for t in ts if t})
    pre = sum(1 for t in ts if t and t.time() < datetime.strptime("09:30", "%H:%M").time())
    post = sum(1 for t in ts if t and t.time() >= datetime.strptime("16:00", "%H:%M").time())
    return {"n": len(c), "days": len(days), "first": str(ts[0]), "last": str(ts[-1]), "pre_market_bars": pre,
            "after_hours_bars": post, "with_volume": sum(1 for x in c if x.get("volume"))}


def history(http, token, now_ms):
    out = {}
    for s in HSYMS:
        r = {}
        for label, p in (("1min_10d_ext", {"periodType": "day", "period": 10, "frequencyType": "minute", "frequency": 1,
                                           "needExtendedHoursData": "true"}),
                         ("1min_start60d", {"frequencyType": "minute", "frequency": 1, "needExtendedHoursData": "true",
                                            "startDate": now_ms - 60 * 86400000, "endDate": now_ms}),
                         ("daily_20y", {"periodType": "year", "period": 20, "frequencyType": "daily", "frequency": 1})):
            try:
                code, js, sec, size = get(http, token, "/pricehistory", dict(symbol=s, **p))
                r[label] = dict(candles(js), http=code, seconds=sec)
            except Exception as exc:  # noqa: BLE001 - a probe records every refusal
                r[label] = {"error": str(exc)[:160]}
            time.sleep(0.5)
        out[s] = r
    return out


def chains(http, token, now):
    out = {}
    for s in CSYMS:
        try:
            p = {"symbol": s, "contractType": "ALL", "includeUnderlyingQuote": "true", "strategy": "SINGLE",
                 "fromDate": now.date().isoformat(), "toDate": (now.date() + timedelta(days=40)).isoformat()}
            code, js, sec, size = get(http, token, "/chains", p)
            n, exps, fields, ages, roots = 0, set(), {}, [], set()
            want = ("openInterest", "totalVolume", "volatility", "delta", "gamma", "theta", "vega", "rho", "bid", "ask",
                    "mark", "last", "quoteTimeInLong", "tradeTimeInLong", "theoreticalOptionValue", "inTheMoney",
                    "settlementType", "expirationType", "optionRoot")
            nowms = time.time() * 1000
            for side in ("callExpDateMap", "putExpDateMap"):
                for ek, strikes in ((js or {}).get(side) or {}).items():
                    exps.add(ek.split(":")[0])
                    for _, lst in strikes.items():
                        for c in lst:
                            n += 1
                            roots.add(c.get("optionRoot"))
                            for f in want:
                                if c.get(f) not in (None, "", -999.0, "NaN"):
                                    fields[f] = fields.get(f, 0) + 1
                            if c.get("quoteTimeInLong"):
                                ages.append((nowms - c["quoteTimeInLong"]) / 1000)
            out[s] = {"http": code, "seconds": sec, "bytes": size, "contracts": n, "expiries": len(exps),
                      "first_exp": min(exps) if exps else None, "last_exp": max(exps) if exps else None,
                      "roots": sorted(r for r in roots if r), "fields_filled": {f: fields.get(f, 0) for f in want},
                      "quote_age_median_s": round(statistics.median(ages), 1) if ages else None,
                      "underlying": ((js or {}).get("underlying") or {}).get("last") if isinstance(js, dict) else None,
                      "status": (js or {}).get("status") if isinstance(js, dict) else None}
        except Exception as exc:  # noqa: BLE001
            out[s] = {"error": str(exc)[:160]}
        time.sleep(1.0)
    try:
        code, js, sec, _ = get(http, token, "/expirationchain", {"symbol": "$SPX"})
        lst = (js or {}).get("expirationList") or [] if isinstance(js, dict) else []
        out["_expirations_SPX"] = {"http": code, "n": len(lst), "first": lst[0] if lst else None,
                                   "last": lst[-1] if lst else None}
    except Exception as exc:  # noqa: BLE001
        out["_expirations_SPX"] = {"error": str(exc)[:160]}
    return out


def hours(http, token, now):
    out = {}
    for d in (now.date(), now.date() + timedelta(days=1)):
        try:
            code, js, sec, _ = get(http, token, "/markets", {"markets": "equity,option,future", "date": d.isoformat()})
            out[d.isoformat()] = {"http": code, "data": js}
        except Exception as exc:  # noqa: BLE001
            out[d.isoformat()] = {"error": str(exc)[:160]}
    return out


def movers(http, token):
    out = {}
    for idx in ("$SPX", "$COMPX"):
        for sort in ("VOLUME", "PERCENT_CHANGE_UP"):
            try:
                code, js, sec, _ = get(http, token, f"/movers/{idx}", {"sort": sort})
                sc = (js or {}).get("screeners") or [] if isinstance(js, dict) else []
                out[f"{idx} {sort}"] = {"http": code, "n": len(sc), "top": [x.get("symbol") for x in sc[:5]]}
            except Exception as exc:  # noqa: BLE001
                out[f"{idx} {sort}"] = {"error": str(exc)[:160]}
    return out


def limits(http, token):
    secs, codes = [], {}
    for _ in range(60):
        t0 = time.monotonic()
        try:
            code, _, sec, _ = get(http, token, "/quotes", {"symbols": "SPY,$SPX", "fields": "quote"})
        except Exception:  # noqa: BLE001
            code, sec = -1, None
        codes[code] = codes.get(code, 0) + 1
        if sec is not None:
            secs.append(sec)
        time.sleep(max(0.0, 1.0 - (time.monotonic() - t0)))
    return {"calls": 60, "by_http": codes, "median_s": round(statistics.median(secs), 2) if secs else None,
            "max_s": max(secs) if secs else None}


def main() -> int:
    s = get_settings()
    now = eastern_now().replace(tzinfo=None)
    now_ms = int(time.time() * 1000)
    res = {"run": now.isoformat(timespec="seconds"), "market_open_now": None}
    with httpx.Client() as http:
        auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                          s.SCHWAB_TOKEN_PATH, http=http)
        token = auth.access_token()
        for name, fn in (("quotes", lambda: quotes(http, token, now_ms)), ("history", lambda: history(http, token, now_ms)),
                         ("chains", lambda: chains(http, token, now)), ("hours", lambda: hours(http, token, now)),
                         ("movers", lambda: movers(http, token)),
                         ("instruments", lambda: get(http, token, "/instruments", {"symbol": "AAPL", "projection": "fundamental"})[1]),
                         ("limits", lambda: limits(http, token))):
            try:
                res[name] = fn()
            except Exception as exc:  # noqa: BLE001
                res[name] = {"error": str(exc)[:200]}
            print("done", name, flush=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, default=str)
    q = res.get("quotes") or {}
    print("QUOTES ok:", [k for k, v in q.items() if isinstance(v, dict) and v.get("ok")])
    print("QUOTES missing:", [k for k, v in q.items() if isinstance(v, dict) and v.get("ok") is False])
    for k, v in (res.get("history") or {}).items():
        print("HISTORY", k, {lab: (x.get("n"), x.get("days"), x.get("pre_market_bars"), x.get("with_volume"))
                             for lab, x in v.items() if isinstance(x, dict)})
    for k, v in (res.get("chains") or {}).items():
        print("CHAIN", k, {f: v.get(f) for f in ("http", "seconds", "contracts", "expiries", "quote_age_median_s")}
              if isinstance(v, dict) else v)
    print("LIMITS", res.get("limits"))
    print("written", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
