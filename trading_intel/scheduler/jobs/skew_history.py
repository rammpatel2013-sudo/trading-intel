"""skew_history - created 2026-12-02 (skew board, alembic 0088). ONE-TIME back-fill, not a DSM task.

Mithil 12/01 16:22: "We should do one time history for all. Then build this." 12/02 14:25: "ok" to running it over
several nights, liquid names first.

What it does, name by name (most traded options first - the last chain-bank run's call + put contracts):
  1. as-traded daily closes for ~16 months (FMP via the CVForge passthrough),
  2. CVForge daily closes of every monthly option 12-100 days out on a strike grid around the price,
  3. vol/skew_hist.py -> per session 30- and 60-day 25-delta skew (put IV minus call IV) and ATM IV,
  4. compass_daily rows (rule 8) for those past sessions: iv30, iv60, skew25, skew25_60, skew_src 'hist'.
     A value the nightly Compass already wrote is never overwritten (COALESCE) - the bank wins.
The nightly Compass then reads these rows for skew_rank / skew_rank60 / iv_rank (jobs/compass.py merge_hist).

Pacing: CVForge calls capped per minute (default 450 of the ~830 the Research key allows, so the hourly chain bank,
fast spot and the day-trade tracker keep their share). Runs only outside 08:00-17:30 ET on weekdays (all day on
weekends); in the day it sleeps until 17:30, so ONE background start covers all nights. Resumable: finished names
are listed in reports/skew_history_state.json (job bookkeeping, not data) and skipped on the next start.

Start (NAS, once):
    sudo sh -c 'nohup bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_job.sh skew_history --per-min 450 \
        > /dev/null 2>&1 &'      (run_job.sh writes ~/ti_skew_history.log itself)
Progress: tail ~/ti_skew_history.log  (one "skew_history.name" line per name, "skew_history.done" at the end)
Options: --symbols HOOD,NVDA  --limit N  --per-min 450  --days 380  --anytime (ignore the quiet-hours rule)
         --state reports/<file>.json (own progress file for a second targeted run)
"""

from __future__ import annotations

import argparse
import json
import sys
import time as _time
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path

import structlog
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.chain_bank import BANK_SOURCE, INDEXES
from trading_intel.config import Settings, get_settings
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
STATE = Path("reports") / "skew_history_state.json"
QUIET_START, QUIET_END = time(17, 30), time(8, 0)    # weekdays: run from 17:30 to 08:00 ET
VALUE_COLS = ("iv30", "iv60", "skew25", "skew25_60")


def quiet(now: datetime) -> bool:
    """True when the back-fill may run: weekends, or weekdays 17:30-08:00 ET. Pure (tested)."""
    if now.weekday() >= 5:
        return True
    t = now.time()
    return t >= QUIET_START or t < QUIET_END


def seconds_to_quiet(now: datetime) -> float:
    """Seconds until the next quiet window opens (0 when already quiet). Pure (tested)."""
    if quiet(now):
        return 0.0
    return (datetime.combine(now.date(), QUIET_START) - now).total_seconds()


def universe(session: Session) -> list[str]:
    """Every name in the chain bank's latest run, most option contracts traded first (indexes left out)."""
    from trading_intel.memory.models import GreeksSnapshot as G

    last = session.execute(select(func.max(G.ts)).where(G.source == BANK_SOURCE)).scalar()
    if last is None:
        return []
    day0 = datetime.combine(last.replace(tzinfo=None).date(), time(0))
    # the closing pass banks every name; hourly runs only ~1,550 - take each name's last row that day
    rows = session.execute(select(G.symbol, func.max(func.coalesce(G.call_volume, 0) + func.coalesce(G.put_volume, 0)))
                           .where(G.source == BANK_SOURCE, G.ts >= day0, G.ts < day0 + timedelta(days=1))
                           .group_by(G.symbol)).all()
    skip = set(INDEXES)
    return [s for s, _ in sorted(rows, key=lambda r: (-(r[1] or 0), r[0])) if s and s not in skip]


def load_state(path: Path = STATE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"done": {}}


