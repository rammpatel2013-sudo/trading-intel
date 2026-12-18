"""pos_ledger_full - created 2026-12-05. Full-chain SPX position ledger: every expiry, AM + PM settled.

Mithil 12/05 ("Build all"): the live ledger saw only PM-settled SPXW 0-30 DTE within +-300 pts (~18% of SPX OI).
This job rolls EVERY SPX contract from the nightly full-chain pull already in the DB - ``oi_chain_eod`` source
``cvx_full`` (PM) / ``cvx_full_set`` (AM), written by oi_chain_eod since 2026-11-23 - and scores each morning's
book against that morning's OI by DTE and settlement. Maths + definitions: trading_intel/positions/ledger_full.py.

Catch-up design (CLAUDE.md rule 5): each run processes every full-chain day after the last one in pos_full_ledger,
in date order, one commit per day; re-running changes nothing. A day whose pull looks partial (too few PM or AM rows)
stops the run so later days are not built on a hole - the next run picks it up.

Writes:  pos_full_ledger (book after each day)  ·  pos_full_health (each morning x group x book)
Reads:   oi_chain_eod (symbol SPX, source cvx_full / cvx_full_set; ``oi`` = that morning's OI)
Leaves alone: pos_days / pos_ledger / pos_ledger_v2 and the cockpit Ledger book.

2026-12-15: after a run that added a day, one Telegram card "Far-dated builds" (positions/far_builds.py: far upside
calls / far puts that opened >= 2,000, block opens, today's big far calls waiting for OI) - only when something is
flagged; ``--no-telegram`` skips it; ``--card`` sends it now without building; mute key ``pos_ledger_full``.

Run (NAS, chained right after oi_chain_eod in the existing DSM task "trading-intel daily" - no new task):
    python -m trading_intel.scheduler.jobs.pos_ledger_full
    python -m trading_intel.scheduler.jobs.pos_ledger_full --rebuild-from 2026-11-23   # wipe + rebuild from a day
    python -m trading_intel.scheduler.jobs.pos_ledger_full --show                      # last morning's health
Descriptors only (rule 4); no AI (rule 7).
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta

import structlog
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from trading_intel.config import get_settings
from trading_intel.positions.ledger_full import GROUPS, DayRow, Key, Pos, morning_health, roll
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

SYMBOL = "SPX"
SOURCES = {"cvx_full": "PM", "cvx_full_set": "AM"}
START = date(2026, 11, 23)  # first night of the full-chain pull with signed volume
MIN_PM, MIN_AM = 10_000, 3_000  # rows a complete pull has (11/23-12/04: PM 20.2k-22.7k, AM ~9.2k)
_BATCH = 5_000


def _day(x: date | datetime) -> date:
    return x.date() if isinstance(x, datetime) else x


def chain_days(session: Session) -> list[date]:
    from trading_intel.memory.models import OiChainEod

    t0 = datetime.combine(START, datetime.min.time())
    q = (
        select(OiChainEod.ts)
        .where(
            OiChainEod.symbol == SYMBOL, OiChainEod.source.in_(tuple(SOURCES)), OiChainEod.ts >= t0
        )
        .distinct()
    )
    return sorted({_day(t) for (t,) in session.execute(q)})


def load_rows(session: Session, d: date) -> dict[Key, DayRow]:
    from trading_intel.memory.models import OiChainEod

    t0 = datetime.combine(d, datetime.min.time())
    q = select(
        OiChainEod.source,
        OiChainEod.expiry,
        OiChainEod.strike,
        OiChainEod.cp,
        OiChainEod.dte,
        OiChainEod.oi,
        OiChainEod.vol_buy,
        OiChainEod.vol_sell,
    ).where(
        OiChainEod.symbol == SYMBOL,
        OiChainEod.source.in_(tuple(SOURCES)),
        OiChainEod.ts >= t0,
        OiChainEod.ts < t0 + timedelta(days=1),
    )
    out: dict[Key, DayRow] = {}
    for src, exp, k, cp, dte, oi, vb, vs in session.execute(q):
        exp = _day(exp)
        key = (SOURCES[src], exp, float(k), str(cp).upper()[:1])
        out[key] = DayRow(
            oi=float(oi) if oi is not None else None,
            net=float(vb or 0.0) - float(vs or 0.0),
            dte=int(dte) if dte is not None else (exp - d).days,
        )
    return out


def last_done(session: Session) -> date | None:
    from trading_intel.memory.models_ledger_full import PosFullLedger

    return session.execute(select(func.max(PosFullLedger.trade_date))).scalar()


def load_book(session: Session, d: date | None) -> dict[Key, Pos]:
    from trading_intel.memory.models_ledger_full import PosFullLedger

    if d is None:
        return {}
    q = select(
        PosFullLedger.settle,
        PosFullLedger.expiry,
        PosFullLedger.strike,
        PosFullLedger.cp,
        PosFullLedger.pos,
        PosFullLedger.pos_cap,
    ).where(PosFullLedger.trade_date == d)
    return {
        (s, _day(e), float(k), c): Pos(float(p), float(pc))
        for s, e, k, c, p, pc in session.execute(q)
    }


def complete(rows: dict[Key, DayRow]) -> bool:
    pm = sum(1 for k in rows if k[0] == "PM")
    return pm >= MIN_PM and len(rows) - pm >= MIN_AM


def write_day(
    session: Session, d: date, book: dict[Key, Pos], rows: dict[Key, DayRow], hl: dict
) -> int:
    from trading_intel.memory.models_ledger_full import PosFullHealth, PosFullLedger

    session.execute(delete(PosFullLedger).where(PosFullLedger.trade_date == d))
    session.execute(delete(PosFullHealth).where(PosFullHealth.as_of_date == d))
    now = eastern_now()
    recs = []
    for k, p in book.items():
        r = rows.get(k)
        recs.append(
            {
                "trade_date": d,
                "settle": k[0],
                "expiry": k[1],
                "strike": k[2],
                "cp": k[3],
                "dte": r.dte if r else (k[1] - d).days,
                "net": r.net if r else 0.0,
                "oi_am": r.oi if r else None,
                "pos": p.pos,
                "pos_cap": p.pos_cap,
                "ingested_at": now,
            }
        )
    for i in range(0, len(recs), _BATCH):
        session.execute(insert(PosFullLedger), recs[i : i + _BATCH])
    hrecs = [
        {"as_of_date": d, "grp": g, "book": b, **h, "ingested_at": now} for (g, b), h in hl.items()
    ]
    if hrecs:
        session.execute(insert(PosFullHealth), hrecs)
    session.commit()
    return len(recs)


def run(
    session: Session, rebuild_from: date | None = None, telegram: bool = False
) -> list[dict]:
    """Process every full-chain day not yet in pos_full_ledger. One summary per day processed."""
    from trading_intel.memory.models_ledger_full import PosFullHealth, PosFullLedger

    if rebuild_from is not None:
        session.execute(delete(PosFullLedger).where(PosFullLedger.trade_date >= rebuild_from))
        session.execute(delete(PosFullHealth).where(PosFullHealth.as_of_date >= rebuild_from))
        session.commit()
    done = last_done(session)
    book = load_book(session, done)
    out, written = [], 0
    for d in chain_days(session):
        if done is not None and d <= done:
            continue
        rows = load_rows(session, d)
        if not complete(rows):
            log.warning("pos_ledger_full.partial_day", day=str(d), rows=len(rows))
            break
        hl = morning_health(book, rows) if done is not None else {}
        book = roll(book, rows, d)
        written += write_day(session, d, book, rows, hl)
        s = {"day": str(d), "contracts": len(rows), "book_rows": len(book)}
        for g in ("all", "pm_0_30"):
            h = hl.get((g, "pos_cap"))
            if h:
                s[f"{g}_impossible_pct"] = h["impossible_size_pct"]
                s[f"{g}_oi_cov_pct"] = h["oi_cov_pct"]
        log.info("pos_ledger_full.day", **s)
        out.append(s)
        done = d
    try:
        from trading_intel.scheduler import track

        track.report(rows_attempted=written, rows_written=written)
    except Exception:
        pass
    log.info("pos_ledger_full.done", days=len(out), rows=written, last=str(done) if done else None)
    if telegram and out:
        send_far_builds(session)
    return out


def send_far_builds(session: Session) -> bool:
    """Far-dated builds card for the newest session whose OI change is known. Never breaks the ledger run."""
    from trading_intel.positions import far_builds as FB

    try:
        text_ = FB.card(FB.far_builds(session))
    except Exception as exc:
        session.rollback()
        log.warning("pos_ledger_full.far_builds_failed", err=str(exc))
        return False
    if not text_:
        return False
    from trading_intel.clients.telegram import TelegramClient

    return TelegramClient(get_settings()).send_message(text_)


def show(session: Session) -> list[str]:
    from trading_intel.memory.models_ledger_full import PosFullHealth

    last = session.execute(select(func.max(PosFullHealth.as_of_date))).scalar()
    if last is None:
        return ["no health rows yet"]
    rows = (
        session.execute(select(PosFullHealth).where(PosFullHealth.as_of_date == last))
        .scalars()
        .all()
    )
    by = {(r.grp, r.book): r for r in rows}
    lines = [f"morning {last}: group | above-OI % of size (raw / capped) | OI coverage %"]
    for g in GROUPS:
        a, c = by.get((g, "pos")), by.get((g, "pos_cap"))
        if a and c:
            imp = f"{a.impossible_size_pct} / {c.impossible_size_pct}"
            lines.append(f"  {g:9s} {imp} | {c.oi_cov_pct}  (n {c.n})")
    return lines


def main(argv: list[str] | None = None) -> int:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="pos_ledger_full")
    ap.add_argument("--rebuild-from", type=date.fromisoformat, default=None)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--card", action="store_true", help="send the far-dated builds card now and stop")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        if a.card:
            print("far-dated builds card sent" if send_far_builds(s) else "nothing flagged / not sent")
            return 0
        if not a.show:
            for r in run(s, a.rebuild_from, telegram=not a.no_telegram and a.rebuild_from is None):
                print(r)
        for line in show(s):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
