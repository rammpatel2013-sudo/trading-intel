"""pos_ledger_tape - created 2026-12-05. The full-chain SPX ledger signed from OUR tape, two rules side by side.

Mithil 12/05: "26 expiries not enough for our ledger"; "i care more about collecting data ... what matter is buy or
sell split and appropriate assignment". pos_ledger_full signs every contract with Convex's per-leg buy/sell split.
On 12/04 the tape (tas_prints, $5k floor) covered ~90-100% of far-dated SPX volume and 73-87% of it was spread
legs, so how a spread print is signed decides whether a far-dated book is right. This job builds the same every-
expiry book from the tape twice (trading_intel/positions/tape_sign.py):
    leg  lad-v2 - every print by its own quote position (the test ladder's live rule)
    pkg  lad-v1 - one side per spread package (vertical / ratio / fly / condor / iron), singles by quote
and scores each one against the next morning's OI exactly like pos_ledger_full (impossible size %, OI coverage %)
plus agree_cvx_pct = share of the session's tape size whose sign matches Convex's net on the same contract.
Read the rules against each other (same prints); against Convex only loosely (the tape skips prints under $5k).

Catch-up (rule 5): every full-chain day after the last one in pos_tape_ledger, in order, one commit per day, both
rules. A day whose chain pull is partial, or with no tape, stops the run (the next run picks it up).
Reads tas_prints (root SPX / SPXW / SPXO) + oi_chain_eod (cvx_full*, via pos_ledger_full.load_rows).
Writes pos_tape_ledger + pos_tape_health only. Descriptors only (rule 4); no AI (rule 7).

Run (NAS, chained after pos_ledger_full in "trading-intel daily" - no new task):
    python -m trading_intel.scheduler.jobs.pos_ledger_tape
    python -m trading_intel.scheduler.jobs.pos_ledger_tape --rebuild-from 2026-11-23
    python -m trading_intel.scheduler.jobs.pos_ledger_tape --show
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from datetime import date, datetime

import structlog
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.orm import Session

from trading_intel.config import get_settings
from trading_intel.positions import tape_sign
from trading_intel.positions.ledger_full import GROUPS, DayRow, Key, Pos, groups_for, morning_health, roll
from trading_intel.scheduler.jobs import pos_ledger_full as full
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

RULES = ("leg", "pkg")
AM_ROOTS = ("SPX", "SPXO")
_BATCH = 5_000
TAPE_SQL = text(
    "SELECT ts, root, expiry, strike, cp, side, size, quote_loc, spread_leg, is_financing FROM tas_prints "
    "WHERE trade_date = :d AND root IN ('SPX', 'SPXW', 'SPXO') AND size > 0 AND expiry IS NOT NULL "
    "AND strike IS NOT NULL AND cp IN ('C', 'P')"
)


def _day(x: date | datetime | str) -> date:
    if isinstance(x, str):          # SQLite (tests) hands raw-SQL dates back as text
        return date.fromisoformat(x[:10])
    return x.date() if isinstance(x, datetime) else x


def _ts(x: datetime | str) -> datetime:
    return datetime.fromisoformat(x) if isinstance(x, str) else x


def load_tape(session: Session, d: date) -> list[dict]:
    out = []
    for r in session.execute(TAPE_SQL, {"d": d}):
        m = r._mapping
        settle = "AM" if m["root"] in AM_ROOTS else "PM"
        exp = _day(m["expiry"])
        out.append({
            "key": (settle, exp, float(m["strike"]), m["cp"]), "expiry_key": (settle, exp),
            "strike": float(m["strike"]), "cp": m["cp"], "ts": _ts(m["ts"]), "size": int(m["size"]),
            "quote_loc": m["quote_loc"], "side": m["side"], "spread_leg": bool(m["spread_leg"]),
            "is_financing": bool(m["is_financing"]),
        })
    return out


def agreement(tape: dict[Key, float], rows: dict[Key, DayRow]) -> dict[str, float | None]:
    """{group: % of tape size (contracts where tape AND Convex are non-zero) whose sign matches Convex}."""
    tot: dict[str, float] = defaultdict(float)
    hit: dict[str, float] = defaultdict(float)
    for k, n in tape.items():
        r = rows.get(k)
        if not n or r is None or not r.net:
            continue
        for g in groups_for(k, r.dte):
            tot[g] += abs(n)
            if (n > 0) == (r.net > 0):
                hit[g] += abs(n)
    return {g: round(100.0 * hit[g] / t, 2) if t else None for g, t in tot.items()}


def last_done(session: Session) -> date | None:
    from trading_intel.memory.models_ledger_tape import PosTapeLedger

    return session.execute(select(func.max(PosTapeLedger.trade_date))).scalar()


def load_books(session: Session, d: date | None) -> dict[str, dict[Key, Pos]]:
    from trading_intel.memory.models_ledger_tape import PosTapeLedger

    books: dict[str, dict[Key, Pos]] = {r: {} for r in RULES}
    if d is None:
        return books
    q = select(PosTapeLedger.rule, PosTapeLedger.settle, PosTapeLedger.expiry, PosTapeLedger.strike,
               PosTapeLedger.cp, PosTapeLedger.pos, PosTapeLedger.pos_cap).where(PosTapeLedger.trade_date == d)
    for rule, s, e, k, c, p, pc in session.execute(q):
        books.setdefault(rule, {})[(s, _day(e), float(k), c)] = Pos(float(p), float(pc))
    return books


def write_day(session: Session, d: date, rule: str, book: dict[Key, Pos], tape: dict[Key, float],
              rows: dict[Key, DayRow], hl: dict, agree: dict) -> int:
    from trading_intel.memory.models_ledger_tape import PosTapeHealth, PosTapeLedger

    session.execute(delete(PosTapeLedger).where(PosTapeLedger.trade_date == d, PosTapeLedger.rule == rule))
    session.execute(delete(PosTapeHealth).where(PosTapeHealth.as_of_date == d, PosTapeHealth.rule == rule))
    now = eastern_now()
    recs = []
    for k, p in book.items():
        r = rows.get(k)
        recs.append({"trade_date": d, "rule": rule, "settle": k[0], "expiry": k[1], "strike": k[2], "cp": k[3],
                     "dte": r.dte if r else (k[1] - d).days, "net": tape.get(k, 0.0), "cvx_net": r.net if r else None,
                     "oi_am": r.oi if r else None, "pos": p.pos, "pos_cap": p.pos_cap, "ingested_at": now})
    for i in range(0, len(recs), _BATCH):
        session.execute(insert(PosTapeLedger), recs[i: i + _BATCH])
    hrecs = []
    for (g, b), h in hl.items():
        hrecs.append({"as_of_date": d, "rule": rule, "grp": g, "book": b, **h,
                      "agree_cvx_pct": agree.get(g) if b == "pos" else None, "ingested_at": now})
    if not hl:  # first day: no book to score yet, keep the agreement
        for g, a in agree.items():
            hrecs.append({"as_of_date": d, "rule": rule, "grp": g, "book": "pos", "n": 0,
                          "agree_cvx_pct": a, "ingested_at": now})
    if hrecs:
        session.execute(insert(PosTapeHealth), hrecs)
    return len(recs)


def run(session: Session, rebuild_from: date | None = None) -> list[dict]:
    from trading_intel.memory.models_ledger_tape import PosTapeHealth, PosTapeLedger

    if rebuild_from is not None:
        session.execute(delete(PosTapeLedger).where(PosTapeLedger.trade_date >= rebuild_from))
        session.execute(delete(PosTapeHealth).where(PosTapeHealth.as_of_date >= rebuild_from))
        session.commit()
    done = last_done(session)
    books = load_books(session, done)
    out, written = [], 0
    for d in full.chain_days(session):
        if done is not None and d <= done:
            continue
        rows = full.load_rows(session, d)
        if not full.complete(rows):
            log.warning("pos_ledger_tape.partial_chain", day=str(d), rows=len(rows))
            break
        prints = load_tape(session, d)
        if not prints:
            log.warning("pos_ledger_tape.no_tape", day=str(d))
            break
        s = {"day": str(d), "prints": len(prints)}
        for rule in RULES:
            tape = tape_sign.nets(prints, rule)
            day_rows = {k: DayRow(oi=r.oi, net=tape.get(k, 0.0), dte=r.dte) for k, r in rows.items()}
            for k, n in tape.items():   # traded on the tape but missing from the chain pull: no OI known
                if k not in day_rows:
                    day_rows[k] = DayRow(oi=None, net=n, dte=(k[1] - d).days)
            hl = morning_health(books[rule], day_rows) if done is not None else {}
            agree = agreement(tape, rows)
            books[rule] = roll(books[rule], day_rows, d)
            written += write_day(session, d, rule, books[rule], tape, rows, hl, agree)
            s[f"{rule}_contracts"] = len(tape)
            s[f"{rule}_agree_all"] = agree.get("all")
            h = hl.get(("all", "pos"))
            if h:
                s[f"{rule}_impossible_pct"] = h["impossible_size_pct"]
        session.commit()
        log.info("pos_ledger_tape.day", **s)
        out.append(s)
        done = d
    try:
        from trading_intel.scheduler import track

        track.report(rows_attempted=written, rows_written=written)
    except Exception:  # noqa: S110 - bookkeeping only
        pass
    log.info("pos_ledger_tape.done", days=len(out), rows=written, last=str(done) if done else None)
    return out


def show(session: Session) -> list[str]:
    from trading_intel.memory.models_ledger_tape import PosTapeHealth

    q = select(PosTapeHealth.grp, PosTapeHealth.rule, func.count(), func.avg(PosTapeHealth.impossible_size_pct),
               func.avg(PosTapeHealth.agree_cvx_pct)).where(PosTapeHealth.book == "pos").group_by(
        PosTapeHealth.grp, PosTapeHealth.rule)
    got = {(g, r): (n, imp, agr) for g, r, n, imp, agr in session.execute(q)}
    if not got:
        return ["no tape health rows yet"]
    f = lambda v: "  -  " if v is None else f"{float(v):5.1f}"  # noqa: E731
    lines = ["all mornings so far: group | above-OI % of size  leg / pkg | sign agrees with Convex %  leg / pkg"]
    for g in GROUPS:
        a, b = got.get((g, "leg")), got.get((g, "pkg"))
        if a or b:
            a, b = a or (0, None, None), b or (0, None, None)
            lines.append(f"  {g:9s} {f(a[1])} / {f(b[1])} | {f(a[2])} / {f(b[2])}   (mornings {a[0]})")
    return lines


def main(argv: list[str] | None = None) -> int:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="pos_ledger_tape")
    ap.add_argument("--rebuild-from", type=date.fromisoformat, default=None)
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        if not a.show:
            for r in run(s, a.rebuild_from):
                print(r)
        for line in show(s):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