def save_state(st: dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=0, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def write_rows(session: Session, sym: str, rows: dict[date, dict], stamp: datetime) -> int:
    """Upsert the history into compass_daily without touching anything the nightly Compass wrote."""
    from trading_intel.memory.models_compass import CompassDaily as CD

    vals = [{"symbol": sym, "date": d, "skew_src": "hist", "computed_at": stamp,
             **{c: r.get(c) for c in VALUE_COLS}} for d, r in sorted(rows.items())]
    if not vals:
        return 0
    t = CD.__table__
    for i in range(0, len(vals), 500):
        stmt = pg_insert(t).values(vals[i:i + 500])
        ex = stmt.excluded
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "date"],
            set_={**{c: func.coalesce(t.c[c], ex[c]) for c in VALUE_COLS},
                  "skew_src": case((t.c.skew25.is_(None) & t.c.skew_src.is_(None), ex.skew_src), else_=t.c.skew_src)})
        session.execute(stmt)
    session.commit()
    return len(vals)


def one_name(hist, sym: str, today: date, days: int) -> dict[date, dict]:  # noqa: ANN001 - RRHistory
    from trading_intel.vol import skew_hist as SH

    start = today - timedelta(days=days)
    spot = hist.closes(sym, start - timedelta(days=SH.DTE_HI + 10), today, adjusted=False)
    if len(spot) < 60:
        return {}
    tasks = SH.tasks_for(sym, spot, start)
    bars = SH.fetch_bars(lambda tk, a, b: hist._bars(tk, a, b), tasks, workers=hist.workers)
    rows = SH.rows_from_bars({d: v for d, v in spot.items() if d >= start}, bars)
    return {d: r for d, r in rows.items() if d < today}     # today's row is the nightly Compass's


def run(session: Session, settings: Settings | None = None, *, symbols: list[str] | None = None,
        limit: int | None = None, per_min: int = 450, days: int = 380, anytime: bool = False,
        hist=None, sleep=_time.sleep, now=eastern_now, state_path: Path = STATE) -> dict:  # noqa: ANN001
    settings = settings or get_settings()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="skew_history")
    if hist is None:
        from trading_intel.clients.cvforge import CVForgeClient
        from trading_intel.vol.rr_history import RRHistory

        hist = RRHistory(CVForgeClient(settings, timeout=20.0), Path("reports") / "skew_history_tmp", per_min=per_min)
    st = load_state(state_path)
    names = [s.upper() for s in symbols] if symbols else universe(session)
    todo = [s for s in names if symbols or s not in st["done"]]
    if limit:
        todo = todo[:limit]
    bound.info("skew_history.start", names=len(names), todo=len(todo), done_before=len(st["done"]), per_min=per_min)
    written = priced = 0
    for i, s in enumerate(todo, 1):
        if not anytime:
            wait = seconds_to_quiet(now())
            if wait > 0:
                bound.info("skew_history.sleep_until_close", seconds=int(wait), next=s)
                sleep(wait)
        t0 = _time.time()
        try:
            rows = one_name(hist, s, now().date(), days)
            n = write_rows(session, s, rows, now().replace(microsecond=0, tzinfo=None))
        except Exception as exc:  # noqa: BLE001 - one bad name never stops the back-fill; it is retried next start
            session.rollback()
            bound.warning("skew_history.name_failed", symbol=s, error=str(exc)[:200])
            continue
        written += n
        priced += 1 if n else 0
        st["done"][s] = n
        st["last"] = now().isoformat(timespec="seconds")
        save_state(st, state_path)
        bound.info("skew_history.name", symbol=s, i=i, of=len(todo), rows=n, secs=round(_time.time() - t0, 1))
    out = {"names": len(todo), "priced": priced, "rows": written, "done_total": len(st["done"]),
           "left": max(0, len([x for x in names if x not in st["done"]]))}
    bound.info("skew_history.done", **out)
    try:
        from trading_intel.scheduler import track

        track.report(rows_attempted=len(todo), rows_written=written)
    except Exception:  # noqa: S110 - bookkeeping only
        pass
    return out


def main(argv: list[str] | None = None) -> int:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="skew_history")
    ap.add_argument("--symbols", default="")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--per-min", type=int, default=450)
    ap.add_argument("--days", type=int, default=380)
    ap.add_argument("--anytime", action="store_true")
    # 2026-12-10 (cross-asset vol board): a second, targeted run (--symbols ... --days 760) keeps its own progress file
    # so it never overwrites the progress of the all-names run going at the same time
    ap.add_argument("--state", default=str(STATE))
    a = ap.parse_args(argv)
    s = get_settings()
    syms = [x.strip() for x in a.symbols.split(",") if x.strip()] or None
    with make_session_factory(s)() as session:
        res = run(session, s, symbols=syms, limit=a.limit, per_min=a.per_min, days=a.days, anytime=a.anytime,
                  state_path=Path(a.state))
    print(json.dumps(res, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
