"""od_near.py - created 2026-12-12 (Single Definition Plan stage 5). The near book from optionsdata.ai every minute.

Mithil 12/11-12/12: "Why we can not match SPX like 10% for some days for let's say 30 or 60 days and then full chain
for rest of all"; "I can use option data too for this". The Convex minute pull covers +-4.2% only (QQQ 12/09: the
605 / 610 puts were never seen) and the All book carried only 5 expiries of 08:35 OI. This worker pulls, for SPX /
SPY / QQQ, every expiry up to 60 days, strikes within +-10% of spot, once a minute (optionsdata ~24 req/s; this is
~2 req/s - no Convex call at all), and writes:
    data/od_near.json   per symbol: spot, as-of, rows in the near_book shape the cockpit already reads
                        (e, k, cOI, pOI, cIV, pIV, cV, pV, cG, pG, exp_t) - the TEST cockpit's All book (:8898)
    pull_coverage       one row per symbol every 5 minutes (source od_near): expiries + strike span (background check)
Far expiries (> 60 days) come from the nightly full-chain load (oi_chain_eod od_full:*). The production map is
NOT changed: it keeps today's near_book until the shadow test (flip_compare) passes and Mithil switches it.

Run (NAS, its own container, 09:25-16:05 like the collector):
    sudo bash scripts/nas/run_cvxmap.sh odnearup      (data/od_near.log; "stop" clears it)
    python scripts/cvxmap/od_near.py --once            (one pass, for a check)
Display data only (rule 4).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))

DATA = Path(os.environ.get("DASH_DIR", HERE / "data"))
SYMS = ("SPX", "SPY", "QQQ")
MAX_DTE = 60
BAND = 0.10
COVER_EVERY_MIN = 5
END = dt.time(16, 5)


def now_et() -> dt.datetime:
    from trading_intel.timeutils import eastern_now

    return eastern_now()


AM_ROOTS = {"SPX"}   # SPX monthly (root SPX) settles at 09:30 on its expiry day; SPXW / SPY / QQQ at the close


def book_rows(contracts: dict, exp: dt.date, family_close: dt.time) -> list[dict]:
    """optionsdata contracts of one expiry -> near_book rows (one per root x strike, call + put side by side).
    The AM monthly (root SPX) and the PM weekly (SPXW) share an expiry date: kept apart, each with its own exp_t."""
    by: dict[tuple, dict] = {}
    for c in contracts.values():
        k, cp = c.get("strike"), (c.get("right") or "")[:1]
        if k is None or cp not in ("C", "P"):
            continue
        root = c.get("root") or ""
        t_end = dt.time(9, 30) if root in AM_ROOTS else family_close
        r = by.setdefault((root, float(k)), {"e": exp.isoformat(), "k": float(k), "root": root,
                                             "fam": "AM" if root in AM_ROOTS else "PM",
                                             "exp_t": dt.datetime.combine(exp, t_end).isoformat()})
        p = "c" if cp == "C" else "p"
        r[p + "OI"] = c.get("oi")
        r[p + "IV"] = c.get("iv")
        r[p + "V"] = c.get("volume")
        r[p + "G"] = c.get("gamma")
        r[p + "M"] = None if c.get("bid") is None or c.get("ask") is None else (c["bid"] + c["ask"]) / 2
    return [by[k] for k in sorted(by, key=lambda x: (x[1], x[0]))]


def pull_symbol(client, sym: str, today: dt.date) -> dict:
    from trading_intel.clients.optionsdata import contracts
    from trading_intel.timeutils import session_close

    exps = [e for e in client.expirations(sym) if 0 <= (e - today).days <= MAX_DTE]
    rows, spot = [], None
    for e in exps:
        if spot is None:   # first pass: a wide front-expiry pull just to find spot from the parity pair
            first = contracts(client.chain(sym, e))
            fw = sorted(c.get("fwd") for c in first.values() if c.get("fwd"))
            spot = fw[len(fw) // 2] if fw else None
            got = first
            if spot:
                got = {i: c for i, c in first.items() if abs(c["strike"] / spot - 1) <= BAND}
        else:
            got = contracts(client.chain(sym, e, strike_min=spot * (1 - BAND), strike_max=spot * (1 + BAND)))
        rows += book_rows(got, e, session_close(e))
    return {"spot": spot, "rows": rows, "expiries": len(exps)}


def one_pass(client, today: dt.date, stamp: dt.datetime) -> dict:
    out = {"generated": stamp.isoformat(timespec="seconds"), "band": BAND, "max_dte": MAX_DTE, "src": "optionsdata.ai"}
    with ThreadPoolExecutor(max_workers=3) as ex:
        res = dict(zip(SYMS, ex.map(lambda s: _safe(client, s, today), SYMS)))
    out.update(res)
    return out


def _safe(client, sym, today):
    try:
        return pull_symbol(client, sym, today)
    except Exception as exc:  # one symbol failing never stops the others
        return {"error": str(exc)[:200], "rows": []}


def write_coverage(book: dict, stamp: dt.datetime) -> None:
    try:
        from trading_intel.config import Settings
        from trading_intel.memory.db import make_session_factory
        from trading_intel.memory.models import PullCoverage

        with make_session_factory(Settings())() as s:
            for sym in SYMS:
                b = book.get(sym) or {}
                rows = b.get("rows") or []
                ks = [r["k"] for r in rows]
                es = sorted({r["e"] for r in rows})
                sp = b.get("spot")
                s.merge(PullCoverage(
                    source="od_near", symbol=sym, ts=stamp.replace(second=0, microsecond=0), n_expiries=len(es),
                    n_listed=b.get("expiries"), first_expiry=dt.date.fromisoformat(es[0]) if es else None,
                    last_expiry=dt.date.fromisoformat(es[-1]) if es else None, strike_lo=min(ks) if ks else None,
                    strike_hi=max(ks) if ks else None, spot=sp,
                    lo_pct=round(min(ks) / sp - 1, 4) if ks and sp else None,
                    hi_pct=round(max(ks) / sp - 1, 4) if ks and sp else None, rows=len(rows), ingested_at=stamp))
            s.commit()
    except Exception as exc:
        print("od_near.coverage_failed", str(exc)[:200], flush=True)


def main(argv=None) -> int:
    from trading_intel.clients.optionsdata import OptionsDataClient
    from trading_intel.timeutils import is_trading_session

    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    client = OptionsDataClient()
    last_cov = None
    while True:
        t0 = time.time()
        stamp = now_et()
        if not a.once and (not is_trading_session(stamp.date()) or stamp.time() >= END):
            print("od_near.done", stamp.isoformat(timespec="minutes"), flush=True)
            return 0
        book = one_pass(client, stamp.date(), stamp)
        tmp = DATA / "od_near.json.tmp"
        tmp.write_text(json.dumps(book, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, DATA / "od_near.json")
        if last_cov is None or (stamp - last_cov).total_seconds() >= COVER_EVERY_MIN * 60:
            write_coverage(book, stamp)
            last_cov = stamp
        print("od_near.pass", stamp.strftime("%H:%M"), {s: len((book.get(s) or {}).get("rows") or []) for s in SYMS},
              "calls", client.calls, "%.1fs" % (time.time() - t0), flush=True)
        if a.once:
            return 0
        time.sleep(max(5.0, 60.0 - (time.time() - t0)))


if __name__ == "__main__":
    raise SystemExit(main())
