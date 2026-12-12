"""tape_health - created 2026-11-22. Did we capture the SPX tape today? (silent holes cost us 10/19, 10/22,
10/28-11/04, 11/06-11/11 - the tape has no history, a missed day is gone.)

For each session: SPX+SPXW prints and contracts in ``tas_prints``, vs (a) the Convex closing-book day volume in
``oi_chain_eod`` (source convex_eod, when stored) and (b) the median of the last 20 sessions; RTH half-hours with no
prints. status ok / thin (< 50% of median or of chain volume) / hole (an empty RTH half-hour, or < 15%).
Writes tape_coverage_daily (upsert on date+root) and sends a Telegram alert ONLY when status is not ok.

2026-12-04 (Mithil: "it should compare to itself"; "holiday light volume" alert is important; share of the total
volume not needed): every day 11/24-12/03 read "thin" at 37-44% of the chain volume while the capture ran every 30 s
with no empty half-hour - the share of the whole market's volume is not a capture test (the $5k floor keeps out a
share that moves with option prices), and the median only counted "ok" days, so it froze on the busy mid-November
week. Now:
  tape %   = today's contracts / median of OUR tape over the last 20 sessions (every session except holes)
  market % = the Convex closing-book SPX volume / its own 20-session median (is the whole market light?)
  hole  = an empty RTH half-hour, a 10+ minute gap, or tape % < 15
  light = tape % < 70 and market % < 80   -> light market day (holiday type), nothing wrong
  thin  = tape % < 70, market normal or not known -> capture short, check the capture
  ok    = everything else
Telegram (plain words) for the newest session when it is not ok, and for an older session only when its status
changes. coverage_pct is still stored (column kept) but no longer decides anything.

Run (NAS, chained after pos_packages in the existing DSM task "TI flow bank od" 17:25 - no new task):
    python -m trading_intel.scheduler.jobs.tape_health [--days 3]
"""

from __future__ import annotations

import argparse
import statistics
import sys
from datetime import date, datetime, time, timedelta

import structlog
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.config import get_settings
from trading_intel.positions.packages import to_et
from trading_intel.timeutils import eastern_now, eastern_today

log = structlog.get_logger(__name__)
ROOT_KEY = "SPX*"
LOW, HOLE = 70.0, 15.0  # tape % of its own normal: under LOW = look closer, under HOLE = hole
MKT_LIGHT = 80.0  # closing-book SPX volume under 80% of its own normal = the whole market traded light
GAP_MIN = 10  # RTH minutes in a row with no SPX print = a capture hole (11/25: 14:01-14:32 was rated only "thin")
from trading_intel.timeutils import EARLY_CLOSE, session_close  # noqa: E402  the one list (2026-12-12)


def rth_slots(d: date | None = None) -> list[str]:
    end = session_close(d) if d else time(16, 0)
    out, t = [], datetime(2000, 1, 1, 9, 30)
    while t.time() < end:
        out.append(f"{t:%H:%M}")
        t += timedelta(minutes=30)
    return out


def classify(
    contracts: float,
    median: float | None,
    chain_vol: float | None,
    chain_median: float | None,
    empty: list[str],
) -> tuple[float | None, float | None, str]:
    """-> (tape % of its own normal, market % of its own normal, status ok / light / thin / hole)."""
    vsm = contracts / median * 100.0 if median else None
    mkt = chain_vol / chain_median * 100.0 if chain_vol and chain_median else None
    if empty or (vsm is not None and vsm < HOLE):
        status = "hole"
    elif vsm is not None and vsm < LOW:
        status = "light" if mkt is not None and mkt < MKT_LIGHT else "thin"
    else:
        status = "ok"
    return vsm, mkt, status


