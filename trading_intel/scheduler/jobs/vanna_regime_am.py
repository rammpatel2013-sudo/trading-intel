"""vanna_regime_am - 2026-12-20, Claude for Mithil. Stores the SPX vanna-regime numbers of the 08:35 book.

Mithil 12/20 05:12: "yes to all recommondation and fixing data gap as long as u follow rules of how we collect and
store and pull data". Pull (the 08:35 book is already pulled by index_walls_am) -> store (one sd_levels row per
session, book 'am835', ts = that day 08:35, migration 0116) -> show (the Vanna tab reads sd_levels only).

Maths: trading_intel/greeks/vanna_regime.py (house defs, OI weight, near = 1-8 days). Book: positions/book_data.
load_book - the 08:35 SPX book (convex_am = PM SPXW + convex_am_set = AM SPX monthlies, split apart since 10/26) or,
when that pull failed (12/16), the same day's closing book (same OI, closing IVs). AM monthlies settling at that
day's open are left out. Spot: market/book_spot (the ONE place that picks a book's spot: prior close for an AM book).
Rate: defs.load_rate_curve. Derived and rebuildable: a re-run replaces the row's numbers (ON CONFLICT DO UPDATE).

Also here (one-time back-fills, the same maths):
  --since 2026-07-28        08:35 rows for every session with a book
  --intraday-since 2026-12-01   book 'all' minute rows from the stored 30-minute Convex pulls (greeks_chain
                            convex_min, expiries <= 31 days, the minute pull's reach) + last night's optionsdata full
                            chain beyond 31 days - the same pool sd_live uses live. Fills only the 0116 columns.

Run: a step at the end of index_walls_am (DSM 08:35, no new task); after it the Vanna page is rebuilt.
    python -m trading_intel.scheduler.jobs.vanna_regime_am [--day 2026-12-18] [--since D] [--intraday-since D]
Descriptor only (rule 4): no alert, no signal row.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, time, timedelta

import structlog
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.greeks import defs as D
from trading_intel.greeks import vanna_regime as VR
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)

SYMBOL = "SPX"
AM_CLOCK = time(8, 35)
B30_DAYS = 31            # the Convex minute pull's reach (book30 / greeks_chain convex_min) - sd_live.B30_DAYS


def _iv(x) -> float | None:  # noqa: ANN001
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v <= 0:
        return None
    return v / 100.0 if v > 3.0 else v


def _d(x) -> date:  # noqa: ANN001
    return x if isinstance(x, date) and not isinstance(x, datetime) else date.fromisoformat(str(x)[:10])


def legs_from_book(book: dict, day: date) -> list[dict]:
    """book_data.load_book {(root, expiry, strike, cp): {oi, iv}} -> vanna_regime legs. AM (root SPX) contracts that
    settle at or before this day's open are dropped (already gone by the session)."""
    by: dict[tuple, dict] = {}
    for (root, e, k, cp), v in book.items():
        fam = "AM" if root == "SPX" else "PM"
        if fam == "AM" and e <= day:
            continue
        g = by.setdefault((root, e, k), {"e": e, "fam": fam, "k": float(k)})
        p = "c" if cp == "C" else "p"
        g[p + "OI"], g[p + "IV"] = v.get("oi"), _iv(v.get("iv"))
    return list(by.values())


def _upsert(session: Session, rows: list[dict], cols: tuple[str, ...]) -> int:
    from trading_intel.memory.models import SdLevel

    if not rows:
        return 0
    keys = list(dict.fromkeys(k for r in rows for k in r))
    rows = [{k: r.get(k) for k in keys} for r in rows]
    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as ins
    else:
        from sqlalchemy.dialects.sqlite import insert as ins
    st = ins(SdLevel.__table__).values(rows)
    st = st.on_conflict_do_update(index_elements=["ts", "symbol", "book"],
                                  set_={c: getattr(st.excluded, c) for c in cols})
    session.execute(st)
    session.commit()
    return len(rows)


def am_row(session: Session, day: date) -> dict | None:
    """The 'am835' sd_levels row for ``day`` (not written), or None when there is no book or no spot."""
    from trading_intel.market.book_spot import book_spot
    from trading_intel.positions.book_data import load_book

    book = load_book(session, day)
    if not book:
        return None
    sp = book_spot(session, SYMBOL, datetime.combine(day, time(0)))
    if not sp:
        log.warning("vanna_regime_am.no_spot", day=day.isoformat())
        return None
    S = float(sp["spot"])
    asof = datetime.combine(day, AM_CLOCK)
    curve = D.load_rate_curve(session, day)
    legs = legs_from_book(book, day)
    r = VR.regime_read(legs, S, asof, curve)
    if r is None:
        return None
    kind = "08:35 book" if any(k[0] == "SPXW" for k in book) and sp.get("kind") == "am" else "closing book (no 08:35)"
    note = f"{kind}; spot {sp.get('rule', '')}"[:120]
    return {"ts": asof, "symbol": SYMBOL, "book": VR.AM_BOOK, "spot": S, "n_contracts": len(legs), "note": note,
            "ingested_at": eastern_now().replace(tzinfo=None), **r}


def write_am(session: Session, day: date) -> bool:
    row = am_row(session, day)
    if row is None:
        log.warning("vanna_regime_am.no_row", day=day.isoformat())
        return False
    _upsert(session, [row], VR.COLS + ("spot", "n_contracts", "note", "ingested_at"))
    log.info("vanna_regime_am.row", day=day.isoformat(), vex_near_bn=row.get("vex_near_bn"))
    return True


