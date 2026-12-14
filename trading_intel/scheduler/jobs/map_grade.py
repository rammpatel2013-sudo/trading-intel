"""Scheduled job (post-close): grade the morning MAP card against the tape (§7).

Walks every ``map_daily`` row that has levels but no grade, looks up that
session's SPX daily high / low / close in ``quotes_daily``, and writes the
verdict back onto the same row.

Deliberately re-runnable and patient:

* a row whose close is not banked yet is simply left alone, so the job can run
  before the EOD quote lands and pick it up tomorrow;
* only rows inside ``--lookback`` days are considered, so a long-dead row with
  a permanently missing quote can't make every future run scan the whole table;
* already-graded rows are never revisited, so a grade cannot silently change.

Run it after the daily quote job. Descriptor only (FlashAlpha rule 4).

Manual run:
    python -m trading_intel.scheduler.jobs.map_grade
"""

from __future__ import annotations

import argparse
import uuid
from datetime import date, timedelta
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.market.grading import grade_session
from trading_intel.memory.models import QuoteDaily
from trading_intel.synthesis.map_store import ungraded_rows
from trading_intel.timeutils import eastern_now, eastern_today

log = structlog.get_logger(__name__)

DEFAULT_LOOKBACK_DAYS = 14
_GRADE_COLS = (
    "bucket", "floor_touched", "cap_touched",
    "floor_held", "cap_held", "inside_range70", "wall_broke",
)


def _closes(session: Session, symbol: str, dates: list[date]) -> dict[date, QuoteDaily]:
    if not dates:
        return {}
    rows = session.execute(
        select(QuoteDaily).where(
            QuoteDaily.symbol == symbol, QuoteDaily.date.in_(dates)
        )
    ).scalars().all()
    return {r.date: r for r in rows}


# ── grade v2 + card sigma (2026-12-01, build-queue 0u #1 + #4) ─────────────────────────────────
DATA_DIR = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"
SIGMA_SOURCES = ("replay",)          # measured AM straddles only - never the map_iv estimate
V2_SINCE = date(2026, 10, 28)        # first session with a minute file (10/26-27 have none)


def _am_straddle(session: Session, symbol: str, day: date) -> tuple[float | None, str | None]:
    from trading_intel.memory.models import StraddleSnapshot as S

    r = session.execute(select(S.straddle, S.source).where(S.symbol == symbol, S.date == day)).first()
    if r is None or r[0] is None or (r[1] or "") not in SIGMA_SOURCES:
        return None, None
    return float(r[0]), r[1]


def _minute_path(session: Session, symbol: str, day: date, data_dir: Path) -> tuple[list[tuple[int, float]], str]:
    """SPX minute closes 09:31-16:00: bars_1m first, the cockpit minute log (flow_YYYYMMDD.ndjson) before 11/18
    or when the bars are missing. Raw - the caller filters."""
    from datetime import datetime, time

    from trading_intel.market.prices import minute_bars   # 2026-12-13: one bar per minute (house source order)

    t0, t1 = datetime.combine(day, time(9, 31)), datetime.combine(day, time(16, 0))
    rows = [(b["ts"], b["close"]) for b in minute_bars(session, symbol, t0, t1, inclusive_end=True)]
    seen: dict[int, float] = {}
    for ts, c in rows:
        if c is not None:
            seen[ts.hour * 60 + ts.minute] = float(c)
    if len(seen) >= 300:
        return sorted(seen.items()), "bars_1m"
    import json

    fp = data_dir / f"flow_{day.strftime('%Y%m%d')}.ndjson"
    if fp.exists():
        log_px: dict[int, float] = {}
        with open(fp, encoding="utf-8") as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                t = str(j.get("t") or "")[:5]
                if j.get("s") != symbol or not j.get("x") or not ("09:31" <= t <= "16:00"):
                    continue
                log_px[int(t[:2]) * 60 + int(t[3:5])] = float(j["x"])
        if len(log_px) > len(seen):
            return sorted(log_px.items()), "minute_log"
    return sorted(seen.items()), "bars_1m"


