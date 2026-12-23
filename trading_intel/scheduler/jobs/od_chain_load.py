"""od_chain_load - created 2026-12-12. THE one optionsdata.ai loader (Single Definition Plan, decision 4).

Mithil 12/12: optionsdata.ai is the single options source ("same data", "beta is over n now live"); "where the
truth lives": only one loader per vendor reads the vendor's files, everything else reads the database.

od_nightly (16:20) saves every expiry of the full chain to reports/optionsdata/<YYYYMMDD>/<SYM>.csv.gz. This job
reads those files ONCE and writes, per contract, into the owner table ``oi_chain_eod``:
    source  'od_full:<root>'   (root kept apart: SPX monthly AM 'SPX' vs weekly PM 'SPXW' share an expiry date;
                                readers of every root use LIKE 'od_full%'; 'convex%' readers are untouched)
    ts      the session close of the folder's day (16:00, 13:00 on a half day) - the session the data belongs to
    oi      the vendor's open interest (as of the PREVIOUS close - optionsdata's file for day X carries it)
    volume / iv / delta / gamma / bid / ask / gxoi (= gamma x OI per share, the Convex convention)
and one ``pull_coverage`` row per symbol (expiries listed vs loaded, strike span vs spot) - the background
coverage check (not drawn on the map).

Run (NAS, chained at the end of od_nightly - no new task):
    python -m trading_intel.scheduler.jobs.od_chain_load [--day 2026-12-11] [--all] [--symbols SPX,SPY]
Descriptor data (rule 4); no AI (rule 7). Upsert on the oi_chain_eod key - re-runnable.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import sys
from datetime import date, datetime
from pathlib import Path

import structlog
from sqlalchemy.orm import Session

from trading_intel.clients.optionsdata import contracts
from trading_intel.timeutils import eastern_now, is_trading_session, session_close

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
OD_DIR = ROOT / "reports" / "optionsdata"
SOURCE = "od_full"
csv.field_size_limit(10_000_000)


def _rows(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _listed_expiries(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    return {r["expiration"] for r in _rows(path) if r.get("record") == "term" and r.get("expiration")}


def records(sym: str, day: date, rows: list[dict]) -> list[dict]:
    """optionsdata chain rows -> oi_chain_eod rows (one per contract)."""
    ts = datetime.combine(day, session_close(day))
    out = []
    for c in contracts(rows).values():
        try:
            exp = date.fromisoformat(str(c.get("expiration"))[:10])
        except ValueError:
            continue
        cp = (c.get("right") or "")[:1].upper()
        if cp not in ("C", "P") or c.get("strike") is None or exp < day:
            continue
        oi = c.get("oi")
        g = c.get("gamma")
        out.append({
            "symbol": sym, "ts": ts, "source": f"{SOURCE}:{c.get('root') or sym}", "expiry": exp,
            "strike": float(c["strike"]), "cp": cp, "dte": (exp - day).days,
            "oi": None if oi is None else int(round(oi)),
            "volume": None if c.get("volume") is None else int(round(c["volume"])),
            "delta": c.get("delta"), "gamma": g, "iv": c.get("iv"),
            "gxoi": None if (g is None or oi is None) else g * oi,
            "dxoi": None if (c.get("delta") is None or oi is None) else c["delta"] * oi,
            "bid_price": c.get("bid"), "ask_price": c.get("ask"),
        })
    return out


def coverage(sym: str, day: date, recs: list[dict], listed: set[str], ts: datetime) -> dict:
    """One pull_coverage row: what this load holds vs what the vendor lists."""
    exps = sorted({r["expiry"] for r in recs})
    ks = [r["strike"] for r in recs]
    fwd = [r for r in recs if r["dte"] == min((x["dte"] for x in recs), default=0)]
    spot = None
    if fwd:   # spot proxy: the strike where call and put mids cross on the front expiry (parity, r ~ 0 over a day)
        by = {}
        for r in fwd:
            if r["bid_price"] is not None and r["ask_price"] is not None:
                by.setdefault(r["strike"], {})[r["cp"]] = (r["bid_price"] + r["ask_price"]) / 2
        pairs = sorted((abs(v["C"] - v["P"]), k + v["C"] - v["P"]) for k, v in by.items() if "C" in v and "P" in v)
        spot = pairs[0][1] if pairs else None
    return {"source": SOURCE, "symbol": sym, "ts": ts, "n_expiries": len(exps),
            "n_listed": len(listed) or None, "first_expiry": exps[0] if exps else None,
            "last_expiry": exps[-1] if exps else None, "strike_lo": min(ks) if ks else None,
            "strike_hi": max(ks) if ks else None, "spot": spot,
            "lo_pct": None if not (ks and spot) else round(min(ks) / spot - 1, 4),
            "hi_pct": None if not (ks and spot) else round(max(ks) / spot - 1, 4),
            "rows": len(recs), "ingested_at": eastern_now()}


def load_day(session: Session, day: date, symbols: list[str] | None = None, base: Path = OD_DIR) -> dict:
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from trading_intel.memory.models import OiChainEod, PullCoverage

    folder = base / f"{day:%Y%m%d}"
    if not folder.is_dir():
        return {"day": day.isoformat(), "loaded": 0, "note": "no folder"}
    syms = symbols or sorted(p.name.split(".")[0] for p in folder.glob("*.csv.gz") if "_" not in p.name)
    done = {}
    dialect = session.bind.dialect.name if session.bind is not None else ""
    for sym in syms:
        p = folder / f"{sym}.csv.gz"
        if not p.is_file():
            continue
        recs = records(sym, day, _rows(p))
        if not recs:
            continue
        ts = recs[0]["ts"]
        if dialect == "postgresql":
            for i in range(0, len(recs), 2000):
                st = pg_insert(OiChainEod.__table__).values(recs[i:i + 2000])
                upd = {c: st.excluded[c] for c in ("dte", "oi", "volume", "delta", "gamma", "iv", "gxoi", "dxoi",
                                                   "bid_price", "ask_price")}
                session.execute(st.on_conflict_do_update(constraint="uq_oi_chain_eod", set_=upd))
        else:   # tests (SQLite): delete + insert the day's rows
            session.query(OiChainEod).filter(OiChainEod.symbol == sym, OiChainEod.ts == ts,
                                             OiChainEod.source.like(f"{SOURCE}%")).delete(synchronize_session=False)
            session.bulk_insert_mappings(OiChainEod, recs)
        cov = coverage(sym, day, recs, _listed_expiries(folder / f"{sym}_underlying.csv.gz"), ts)
        session.merge(PullCoverage(**cov))
        session.commit()
        done[sym] = len(recs)
    log.info("od_chain_load.done", day=day.isoformat(), symbols=done)
    return {"day": day.isoformat(), "loaded": sum(done.values()), "symbols": done}


def od_oi(session: Session, day: date, symbol: str = "SPX") -> dict | None:
    """THE reader for optionsdata OI: {(root, expiry, strike, cp): oi} for the session ``day``; None if not loaded.
    (Replaces pos_packages' own file reader - decision 4, no side doors.)"""
    from sqlalchemy import text

    rows = session.execute(text(
        "SELECT source, expiry, strike, cp, oi FROM oi_chain_eod WHERE symbol = :s AND source LIKE 'od_full%' "
        "AND ts >= :a AND ts < :b"), {"s": symbol, "a": datetime.combine(day, datetime.min.time()),
                                      "b": datetime.combine(day, datetime.max.time())}).all()
    if not rows:
        return None
    out = {}
    for src, exp, k, cp, oi in rows:
        e = exp if isinstance(exp, date) else date.fromisoformat(str(exp)[:10])
        out[(src.split(":", 1)[1] if ":" in src else symbol, e, float(k), cp)] = float(oi or 0)
    return out


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--all", action="store_true", help="every folder under reports/optionsdata not loaded yet")
    ap.add_argument("--symbols")
    a = ap.parse_args(argv)
    syms = [s.strip().upper() for s in a.symbols.split(",")] if a.symbols else None
    days = []
    if a.all:
        days = sorted(datetime.strptime(p.name, "%Y%m%d").date() for p in OD_DIR.glob("2*") if p.is_dir())
    else:
        days = [date.fromisoformat(a.day) if a.day else eastern_now().date()]
    with make_session_factory(get_settings())() as s:
        for d in days:
            if not is_trading_session(d):
                continue
            print(load_day(s, d, syms))
    if not a.all and days and is_trading_session(days[0]):
        from trading_intel.scheduler.jobs.house_vol import hook   # 2026-12-22: IV / skew owner for SPX, SPY, QQQ + big seven

        hook("early", days[0])
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
