"""close_paper - created 2026-12-05. Nightly paper score of two close reads -> close_paper_marks.

  z16  15:30  SPX above / below its zero line projected to the close -> pred = toward the line; hit = close moved so
  mid  14:00, 15:00  buyers' Call/Put Centre midpoint (last 30 min, today's expiry) vs spot as a close target
Maths + why: trading_intel/market/close_paper.py. Book = the 08:35 SPX book (oi_chain_eod convex_am, today's expiry:
OI = prior close, IV = morning - the caveat of the first look) + today's 0DTE tape volume up to the mark. Spot =
median tape SPX within +-3 min of the mark; close = equity_bars SPX. Nothing is drawn or traded. Re-runs the last
``--days`` sessions (the close is corrected by the next quotes_daily); a session's rows are replaced.

    python -m trading_intel.scheduler.jobs.close_paper              # last 5 sessions
    python -m trading_intel.scheduler.jobs.close_paper --since 2026-11-12
    python -m trading_intel.scheduler.jobs.close_paper --report
Run (NAS): DSM "TI flow bank od" 17:25 - append `; bash .../run_job.sh close_paper` (no new task). Rule 4, no AI.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta

import structlog
from sqlalchemy import Integer, cast, delete, func, select, text
from sqlalchemy.orm import Session

from trading_intel.market import close_paper as CP
from trading_intel.scheduler.jobs.decay_line_score import _close, _spot_at, sessions
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

Z_MARK = "15:30"
MID_MARKS = ("14:00", "15:00")
WINDOW = 30  # minutes of buyers behind the midpoint
BOOK_SQL = text("SELECT strike, cp, oi, iv FROM oi_chain_eod WHERE symbol = 'SPX' AND source = 'convex_am' "
                "AND ts >= :a AND ts < :b AND expiry = :d")
TAPE_SQL = text("SELECT strike, cp, side, size, ts FROM tas_prints WHERE trade_date = :d AND root = 'SPXW' "
                "AND expiry = :d AND size > 0 AND NOT COALESCE(is_financing, false) AND ts >= :a AND ts < :b")


def _ts(x):  # noqa: ANN001, ANN202
    return datetime.fromisoformat(x) if isinstance(x, str) else x


def _at(day: date, mark: str) -> datetime:
    hh, mm = map(int, mark.split(":"))
    return datetime.combine(day, time(hh, mm))


def score_day(session: Session, day: date) -> list[dict]:
    from trading_intel.memory.models_paper import ClosePaperMark

    close = _close(session, day)
    book = [(float(k), str(cp)[:1].upper(), float(oi or 0), float(iv or 0))
            for k, cp, oi, iv in session.execute(BOOK_SQL, {"a": datetime.combine(day, time()), "b": datetime.combine(day, time(12)), "d": day})]
    open_t, z_t = _at(day, "09:30"), _at(day, Z_MARK)
    vol: dict = defaultdict(float)
    buys = []
    for k, cp, side, size, ts in session.execute(TAPE_SQL, {"d": day, "a": open_t, "b": _at(day, "16:00")}):
        ts, key = _ts(ts), (float(k), str(cp)[:1].upper())
        if ts < z_t:
            vol[key] += float(size)
        if side == "buy":
            buys.append((ts, key[0], key[1], float(size)))
    rows = []
    spot = _spot_at(session, day, Z_MARK)
    if book and spot:
        z = CP.zero_line([(k, cp, oi + vol.get((k, cp), 0.0), iv) for k, cp, oi, iv in book], spot)
        pred, hit = CP.score_side(spot, z, close)
        rows.append({"test": "z16", "mark": Z_MARK, "spot": spot, "level": z, "pred": pred, "hit": hit,
                     "n": int(sum(oi for _k, _c, oi, _iv in book) + sum(vol.values()))})
    for mark in MID_MARKS:
        t1 = _at(day, mark)
        s = _spot_at(session, day, mark)
        mid, n = CP.centre_mid((k, cp, q) for ts, k, cp, q in buys if t1 - timedelta(minutes=WINDOW) <= ts < t1)
        pred, hit = CP.score_side(s, mid, close)
        rows.append({"test": "mid", "mark": mark, "spot": s, "level": mid, "pred": pred, "hit": hit, "n": n})
    session.execute(delete(ClosePaperMark).where(ClosePaperMark.trade_date == day))
    now = eastern_now()
    for r in rows:
        lv, sp = r["level"], r["spot"]
        session.add(ClosePaperMark(trade_date=day, close=close, ingested_at=now,
                                   err_level=round(abs(close - lv), 2) if close is not None and lv is not None else None,
                                   err_spot=round(abs(close - sp), 2) if close is not None and sp is not None else None,
                                   **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}))
    session.commit()
    return rows


def report(session: Session) -> list[str]:
    from trading_intel.memory.models_paper import ClosePaperMark as M

    q = select(M.test, M.mark, func.count(M.hit), func.sum(cast(M.hit, Integer)), func.avg(M.err_level),
               func.avg(M.err_spot), func.sum(cast(M.err_level <= 10, Integer)), func.count(M.err_level)
               ).where(M.close.is_not(None)).group_by(M.test, M.mark).order_by(M.test, M.mark)
    out = ["test mark | direction hit (n) | mean |close-level| vs |close-spot| | level within 10 pts"]
    for t, m, n, h, el, es, w10, ne in session.execute(q):
        hr = f"{100 * (h or 0) / n:.0f}% ({n})" if n else "- (0)"
        e = f"{el:.1f} vs {es:.1f}" if el is not None and es is not None else "-"
        out.append(f"  {t:4s} {m} | {hr} | {e} | {w10 or 0} of {ne}")
    return out


def run(session: Session, *, days: int = 5, since: date | None = None) -> dict[str, int]:
    done = {}
    for d in sessions(session, days, since):
        done[d.isoformat()] = len([r for r in score_day(session, d) if r["level"] is not None])
    log.info("close_paper.done", sessions=len(done))
    return done


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="close_paper")
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--since")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        if not a.report:
            for k, v in run(s, days=a.days, since=date.fromisoformat(a.since) if a.since else None).items():
                print(k, v)
        for line in report(s):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