# ------------------------------------------------------------------ intraday back-fill (stored 30-minute pulls)
def far_legs(session: Session, day: date, beyond: date) -> list[dict]:
    """Expiries after ``beyond`` from the newest optionsdata full chain before ``day`` (sd_live.far_legs' pool)."""
    last = session.execute(text("SELECT max(ts) FROM oi_chain_eod WHERE symbol = :s AND source LIKE 'od_full%' "
                                "AND ts < :d"), {"s": SYMBOL, "d": datetime.combine(day, time(0))}).scalar()
    if not last:
        return []
    by: dict[tuple, dict] = {}
    for src, e, k, cp, oi, iv in session.execute(text(
            "SELECT source, expiry, strike, cp, oi, iv FROM oi_chain_eod WHERE symbol = :s AND ts = :t "
            "AND source LIKE 'od_full%' AND expiry > :e"), {"s": SYMBOL, "t": last, "e": beyond}):
        root = src.split(":", 1)[1] if ":" in src else SYMBOL
        g = by.setdefault((root, _d(e), float(k)), {"e": _d(e), "k": float(k), "fam": "AM" if root == "SPX" else "PM"})
        p = "c" if cp == "C" else "p"
        g[p + "OI"], g[p + "IV"] = oi, _iv(iv)
    return list(by.values())


def intraday_rows(session: Session, since: date, until: date) -> list[dict]:
    """sd_levels book 'all' rows (0116 columns + spot) from every stored whole-book Convex pull (:00 / :30)."""
    tss = [r[0] for r in session.execute(text(
        "SELECT ts FROM greeks_chain WHERE symbol = :s AND source = 'convex_min' AND ts >= :a AND ts < :b "
        "GROUP BY ts HAVING count(*) > 1000 ORDER BY ts"),
        {"s": SYMBOL, "a": datetime.combine(since, time(0)), "b": datetime.combine(until + timedelta(days=1), time(0))})]
    out, far_cache, curves = [], {}, {}
    for ts in tss:
        et = ts.replace(tzinfo=None, second=0, microsecond=0)      # Eastern saved as UTC (see sd_levels notes)
        day = et.date()
        if not (time(9, 30) <= et.time() <= time(16, 0)) or not is_trading_session(day):
            continue
        rows = session.execute(text(
            "SELECT root, expiry, strike, cp, oi, iv, spot FROM greeks_chain WHERE symbol = :s "
            "AND source = 'convex_min' AND ts = :t"), {"s": SYMBOL, "t": ts}).all()
        spots = sorted(float(r[6]) for r in rows if r[6])
        if not spots:
            continue
        S = spots[len(spots) // 2]
        by: dict[tuple, dict] = {}
        for root, e, k, cp, oi, iv, _sp in rows:
            e = _d(e)
            if e > day + timedelta(days=B30_DAYS):
                continue
            fam = "AM" if root == "SPX" else "PM"
            g = by.setdefault((root, e, float(k)), {"e": e, "k": float(k), "fam": fam})
            p = "c" if cp == "C" else "p"
            g[p + "OI"], g[p + "IV"] = oi, _iv(iv)
        if day not in far_cache:
            far_cache[day] = far_legs(session, day, day + timedelta(days=B30_DAYS))
            curves[day] = D.load_rate_curve(session, day)
        r = VR.regime_read(list(by.values()) + far_cache[day], S, et, curves[day])
        if r is None:
            continue
        out.append({"ts": et, "symbol": SYMBOL, "book": VR.LIVE_BOOK, "spot": S,
                    "note": "back-fill: stored 30-min pull + od_full far", **r})
    return out


def sessions_with_book(session: Session, since: date, until: date) -> list[date]:
    from trading_intel.positions.book_data import book_dates

    return [d for d in book_dates(session, since) if d <= until]


def run(session: Session, *, day: date | None = None, page: bool = True) -> bool:
    """Daily step (end of index_walls_am): today's 'am835' row, then the Vanna page. Never raises."""
    day = day or eastern_now().date()
    ok = False
    try:
        if is_trading_session(day):
            ok = write_am(session, day)
    except Exception as exc:  # noqa: BLE001 - a step after the book pull must never cost the book
        session.rollback()
        log.warning("vanna_regime_am.failed", error=str(exc)[:200])
    if page:
        try:
            from trading_intel.dashboard import vanna_regime_view

            vanna_regime_view.write_page(session)
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            log.warning("vanna_regime_am.page_failed", error=str(exc)[:200])
    return ok


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="vanna_regime_am")
    ap.add_argument("--day")
    ap.add_argument("--since", help="back-fill the 08:35 rows from this day")
    ap.add_argument("--intraday-since", help="back-fill book 'all' rows from the stored 30-minute pulls")
    ap.add_argument("--no-page", action="store_true")
    a = ap.parse_args(argv)
    today = eastern_now().date()
    with make_session_factory(get_settings())() as s:
        if a.since:
            n = sum(write_am(s, d) for d in sessions_with_book(s, date.fromisoformat(a.since), today))
            print(f"vanna_regime_am: {n} morning rows")
        if a.intraday_since:
            rows = intraday_rows(s, date.fromisoformat(a.intraday_since), today)
            for i in range(0, len(rows), 200):
                _upsert(s, rows[i:i + 200], VR.COLS)
            print(f"vanna_regime_am: {len(rows)} intraday rows")
        if not a.since and not a.intraday_since:
            run(s, day=date.fromisoformat(a.day) if a.day else today, page=not a.no_page)
        elif not a.no_page:
            from trading_intel.dashboard import vanna_regime_view

            vanna_regime_view.write_page(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
