"""wall_levels - call / put walls per name x DTE window, from THE one definition (2026-12-11 wall audit).

One rule for every name (greeks/wall_def.py: raw open interest since 12/21, matched-OI view beside it, call wall at or above the
price, put wall at or below it), one row per window in ``WINDOWS``. What it is read from:
    SPX / SPY / QQQ   the newest ``convex%`` book of ``oi_chain_eod`` (own-IV fix on the 08:35 one), through ``get_walls``
    every stock       2026-12-23: its full closing chain (chain_bank/daily.py); the evening pull only when that is missing
The same pass writes the stock's open interest, volume, gamma and 60-day walls of that chain on its ``oi_chain_daily`` row
(source ``cvforge_bank``), which the SQL roll-up then leaves alone.

Run after ``oi_chain_daily`` (append to the same evening DSM step; no new task):
    python -m trading_intel.scheduler.jobs.wall_levels            # newest day
    python -m trading_intel.scheduler.jobs.wall_levels --history  # stocks again, every session the full chain is stored
Descriptor only (rule 4).
"""

from __future__ import annotations

import gzip
import json
import sys
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from trading_intel.chain_bank import daily
from trading_intel.chain_bank.closing import INDEX3, is_close
from trading_intel.config import get_settings
from trading_intel.market.clean_iv import book_kind
from trading_intel.mcp.extra_tools import _latest_oi_ts, get_walls
from trading_intel.memory.db import make_session_factory
from trading_intel.memory.models import GreeksSnapshot, OiChainDaily, WallLevel
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

WINDOWS = (0, 7, 30, 60)   # DTE windows stored; the readers pick one
HISTORY_FROM = date(2026, 11, 24)   # the full chain's closing pulls start 11/23; the change in OI needs the day before
MIN_OI = 50_000            # liquid names only (calls + puts), same bar as the stock tab


def _book_kind(session: Session, sym: str, ts) -> str:
    return "am" if book_kind(session, sym, ts) == "am" else "eod"


FULL = "cvforge_bank"          # oi_chain_daily.source of a row whose totals come from the full chain
BATCH = 40


def _row(sym: str, day: date, book: str, w: int, res: dict, spot: float | None, source: str) -> WallLevel:
    magnet, mv = res.get("magnet") or {}, res.get("matched_view") or {}
    return WallLevel(
        symbol=sym, ts=day, book=book, dte_max=w,
        call_wall=res.get("call_wall"), call_wall_gxoi=res.get("call_wall_gxoi"),
        put_wall=res.get("put_wall"), put_wall_gxoi=res.get("put_wall_gxoi"),
        magnet=magnet.get("strike"), magnet_gxoi=magnet.get("gxoi"),
        spot=spot, matched_oi_removed=mv.get("matched_oi_removed", res.get("matched_oi_removed")),
        basis=res.get("basis"), matched_call_wall=mv.get("call_wall"), matched_put_wall=mv.get("put_wall"),
        source=source, ingested_at=eastern_now().replace(tzinfo=None))


def _compass(session: Session, sym: str, day: date, res: dict | None) -> None:
    """The name's compass row shows the owner's 60-day walls (its own evening build runs the same rule on the same chain)."""
    if res:
        session.execute(update(CompassDaily).where(CompassDaily.symbol == sym, CompassDaily.date == day)
                        .values(call_wall=res.get("call_wall"), put_wall=res.get("put_wall")))


def stocks(session: Session, day: date) -> tuple[int, set[str]]:
    """Every stock from its full closing chain of ``day``: (wall rows, names done). (0, nothing) when the bank has no close."""
    from trading_intel.market.prices import closes_on
    from trading_intel.timeutils import is_trading_session

    s = GreeksSnapshot
    lo = datetime.combine(day, time.min)
    pulls = [x for x in session.execute(select(s.ts).where(s.source == FULL, s.ts >= lo - timedelta(days=7),
                                                          s.ts < lo + timedelta(days=1)).distinct()).scalars() if is_close(x)]
    by_day = {x.date(): x for x in sorted(pulls)}
    if day not in by_day:
        return 0, set()
    prev = day - timedelta(days=1)
    while not is_trading_session(prev):
        prev -= timedelta(days=1)
    ts, ts0 = by_day[day], by_day.get(prev)
    vol = daily.volumes(session, ts)
    rows = {r.symbol: r for r in session.execute(select(OiChainDaily).where(OiChainDaily.ts == day)).scalars()}
    syms = sorted({x for x, v in vol.items() if v[2] >= MIN_OI} | (set(rows) & set(vol)) - set(INDEX3))
    syms = [x for x in syms if x not in INDEX3]
    px, n, done = closes_on(session, syms, day), 0, set()
    for i in range(0, len(syms), BATCH):
        part = syms[i:i + BATCH]
        now = daily.load(session, part, ts)
        before = daily.load(session, part, ts0) if ts0 else {}
        for sym in part:
            ch, spot = now.get(sym), px.get(sym) or vol[sym][3]      # the daily close lands late on some nights
            if not ch or not spot:                        # no price = no side rule = no wall
                continue
            res = daily.walls(ch, day, spot, WINDOWS)
            _compass(session, sym, day, res.get(60))
            if vol[sym][2] >= MIN_OI:
                session.execute(delete(WallLevel).where(WallLevel.symbol == sym, WallLevel.ts == day))
                for w, r in res.items():
                    session.merge(_row(sym, day, "eod", w, r, spot, FULL))
                    n += 1
            if (o := rows.get(sym)) is not None:
                tot = daily.totals(ch, before.get(sym))
                w60 = res.get(60) or {}
                tot |= {"source": FULL, "spot": spot, "call_volume": vol[sym][0], "put_volume": vol[sym][1],
                        **{k: w60.get(k) for k in ("call_wall", "call_wall_gxoi", "put_wall", "put_wall_gxoi")}}
                for k, v in tot.items():
                    if v is not None or "wall" in k:       # no session before: the evening pull's change stays
                        setattr(o, k, v)
            done.add(sym)
        session.commit()
        session.expire_all()
        rows = {r.symbol: r for r in session.execute(select(OiChainDaily).where(
            OiChainDaily.ts == day, OiChainDaily.symbol.in_(syms[i + BATCH:i + 2 * BATCH]))).scalars()}
    return n, done