def run_v2(session: Session, *, symbol: str = "SPX", since: date | None = None, today: date | None = None,
           data_dir: Path | None = None, redo: bool = False) -> dict:
    """Card sigma -> fragility recompute -> grade v2 for every row since ``since`` that has levels and a close.

    Re-runnable: a row is (re)graded when it has no v2 grade yet, or always with ``redo``. A row whose AM straddle
    is not in straddle_snapshots yet waits (the 22:15 replay + vol_tab write it)."""
    from trading_intel.market import grading_v2 as G
    from trading_intel.market.minute_filter import clean_path
    from trading_intel.memory.models import MapDaily

    today = today or eastern_today()
    since = since or (today - timedelta(days=DEFAULT_LOOKBACK_DAYS))
    data_dir = data_dir or DATA_DIR
    q = select(MapDaily).where(MapDaily.symbol == symbol, MapDaily.date >= max(since, V2_SINCE),
                               MapDaily.date < today)
    if not redo:
        q = q.where(MapDaily.grade_v2.is_(None))
    done, wait_sigma, wait_close = 0, [], []
    for row in session.execute(q.order_by(MapDaily.date)).scalars().all():
        st, src = _am_straddle(session, symbol, row.date)
        sigma = G.sigma_from_straddle(st)
        if sigma is None:
            wait_sigma.append(row.date.isoformat())
            continue
        close = row.close
        if close is None:
            wait_close.append(row.date.isoformat())
            continue
        row.sigma_pts, row.sigma_src = sigma, src
        for k, v in G.fragility(sigma, row.frag_wall_move, row.frag_flip_move).items():
            setattr(row, k, v)
        path, path_src = _minute_path(session, symbol, row.date, data_dir)
        prev = session.execute(select(QuoteDaily.close).where(QuoteDaily.symbol == symbol, QuoteDaily.date < row.date)
                               .order_by(QuoteDaily.date.desc()).limit(1)).scalar()
        path = clean_path(path, prior_close=prev)
        if len(path) < 60:
            wait_close.append(row.date.isoformat())
            continue
        g = G.grade_session_v2({c: getattr(row, c) for c in (*G.LEVELS, "range70_lo", "range70_hi")},
                               path, sigma, close, prev)
        g["path_src"] = path_src
        row.grade_v2 = g
        row.graded_v2_at = eastern_now()
        done += 1
    session.commit()
    return {"graded_v2": done, "waiting_on_sigma": wait_sigma[:10], "waiting_on_path": wait_close[:10]}


def run(
    session: Session,
    *,
    symbol: str = "SPX",
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    today: date | None = None,
) -> int:
    """Grade what can be graded. Returns the number of rows written."""
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="map_grade")
    today = today or eastern_today()
    since = today - timedelta(days=lookback_days)

    pending = ungraded_rows(session, symbol, since=since)
    if not pending:
        bound.info("map_grade.nothing_pending", since=since.isoformat())
        try:
            bound.info("map_grade.v2", **run_v2(session, symbol=symbol, since=since, today=today))
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            bound.warning("map_grade.v2_failed", error=str(exc)[:160])
        return 0

    quotes = _closes(session, symbol, [r.date for r in pending])
    graded = 0
    waiting: list[str] = []
    for row in pending:
        q = quotes.get(row.date)
        if q is None or q.close is None:
            waiting.append(row.date.isoformat())
            continue
        verdict = grade_session(
            floor=row.floor,
            cap=row.cap,
            range70_lo=row.range70_lo,
            range70_hi=row.range70_hi,
            high=q.high,
            low=q.low,
            close=q.close,
        )
        if verdict["bucket"] is None:
            # No floor/cap banked that morning — nothing to grade, and leaving
            # the row ungraded would retry it forever. Mark it closed out.
            waiting.append(row.date.isoformat())
            continue
        row.high, row.low, row.close = q.high, q.low, q.close
        for col in _GRADE_COLS:
            setattr(row, col, verdict[col])
        row.graded_at = eastern_now()
        graded += 1

    session.commit()
    try:
        v2 = run_v2(session, symbol=symbol, since=since, today=today)
    except Exception as exc:  # noqa: BLE001 - v2 never blocks the old grade
        session.rollback()
        v2 = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    bound.info("map_grade.v2", **v2)
    bound.info(
        "map_grade.done",
        graded=graded,
        waiting_on_quotes=len(waiting),
        waiting_dates=waiting[:5],
    )
    return graded


def main() -> None:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbol", default="SPX")
    ap.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS)
    ap.add_argument("--v2-since", help="re-grade v2 (sigma, fragility, grade) for every row since this date")
    args = ap.parse_args()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    session_factory = make_session_factory(get_settings())
    with session_factory() as session:
        if args.v2_since:
            print(run_v2(session, symbol=args.symbol, since=date.fromisoformat(args.v2_since), redo=True))
            return
        run(session, symbol=args.symbol, lookback_days=args.lookback_days)
    _mf_width()


def _mf_width() -> None:
    """2026-12-14: score the Density cone widths (Straddle vs Model-free) on every new minute log. Never fails the job."""
    try:
        from trading_intel.vol import mf_width

        mf_width.run(DATA_DIR)
    except (OSError, ValueError, ArithmeticError, KeyError, TypeError) as exc:
        log.warning("map_grade.mf_width_failed", error=str(exc)[:200])


if __name__ == "__main__":
    main()