def day_stats(session: Session, d: date) -> dict:
    q = text("SELECT ts, size FROM tas_prints WHERE trade_date = :d AND root IN ('SPX', 'SPXW')")
    slots = {s: 0 for s in rth_slots(d)}
    n, contracts, first, last = 0, 0.0, None, None
    seen: set[int] = set()
    for ts, size in session.execute(q, {"d": d}):
        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts)
        et = to_et(ts, d)
        n += 1
        contracts += float(size or 0)
        hm = f"{et:%H:%M}"
        first = hm if first is None or hm < first else first
        last = hm if last is None or hm > last else last
        slot = f"{et.hour:02d}:{0 if et.minute < 30 else 30:02d}"
        if slot in slots:
            slots[slot] += 1
            seen.add(et.hour * 60 + et.minute)
    empty = [s for s, c in slots.items() if c == 0] if n else rth_slots(d)
    if n and slots:
        gap = longest_gap(seen, 9 * 60 + 30, (session_close(d).hour * 60 + session_close(d).minute))
        if gap and gap[1] - gap[0] + 1 >= GAP_MIN:
            empty.append(f"gap {gap[0] // 60:02d}:{gap[0] % 60:02d}-{gap[1] // 60:02d}:{gap[1] % 60:02d}")
    return {
        "prints": n,
        "contracts": contracts,
        "first": first,
        "last": last,
        "empty": empty,
    }


def longest_gap(seen: set[int], start: int, end: int) -> tuple[int, int] | None:
    """Longest run of minutes in [start, end) with no print -> (first, last) minute of the run."""
    best, run_start = None, None
    for m in range(start, end + 1):
        if m < end and m not in seen:
            run_start = m if run_start is None else run_start
        elif run_start is not None:
            if best is None or (m - run_start) > (best[1] - best[0] + 1):
                best = (run_start, m - 1)
            run_start = None
    return best


def chain_volume(session: Session, d: date) -> float | None:
    q = text(
        "SELECT sum(volume) FROM oi_chain_eod WHERE symbol = 'SPX' AND source = 'convex_eod' "
        "AND ts >= :d AND ts < :d1"
    )
    try:
        v = session.execute(q, {"d": d, "d1": d + timedelta(days=1)}).scalar()
    except Exception:
        session.rollback()
        return None
    return float(v) if v else None


def median_before(session: Session, d: date, n: int = 20) -> float | None:
    """Median of OUR tape's contracts over the last n sessions before d - every session but holes (12/04: it used
    to count only "ok" days and froze on the busy mid-November week)."""
    q = text(
        "SELECT contracts FROM tape_coverage_daily WHERE root = :r AND date < :d AND status <> 'hole' "
        "AND prints > 0 ORDER BY date DESC LIMIT :n"
    )
    vals = [float(r[0]) for r in session.execute(q, {"r": ROOT_KEY, "d": d, "n": n}) if r[0]]
    return statistics.median(vals) if len(vals) >= 3 else None


def chain_median_before(session: Session, d: date, n: int = 20) -> float | None:
    """Median closing-book SPX volume over the last n sessions before d (the whole market's own normal)."""
    q = text(
        "SELECT chain_volume FROM tape_coverage_daily WHERE root = :r AND date < :d AND chain_volume > 0 "
        "ORDER BY date DESC LIMIT :n"
    )
    vals = [float(r[0]) for r in session.execute(q, {"r": ROOT_KEY, "d": d, "n": n}) if r[0]]
    return statistics.median(vals) if len(vals) >= 3 else None


def previous_status(session: Session, d: date) -> str | None:
    q = text("SELECT status FROM tape_coverage_daily WHERE root = :r AND date = :d")
    return session.execute(q, {"r": ROOT_KEY, "d": d}).scalar()


