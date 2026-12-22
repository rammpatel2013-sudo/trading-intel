"""od_near.py - created 2026-12-12 (Single Definition Plan stage 5). The near book from optionsdata.ai every minute.

2026-12-21 (Mithil: "volume missing: option data might be right way ... and then back up optionsdata"): this worker had
never written a pass - it looked for the key in the environment only, and the container has it in .env. Fixed, and cut to
what is needed: the wide pull below takes ~2 minutes and most of a CPU per pass (30 SPX expiries), and Convex's own 31-day
book already covers it. It is now the BACKUP for live volume: SPX / SPY / QQQ, today's + the next expiry, +-4%, every
minute (~10 s) -> data/od_vol.json. Readers: cvx_live.od_fill (volume Convex left at 0) and sd_live.backup_legs (today's
book when the Convex file stops). ``--wide`` keeps the old 60-day pull for a manual run (od_near.json).

Original note:

Mithil 12/11-12/12: "Why we can not match SPX like 10% for some days for let's say 30 or 60 days and then full chain
for rest of all"; "I can use option data too for this". The Convex minute pull covers +-4.2% only (QQQ 12/09: the
605 / 610 puts were never seen) and the All book carried only 5 expiries of 08:35 OI. This worker pulls, for SPX /
SPY / QQQ, every expiry up to 60 days, strikes within +-10% of spot, once a minute (optionsdata ~24 req/s; this is
~2 req/s - no Convex call at all), and writes:
    data/od_near.json   per symbol: spot, as-of, rows in the near_book shape the cockpit already reads
                        (e, k, cOI, pOI, cIV, pIV, cV, pV, cG, pG, exp_t) - the TEST cockpit's All book (:8898)
    pull_coverage       one row per symbol every 5 minutes (source od_near): expiries + strike span (background check)
    od_chain_snap       the whole pass every 15 minutes (2026-12-12; OD_SNAP_EVERY_MIN)
    od_near/YYYYMMDD.ndjson.gz   every minute's pass, appended, never deleted (2026-12-12)
    --pre-watch         pre-market 07:25-09:09 ET every trading day (container cvxmap-odpre, 2026-12-12)
Far expiries (> 60 days) come from the nightly full-chain load (oi_chain_eod od_full:*). The production map is
NOT changed: it keeps today's near_book until the shadow test (flip_compare) passes and Mithil switches it.

Run (NAS, its own container, 09:25-16:20; 2026-12-12: SPY / QQQ options now also trade 16:00-16:15 ET):
    sudo bash scripts/nas/run_cvxmap.sh odnearup      (data/od_near.log; "stop" clears it)
    python scripts/cvxmap/od_near.py --once            (one pass, for a check)
Display data only (rule 4).
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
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
VOL_EXPIRIES = 2         # 2026-12-21 backup pull: today + the next expiry
VOL_BAND = 0.04
VOL_FILE = "od_vol.json"
_LAST_SPOT: dict[str, float] = {}      # last pass's price, so the first pull of a pass is narrow too (half the work)
COVER_EVERY_MIN = 5
END = dt.time(16, 20)   # 2026-12-12 (Mithil: markets run more hours): SPY / QQQ options trade 16:00-16:15 ET since 10/19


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
        if c.get("fwd"):
            r["fwd"] = c["fwd"]
        r[p + "M"] = None if c.get("bid") is None or c.get("ask") is None else (c["bid"] + c["ask"]) / 2
    return [by[k] for k in sorted(by, key=lambda x: (x[1], x[0]))]


def pull_symbol(client, sym: str, today: dt.date, wide: bool = False) -> dict:
    from trading_intel.clients.optionsdata import contracts
    from trading_intel.timeutils import session_close

    exps = [e for e in client.expirations(sym) if 0 <= (e - today).days <= MAX_DTE]
    band = BAND if wide else VOL_BAND
    if not wide:
        exps = exps[:VOL_EXPIRIES]
    rows, spot = [], None if wide else _LAST_SPOT.get(sym)
    for e in exps:
        if spot is None:   # first pass: a wide front-expiry pull just to find spot from the parity pair
            first = contracts(client.chain(sym, e))
            fw = sorted(c.get("fwd") for c in first.values() if c.get("fwd"))
            spot = fw[len(fw) // 2] if fw else None
            got = first
            if spot:
                got = {i: c for i, c in first.items() if abs(c["strike"] / spot - 1) <= band}
        else:
            got = contracts(client.chain(sym, e, strike_min=spot * (1 - band), strike_max=spot * (1 + band)))
        rows += book_rows(got, e, session_close(e))
    fw = sorted(r["fwd"] for r in rows if r.get("fwd") and exps and r["e"] == exps[0].isoformat())
    if fw:
        spot = fw[len(fw) // 2]              # this pass's own price, not the one it started from
    for r in rows:
        r.pop("fwd", None)
    if spot and not wide:
        _LAST_SPOT[sym] = spot
    return {"spot": spot, "rows": rows, "expiries": len(exps)}


def one_pass(client, today: dt.date, stamp: dt.datetime, wide: bool = False) -> dict:
    out = {"generated": stamp.isoformat(timespec="seconds"), "band": BAND if wide else VOL_BAND, "wide": wide,
           "max_dte": MAX_DTE, "src": "optionsdata.ai"}
    with ThreadPoolExecutor(max_workers=3) as ex:
        res = dict(zip(SYMS, ex.map(lambda s: _safe(client, s, today, wide), SYMS)))
    out.update(res)
    return out


def _safe(client, sym, today, wide=False):
    try:
        return pull_symbol(client, sym, today, wide)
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


# 2026-12-12 (Mithil 14:17 "database also key ... we are collecting more data specifically OI chain"): nothing pulled is
# thrown away any more. Every minute's pass is appended to data/od_near/YYYYMMDD.ndjson.gz (never deleted) and every
# SNAP_EVERY_MIN minutes the same rows go into the od_chain_snap table (inputs only: OI, volume, IV, mid, vendor gamma).
SNAP_EVERY_MIN = int(os.environ.get("OD_SNAP_EVERY_MIN", "15"))
ARCH_DIR = DATA / "od_near"


def archive_pass(book: dict, stamp: dt.datetime, base: Path | None = None) -> Path:
    """append this minute's pass as one JSON line to the day's gzip file (gzip members concatenate safely)"""
    d = base or ARCH_DIR
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{stamp:%Y%m%d}.ndjson.gz"
    line = json.dumps({"ts": stamp.isoformat(timespec="seconds"),
                       **{s: {"spot": (book.get(s) or {}).get("spot"), "rows": (book.get(s) or {}).get("rows") or []}
                          for s in SYMS}}, separators=(",", ":"))
    with gzip.open(p, "ab") as fh:
        fh.write((line + "\n").encode("utf-8"))
    return p


def snap_rows(book: dict, stamp: dt.datetime) -> list[dict]:
    """od_near book -> od_chain_snap rows (one per symbol x root x expiry x strike)"""
    ts = stamp.replace(second=0, microsecond=0, tzinfo=None)
    out, seen = [], set()
    for sym in SYMS:
        b = book.get(sym) or {}
        for r in b.get("rows") or []:
            key = (sym, r.get("root") or sym, r["e"], float(r["k"]))
            if key in seen:
                continue
            seen.add(key)
            out.append({"ts": ts, "symbol": sym, "root": key[1], "expiry": dt.date.fromisoformat(r["e"]), "strike": key[3],
                        "fam": r.get("fam"), "spot": b.get("spot"),
                        "call_oi": r.get("cOI"), "put_oi": r.get("pOI"), "call_vol": r.get("cV"), "put_vol": r.get("pV"),
                        "call_iv": r.get("cIV"), "put_iv": r.get("pIV"), "call_mid": r.get("cM"), "put_mid": r.get("pM"),
                        "call_gamma": r.get("cG"), "put_gamma": r.get("pG"), "ingested_at": stamp.replace(tzinfo=None)})
    return out


def write_snap(session, rows: list[dict]) -> int:
    from trading_intel.memory.models import OdChainSnap

    if not rows:
        return 0
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        for i in range(0, len(rows), 2000):
            session.execute(pg_insert(OdChainSnap.__table__).values(rows[i:i + 2000]).on_conflict_do_nothing())
    else:
        for i in range(0, len(rows), 2000):
            session.execute(OdChainSnap.__table__.insert().prefix_with("OR IGNORE"), rows[i:i + 2000])
    session.commit()
    return len(rows)


def save_snapshot(book: dict, stamp: dt.datetime) -> None:
    try:
        from trading_intel.config import Settings
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(Settings())() as s:
            n = write_snap(s, snap_rows(book, stamp))
        print("od_near.snap", stamp.strftime("%H:%M"), n, flush=True)
    except Exception as exc:
        print("od_near.snap_failed", str(exc)[:200], flush=True)


# 2026-12-12 (Mithil 16:39 "add pre-market chain also"): SPY / QQQ options trade 07:30-09:25 ET since 10/19. A second,
# always-on container (cvxmap-odpre, run_cvxmap_test.sh start) runs this with --pre-watch: the same pass every minute
# from 07:25 to 09:09 on trading days, then it waits for the next morning. cvxmap-odnear (started by cvxmap start 09:10)
# takes over from 09:10 to 16:20, so the two never pull at the same time.
PRE_START, PRE_END = dt.time(7, 25), dt.time(9, 9)


class _State:
    def __init__(self):
        self.last_cov = None
        self.last_snap = None


def do_pass(client, st: _State, stamp: dt.datetime, wide: bool = False) -> None:
    t0 = time.time()
    book = one_pass(client, stamp.date(), stamp, wide)
    book["generated"] = now_et().replace(tzinfo=None).isoformat(timespec="seconds")      # when the pull ENDED
    name = "od_near.json" if wide else VOL_FILE
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(book, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, DATA / name)
    if st.last_cov is None or (stamp - st.last_cov).total_seconds() >= COVER_EVERY_MIN * 60:
        write_coverage(book, stamp)
        st.last_cov = stamp
    try:
        archive_pass(book, stamp)
    except Exception as exc:
        print("od_near.archive_failed", str(exc)[:200], flush=True)
    slot = (stamp.hour * 60 + stamp.minute) // SNAP_EVERY_MIN
    if slot != st.last_snap:          # first pass, then once per 15-minute slot (a slow pass never skips a slot)
        save_snapshot(book, stamp)
        st.last_snap = slot
    print("od_near.pass", stamp.strftime("%H:%M"), {s: len((book.get(s) or {}).get("rows") or []) for s in SYMS},
          "calls", client.calls, "%.1fs" % (time.time() - t0), flush=True)


def in_pre_window(stamp: dt.datetime, trading: bool) -> bool:
    return trading and PRE_START <= stamp.time() < PRE_END


def main(argv=None) -> int:
    from trading_intel.clients.optionsdata import OptionsDataClient
    from trading_intel.config import get_settings
    from trading_intel.timeutils import is_trading_session

    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--pre-watch", action="store_true", help="pre-market only (07:25-09:09 ET), every trading day")
    ap.add_argument("--wide", action="store_true", help="the old 60-day +-10%% pull (~2 min a pass) -> od_near.json")
    a = ap.parse_args(argv)
    client = OptionsDataClient(get_settings())           # 2026-12-21: key from .env too (was: environment only)
    st = _State()
    while True:
        t0 = time.time()
        stamp = now_et()
        if a.pre_watch:
            if not in_pre_window(stamp, is_trading_session(stamp.date())):
                time.sleep(30)
                continue
        elif not a.once and (not is_trading_session(stamp.date()) or stamp.time() >= END):
            print("od_near.done", stamp.isoformat(timespec="minutes"), flush=True)
            return 0
        try:
            do_pass(client, st, stamp, a.wide)
        except Exception as exc:
            print("od_near.pass_failed", str(exc)[:200], flush=True)
            if a.once:
                raise
        if a.once:
            return 0
        time.sleep(max(5.0, 60.0 - (time.time() - t0)))

if __name__ == "__main__":
    raise SystemExit(main())