def run(session: Session, *, day: date | None = None) -> int:
    """Walls for every liquid name on ``day`` (default: the newest oi_chain_daily day). Returns rows upserted."""
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="wall_levels")
    day = day or session.execute(select(func.max(OiChainDaily.ts))).scalar_one_or_none()
    if day is None:
        bound.info("wall_levels.no_days")
        return 0
    n, done = stocks(session, day)
    syms = session.execute(
        select(OiChainDaily.symbol).where(
            OiChainDaily.ts == day,
            (func.coalesce(OiChainDaily.call_oi, 0) + func.coalesce(OiChainDaily.put_oi, 0)) >= MIN_OI,
        )
    ).scalars().all()
    for sym in sorted(set(syms) - done):                  # the index funds, and a stock whose full chain is missing
        ts = _latest_oi_ts(session, sym)
        if ts is None or ts.date() != day:
            continue
        for w in WINDOWS:
            res = get_walls(session, sym, dte_max=w)
            if not res.get("found"):
                continue
            kind = _book_kind(session, sym, ts)
            session.merge(_row(sym, day, kind, w, res, res.get("spot"), "convex"))
            if w == 60 and kind == "eod":
                _compass(session, sym, day, res)
                session.execute(update(OiChainDaily).where(OiChainDaily.symbol == sym, OiChainDaily.ts == day).values(
                    **{k: res.get(k) for k in ("call_wall", "call_wall_gxoi", "put_wall", "put_wall_gxoi")}))
            n += 1
        if n % 400 == 0:
            session.commit()
    session.commit()
    bound.info("wall_levels.done", day=day.isoformat(), full_chain=len(done), other=len(set(syms) - done), rows=n)
    return n


def _keep_copy(session: Session) -> Path:
    """The rows the history run is about to replace, once, before it starts (the evening pulls behind them get pruned)."""
    p = Path("reports/archive/walls/before_full_chain_20261223.jsonl.gz")
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            for m in (OiChainDaily, WallLevel):
                for r in session.execute(select(*m.__table__.c).where(m.ts >= HISTORY_FROM)).mappings():
                    f.write(json.dumps({"table": m.__tablename__, **r}, default=str) + "\n")
        tmp.rename(p)
    return p


def history(session: Session) -> dict[str, int]:
    """Every stored session again, stocks only, oldest first (after the 2026-12-23 ship). Safe to run again."""
    print("wall_levels.copy_kept", _keep_copy(session), flush=True)
    out = {}
    for d in session.execute(select(OiChainDaily.ts).where(OiChainDaily.ts >= HISTORY_FROM).distinct()
                             .order_by(OiChainDaily.ts)).scalars():
        n, done = stocks(session, d)
        out[d.isoformat()] = len(done)
        print("wall_levels.history", d, "names", len(done), "rows", n, flush=True)
    return out


def load_walls(session: Session, symbol: str, *, dte_max: int = 60, days: int = 10, book: str | None = None) -> list[dict]:
    """The ONE reader: newest-first walls for ``symbol`` at the chosen DTE window (0, 7, 30 or 60)."""
    q = select(WallLevel).where(WallLevel.symbol == symbol.strip().upper(), WallLevel.dte_max == int(dte_max))
    if book:
        q = q.where(WallLevel.book == book)
    rows = session.execute(q.order_by(WallLevel.ts.desc(), WallLevel.book).limit(days)).scalars().all()
    return [{"date": r.ts, "book": r.book, "dte_max": r.dte_max, "call_wall": r.call_wall, "put_wall": r.put_wall,
             "call_wall_gxoi": r.call_wall_gxoi, "put_wall_gxoi": r.put_wall_gxoi, "magnet": r.magnet,
             "spot": r.spot, "matched_oi_removed": r.matched_oi_removed, "basis": r.basis,
             "matched_call_wall": r.matched_call_wall, "matched_put_wall": r.matched_put_wall} for r in rows]


if __name__ == "__main__":  # pragma: no cover
    s = get_settings()
    with make_session_factory(s)() as sess:
        if "--history" in sys.argv:
            print("wall_levels.history_done", history(sess))
            raise SystemExit(0)
        run(sess)
        from trading_intel.scheduler.jobs import wall_strength   # 2026-12-22: ETFs getting stronger / weaker

        wall_strength.nightly(sess)      # never raises
