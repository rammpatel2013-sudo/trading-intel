"""
One-time pre-market check (2026-12-12, Mithil 14:19 "stock and option market hours change, do we need to change the
timing of our cockpit").

Since 10/19/2026 SPY and QQQ options (with IWM, GLD, XLF and 24 big stocks) also trade 07:30-09:25 and 16:00-16:15 ET;
since 12/06 stocks trade 23 hours a day. Our collectors start at 09:25. Before moving any start time we need to know
whether our two option feeds even carry those pre-market quotes. This script answers that with ONE pull per feed per
symbol (no polling; Convex: 2 chain calls; optionsdata.ai: 1 expirations + 1 chain call per symbol):

  optionsdata.ai  SPY, QQQ, SPX front expiry near the money: how many contracts have a bid/ask, how old the newest quote
                  is (the vendor's own quote time), and whether the day volume is already above zero
  Convex          SPY and QQQ chain, same three questions (Convex rows carry no quote time: bid/ask + volume only)

Writes data/premarket_probe_YYYYMMDD.json and sends one Telegram line. The container that runs it waits until the
target time, runs once and exits (--at 07:45, next trading day).

    python premarket_probe.py --now                 run immediately (any time)
    python premarket_probe.py --at 07:45            sleep until the next trading day 07:45 ET, run once, exit
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
DATA = Path(os.environ.get("DASH_DIR", HERE / "data"))
SYMS = ("SPY", "QQQ", "SPX")


def summarize(contracts: dict, spot: float | None, now_ns: int) -> dict:
    """contracts = optionsdata contracts() dict -> what the pull holds (pure)."""
    near = [c for c in contracts.values() if spot and abs((c.get("strike") or 0) / spot - 1) <= 0.02] or list(contracts.values())
    two = [c for c in near if (c.get("bid") or 0) > 0 and (c.get("ask") or 0) > (c.get("bid") or 0)]
    qns = [c["quote_ns"] for c in near if c.get("quote_ns")]
    vol = sum((c.get("volume") or 0) for c in near)
    newest = max(qns) if qns else None
    return {"near_contracts": len(near), "two_sided": len(two), "day_volume_near": vol,
            "newest_quote_age_min": None if newest is None else round((now_ns - newest) / 6e10, 1)}


def probe_optionsdata(today: dt.date) -> dict:
    from trading_intel.clients.optionsdata import OptionsDataClient, contracts

    cl = OptionsDataClient()
    out = {}
    for sym in SYMS:
        try:
            exps = [e for e in cl.expirations(sym) if e >= today]
            if not exps:
                out[sym] = {"error": "no expiries"}
                continue
            cs = contracts(cl.chain(sym, exps[0]))
            fw = sorted(c.get("fwd") for c in cs.values() if c.get("fwd"))
            spot = fw[len(fw) // 2] if fw else None
            out[sym] = {"expiry": exps[0].isoformat(), "spot": spot, **summarize(cs, spot, time.time_ns())}
        except Exception as exc:
            out[sym] = {"error": str(exc)[:200]}
    return out


def probe_convex() -> dict:
    from trading_intel.clients.convex import ConvexClient
    from trading_intel.config import get_settings

    cl = ConvexClient(get_settings())
    out = {}
    for sym in ("SPY", "QQQ"):
        try:
            df = cl.chain(sym, exps=(1,), strike_range=0.02)
            cols = set(df.columns)
            bid = "bid" if "bid" in cols else None
            ask = "ask" if "ask" in cols else None
            two = int(((df[bid] > 0) & (df[ask] > df[bid])).sum()) if bid and ask else None
            vcol = next((c for c in ("volume", "vol", "day_volume") if c in cols), None)
            out[sym] = {"rows": int(len(df)), "two_sided": two, "day_volume_near": None if vcol is None else float(df[vcol].fillna(0).sum()),
                        "columns": sorted(cols)[:40]}
        except Exception as exc:
            out[sym] = {"error": str(exc)[:200]}
    return out


def verdict(od: dict, cv: dict) -> str:
    def live(r):
        return bool(r) and not r.get("error") and (r.get("two_sided") or 0) > 0 and (r.get("day_volume_near") or 0) > 0 and \
            (r.get("newest_quote_age_min") is None or r["newest_quote_age_min"] <= 15)
    got = [f"optionsdata {s}" for s in ("SPY", "QQQ") if live(od.get(s))] + [f"Convex {s}" for s in ("SPY", "QQQ") if live(cv.get(s))]
    if got:
        return "PRE-MARKET OPTION DATA IS THERE: " + ", ".join(got) + " (fresh quotes + volume before 09:30)"
    return "no fresh pre-market option quotes with volume from either feed - keep the 09:25 start"


def run() -> dict:
    from trading_intel.timeutils import eastern_now

    now = eastern_now()
    od = probe_optionsdata(now.date())
    try:
        cv = probe_convex()
    except Exception as exc:
        cv = {"error": str(exc)[:200]}
    res = {"at": now.isoformat(timespec="seconds"), "optionsdata": od, "convex": cv, "verdict": verdict(od, cv)}
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / f"premarket_probe_{now:%Y%m%d}.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(json.dumps(res, indent=1, default=str))
    try:
        from trading_intel.clients.telegram import TelegramClient
        from trading_intel.config import get_settings

        TelegramClient(get_settings()).send_message(f"Pre-market option check {now:%a %m/%d %H:%M} ET: {res['verdict']}")
    except Exception as exc:
        print("telegram skipped:", exc)
    return res


def wait_until(hhmm: str) -> None:
    from trading_intel.timeutils import eastern_now, is_trading_session

    h, m = (int(x) for x in hhmm.split(":"))
    while True:
        now = eastern_now()
        if is_trading_session(now.date()) and (now.hour, now.minute) >= (h, m) and now.hour < 9:
            return
        time.sleep(30)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", action="store_true")
    ap.add_argument("--at", default="07:45")
    a = ap.parse_args(argv)
    if not a.now:
        wait_until(a.at)
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
