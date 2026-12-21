"""week_calls - created 2026-12-20. Weekly + monthly SPX calls: score the old ones, lock the next ones, post the cards.

Mithil 12/20 22:22 "I want this to run from NAS and not from Claude", 22:24 "Let's do both as goal is to move to NAS at
the end": this job is the fixed-rule side (no AI, no laptop); a judgment view recorded with the MCP tool
``record_week_view`` is scored here on its own line. Maths: strategies/week_calls.py. Cards: report_pages/week_calls_card.py.

Runs at the end of sunday_edition (NAS, Sun 17:00), no new DSM task:
  1. every locked sheet whose window is over gets its result (WEEK_CALLS_MARK, once)
  2. the coming week is locked (WEEK_CALLS); on the last Sunday before a new month also the month. Never overwritten,
     never written after the window's first 09:30 open. First real sheet: Sunday 2027-01-03.
  3. the cards go to Discord (post ``week_calls``)
Reads the owners only: desk_bars (SPX), squeezemetrics_daily, oi_chain_eod SPX PM closing book (convex_eod, else
optionsdata SPXW). Writes only ``signals``. Missing data = no call, said plainly.

    python -m trading_intel.scheduler.jobs.week_calls [--date 2027-01-03] [--practice] [--no-discord] [--force]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog

from trading_intel.strategies import week_calls as wc
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "week_calls"
BOOKS = ("convex_eod", "od_full:SPXW")          # PM-settled closing books, first choice first
KINDS = ("week", "month")


# ---------------------------------------------------------------- reads
def daily(session: Any, upto: date, days: int = 420) -> list[dict[str, Any]]:  # noqa: ANN401
    """SPX daily rows + dealer gamma, oldest first."""
    from sqlalchemy import select

    from trading_intel.memory.models import SqueezeMetricsDaily as SQ
    from trading_intel.memory.models_desk import DeskBar as B

    frm = upto - timedelta(days=days)
    gex = dict(session.execute(select(SQ.date, SQ.gex).where(SQ.date >= frm, SQ.date <= upto)).all())
    rows = session.execute(select(B.date, B.high, B.low, B.close).where(B.symbol == "SPX", B.date >= frm, B.date <= upto)
                           .order_by(B.date)).all()
    return [{"date": d.isoformat(), "high": float(h), "low": float(lo), "close": float(c), "gex": gex.get(d)}
            for d, h, lo, c in rows if None not in (h, lo, c)]


def chain(session: Any, day: date, end: date) -> tuple[list[tuple], date | None]:  # noqa: ANN401
    """(strike, cp, bid, ask) of the closing book of ``day`` for the expiry on ``end`` (else up to 3 days nearer)."""
    from sqlalchemy import select

    from trading_intel.memory.models import OiChainEod as O

    for src in BOOKS:
        base = (O.symbol == "SPX", O.source == src, O.ts >= datetime.combine(day, time(12)),
                O.ts < datetime.combine(day + timedelta(days=1), time(0)), O.bid_price.isnot(None), O.ask_price.isnot(None))
        exps = sorted(session.execute(select(O.expiry).where(*base, O.expiry <= end, O.expiry >= end - timedelta(days=3),
                                                             O.expiry > day).distinct()).scalars())
        if exps:
            rows = session.execute(select(O.strike, O.cp, O.bid_price, O.ask_price).where(*base, O.expiry == exps[-1])).all()
            if len(rows) >= 40:
                return [tuple(r) for r in rows], exps[-1]
    return [], None


def rows_of(session: Any, kind: str) -> list[dict[str, Any]]:  # noqa: ANN401
    from trading_intel.scheduler.jobs.day_loop import rows_of as f

    return f(session, kind)


def store(session: Any, kind: str, ts: datetime, payload: dict[str, Any]) -> None:  # noqa: ANN401
    from trading_intel.scheduler.jobs.day_loop import store as f

    f(session, kind, ts, payload)


# ---------------------------------------------------------------- steps
def key(p: dict[str, Any]) -> tuple[str, str]:
    return p["kind"], p["first"]


def settle(session: Any, hist: list[dict[str, Any]], dry: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # noqa: ANN401
    """(finished results new tonight or still waiting on the target, every final mark row incl. outside views)."""
    plans, marks, views = (rows_of(session, k) for k in (wc.SIGNAL_CALLS, wc.SIGNAL_MARK, wc.SIGNAL_VIEW))
    done = {key(m) for m in marks}
    fresh = []
    for p in plans:
        if key(p) in done:
            continue
        res = wc.outcome(p, [b for b in hist if b["date"] > p["start"]])
        if res is None:
            continue
        sets = [{"who": "NAS", "rows": wc.score(p, res)}]
        sets += [{"who": v["who"], "rows": wc.score(p, res, v)} for v in views if key(v) == key(p)]
        m = {"kind": p["kind"], "first": p["first"], "start": p["start"], "result": res, "sets": sets}
        fresh.append({"plan": p, "mark": m})
        if res["break"] != "running":
            marks.append(m)
            if not dry:
                store(session, wc.SIGNAL_MARK, datetime.combine(date.fromisoformat(p["end"]), time(16)), m)
    flat = [{"who": s["who"], "kind": m["kind"], "start": m["start"], "rows": s["rows"]} for m in marks for s in m["sets"]]
    return fresh, flat


def lock(session: Any, sunday: date, now: datetime, hist: list[dict[str, Any]], practice: bool) -> tuple[list[dict], list[str]]:  # noqa: ANN401
    """The sheets for the windows that begin after ``sunday`` (stored once) and plain reasons for any that is missing."""
    have = {key(p): p for p in rows_of(session, wc.SIGNAL_CALLS)}
    sheets, why = [], []
    for kind in KINDS:
        win = wc.window(sunday, kind, is_trading_session)
        if win is None and practice and kind == "month":           # practice shows a month sheet on any Sunday
            win = _rest_of_month(sunday)
        if win is None:
            continue
        old = have.get((kind, win["days"][0].isoformat()))
        if old and not practice:
            sheets.append(old)
            continue
        if not practice and now >= datetime.combine(win["days"][0], time(9, 30)):
            why.append(f"{kind}: the market already opened, too late to lock")
            continue
        h = [b for b in hist if b["date"] <= win["start"].isoformat()]
        if not h or h[-1]["date"] != win["start"].isoformat() or len(h) < 200:
            why.append(f"{kind}: the SPX close of {win['start']} is missing")
            continue
        rows, exp = chain(session, win["start"], win["days"][-1])
        p = wc.make(kind, win, h, rows, exp) if exp else None
        if p is None:
            why.append(f"{kind}: no usable option prices from the close of {win['start']}")
            continue
        p["locked_at"] = now.isoformat(timespec="minutes")
        sheets.append(p)
        if not practice:
            store(session, wc.SIGNAL_CALLS, now, p)
    return sheets, why


def _rest_of_month(sunday: date) -> dict[str, Any] | None:
    w = wc.window(sunday, "week", is_trading_session)
    if w is None:
        return None
    end = (w["days"][0].replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return {"start": w["start"], "days": wc.sessions(w["days"][0], end, is_trading_session), "name": f"the rest of {end:%B}"}


def run(sunday: date | None = None, *, practice: bool = False, discord: bool = True, force: bool = False,
        now: datetime | None = None, out: Path | None = None, session_factory: Any = None) -> dict[str, Any] | None:  # noqa: ANN401
    now, out = (now or eastern_now()).replace(tzinfo=None), out or OUT
    sunday = sunday or now.date()
    if sunday.weekday() != 6 and not practice:
        print("week_calls: only on Sundays - nothing to do")
        return None
    if practice:
        sunday += timedelta(days=(6 - sunday.weekday()) % 7)
    elif sunday < wc.START:
        print(f"week_calls: starts on {wc.START} - nothing to do")
        return None
    from trading_intel.config import get_settings

    st = get_settings()
    if session_factory is None:
        from trading_intel.memory.db import make_session_factory

        session_factory = make_session_factory(st)
    with session_factory() as s:
        hist = daily(s, min(now.date(), sunday))
        fresh, flat = settle(s, hist, dry=practice)
        sheets, why = lock(s, sunday, now, hist, practice)
    res = {"sunday": sunday.isoformat(), "practice": practice, "sheets": sheets, "missing": why, "fresh": fresh,
           "board": wc.board(flat), "version": wc.VERSION}
    out.mkdir(parents=True, exist_ok=True)
    tag = f"{sunday}{'_practice' if practice else ''}"
    (out / f"week_calls_{tag}.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8", newline="\n")
    from trading_intel.report_pages import week_calls_card as card
    from trading_intel.report_pages.fear_kit import shoot

    pngs, notes = shoot(card.pages(res), out)
    for x in (*notes, *why):
        print("week_calls:", x)
    print(f"week_calls {tag}: {len(sheets)} sheets, {len(fresh)} results, {len(pngs)} cards")
    done = out / f"{tag}.posted"
    if discord and done.exists() and not force:
        print("week_calls: already posted (use --force)")
    elif discord:
        from trading_intel.posts.deliver import send

        ok = send("week_calls", card.text(res), pngs, settings=st)
        print(f"week_calls: Discord {'posted ' + str(len(pngs)) + ' cards' if ok else 'NOT posted'}")
        if ok:
            done.write_text(now.isoformat(timespec="minutes"), encoding="utf-8")
    return res


def hook() -> None:
    """Called at the end of sunday_edition. Never raises: the edition's own result must not change."""
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        log.warning("week_calls.failed", error=f"{type(exc).__name__}: {str(exc)[:160]}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="week_calls", description=__doc__.splitlines()[0])
    ap.add_argument("--date", help="the Sunday (default: today ET)")
    ap.add_argument("--practice", action="store_true", help="show the coming week on real data, store and count nothing")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--force", action="store_true", help="post again even if already posted")
    a = ap.parse_args(argv)
    r = run(date.fromisoformat(a.date) if a.date else None, practice=a.practice, discord=not a.no_discord, force=a.force)
    from trading_intel.scheduler import track

    n = len(r["sheets"]) if r else 0
    track.report(rows_attempted=n, rows_written=0 if a.practice else n)
    return 1 if r and not r["sheets"] else 0


if __name__ == "__main__":
    sys.exit(main())