def alert_line(r: dict) -> str:
    """One plain-English Telegram line for a session that is not ok."""
    day = f"{r['date']:%a %m/%d}"
    tape = f"{r['vs_median_pct']:.0f}%" if r["vs_median_pct"] is not None else "?"
    mkt = r.get("market_pct")
    if r["status"] == "light":
        return (f"• {day}: LIGHT MARKET DAY - our tape {tape} of normal, the whole SPX options market "
                f"{mkt:.0f}% of normal. Nothing wrong with the capture.")
    if r["status"] == "thin":
        m = f"the market traded {mkt:.0f}% of normal" if mkt is not None else "market volume not known yet"
        return f"• {day}: CAPTURE SHORT - our tape {tape} of normal while {m}. Check the capture."
    gaps = f" · empty {r['empty_rth_slots']}" if r["empty_rth_slots"] else ""
    return f"• {day}: HOLE - {r['prints']:,} prints, tape {tape} of normal{gaps}. A missed tape can't be recovered."


HOLIDAYS = {
    date(2026, 11, 26),
    date(2026, 12, 25),
    date(2027, 1, 1),
    date(2027, 1, 18),
    date(2027, 2, 15),
    date(2027, 3, 26),
    date(2027, 5, 31),
    date(2027, 6, 18),
    date(2027, 7, 5),
    date(2027, 9, 6),
    date(2027, 11, 25),
    date(2027, 12, 24),
}  # NYSE full closes (2027-12-24 = Christmas observed)


def sessions(since: date, today: date, after_close: bool) -> list[date]:
    """Trading days from ``since`` to today (today only once the session is over). Calendar, not the tape -
    a day with NO prints must still show up as a hole."""
    out, d = [], since
    while d <= today:
        if d.weekday() < 5 and d not in HOLIDAYS and (d < today or after_close):
            out.append(d)
        d += timedelta(days=1)
    return out


def run(session: Session, days: int = 3, telegram: bool = True) -> list[dict]:
    from trading_intel.memory.models_positions import TapeCoverageDaily

    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    out, alerts = [], []
    now = eastern_now()
    days_list = sessions(
        eastern_today() - timedelta(days=days * 2 + 5), eastern_today(), now.time() >= time(16, 15)
    )[-days:]
    for d in days_list:
        st = day_stats(session, d)
        cv = chain_volume(session, d)
        vsm, mkt, status = classify(
            st["contracts"], median_before(session, d), cv, chain_median_before(session, d), st["empty"]
        )
        cov = st["contracts"] / cv * 100.0 if cv else None  # stored only; no longer decides the status
        before = previous_status(session, d)
        row = {
            "date": d,
            "root": ROOT_KEY,
            "prints": st["prints"],
            "contracts": st["contracts"],
            "chain_volume": cv,
            "coverage_pct": cov,
            "vs_median_pct": vsm,
            "first_et": st["first"],
            "last_et": st["last"],
            "empty_rth_slots": ",".join(st["empty"])[:200] or None,
            "status": status,
            "ingested_at": eastern_now(),
        }
        stmt = insert(TapeCoverageDaily).values(row)
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=["date", "root"],
                set_={k: getattr(stmt.excluded, k) for k in row if k not in ("date", "root")},
            )
        )
        session.commit()
        out.append(dict(row, market_pct=mkt))
        if status != "ok" and (d == days_list[-1] or before != status):
            alerts.append(out[-1])
        log.info(
            "tape_health.day",
            day=str(d),
            status=status,
            prints=st["prints"],
            tape_pct=vsm,
            market_pct=mkt,
        )
    if telegram and alerts:
        from trading_intel.clients.telegram import TelegramClient

        msg = ["<b>SPX tape - end of day</b>"] + [alert_line(r) for r in alerts]
        if any(r["status"] in ("thin", "hole") for r in alerts):
            msg.append("Check: sudo tail -50 ~/ti_tas_capture.log (tas capture task).")
        TelegramClient(get_settings()).send_message("\n".join(msg))
    return out


def main(argv: list[str] | None = None) -> int:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="tape_health")
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--no-telegram", action="store_true")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        for r in run(s, a.days, telegram=not a.no_telegram):
            print(
                r["date"],
                r["status"],
                r["prints"],
                r["vs_median_pct"],
                r["market_pct"],
                r["empty_rth_slots"],
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
