"""wall_strength - created 2026-12-22. Which of ten ETFs are getting stronger or weaker, from their option walls.

Reads the stored closing option chains (QQQ ``oi_chain_eod``, the others their full chain in ``greeks_chain``) through the house wall rule; no vendor call, no table of its own.
Runs at the end of the wall_levels job, so no NAS task. Posts "etf_strength" (post_routes, starts in the test channel)
only when a read has just become firm: two sessions the same, and different before. Every other night it only refreshes
the picture in reports/wall_strength/.

    python -m trading_intel.scheduler.jobs.wall_strength            # print + picture
    python -m trading_intel.scheduler.jobs.wall_strength --post     # send it now, news or not
    python -m trading_intel.scheduler.jobs.wall_strength --test     # did it say anything about the next 5 / 10 sessions?
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.greeks import wall_strength as w
from trading_intel.market.prices import closes
from trading_intel.memory.models import OiChainEod
from trading_intel.report_pages import fear_kit
from trading_intel.report_pages import wall_strength_card as card
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
OUT = Path("reports/wall_strength")
KEEP = w.BACK + 3         # sessions needed for tonight's read and the two before it
TEST_ETFS = ("QQQ", "DIA", "IWM", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH", "KRE",
             "XBI", "GDX", "ARKK", "IGV", "XRT", "XHB", "FXI", "EEM", "EFA", "EWZ")


def load(session: Session, sym: str, days: int = 30, keep: int | None = KEEP) -> dict[date, w.Book]:
    """The newest stored book of each session, with that day's own close."""
    from trading_intel.market.book_spot import latest_price
    from trading_intel.chain_bank.closing import full_stamps
    from trading_intel.mcp.extra_tools import book_rows, full_raw

    since = datetime.combine(eastern_now().date() - timedelta(days=days), datetime.min.time())
    full = {t.date(): t for t in full_stamps(session, sym, days) if t >= since}     # 2026-12-23: the full chain, one source only
    newest = full or {t.date(): t for t in sorted(session.execute(select(OiChainEod.ts).where(
        OiChainEod.symbol == sym, OiChainEod.source.like("convex%"), OiChainEod.ts >= since).distinct()).scalars())}
    out: dict[date, w.Book] = {}
    for d in sorted(newest)[-keep:] if keep else sorted(newest):
        px = latest_price(session, sym, as_of=d)
        if px and px[1].date() == d:                       # no price of that day = no side rule = no wall
            out[d] = w.Book(px[0], full_raw(session, sym, newest[d], 365) if full else book_rows(session, sym, newest[d])[0])
    return out


def build(session: Session) -> tuple[date, list[dict[str, Any]], dict[str, str], list[Path]] | None:
    books = {s: load(session, s) for s in w.ETFS}
    newest = max((d for v in books.values() for d in v), default=None)
    if newest is None:
        return None
    rows = [{"sym": s, **w.read(books[s], newest)} for s in w.ETFS]
    news = {s: f for s in w.ETFS if books[s] and max(books[s]) == newest and (f := w.fresh(books[s]))}
    pics, notes = fear_kit.shoot([(f"wall_strength_{newest}", card.page(rows, newest))], OUT)
    if notes:
        log.warning("wall_strength.card", notes=notes)
    return newest, rows, news, pics


def nightly(session: Session, *, force: bool = False) -> bool:
    """The end-of-wall_levels step. Never raises. True = something was sent."""
    from trading_intel.posts.deliver import send

    try:
        got = build(session)
        if not got:
            log.warning("wall_strength.no_walls")
            return False
        day, rows, news, pics = got
        log.info("wall_strength.done", day=str(day), news=news, scores={r["sym"]: r["score"] for r in rows})
        fresh_day = day == eastern_now().date()
        return send("etf_strength", card.text(rows, news), pics) if force or (news and fresh_day) else False
    except Exception as exc:  # noqa: BLE001 - the walls are stored; a card must not fail the job
        log.warning("wall_strength.failed", error=f"{type(exc).__name__}: {str(exc)[:200]}")
        return False


def test(session: Session, days: int = 200) -> dict[str, Any]:
    """Past books of the liquid ETFs through the same rule, stored nowhere; then what came next against SPY."""
    since = eastern_now().date() - timedelta(days=days)
    spy = {d: c for d, c in closes(session, "SPY", days)["rows"] if d >= since}      # the one price source (2026-12-23)
    hist = {}
    for s in TEST_ETFS:
        if reads := w.history(load(session, s, days, keep=None)):
            hist[s] = reads
    return w.score_history(hist, spy)


def main(argv: list[str]) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as s:
        if "--test" in argv:
            res = test(s)
            print(f"{res.pop('names')} ETFs, {res.pop('days')} days. Against SPY, next 5 and next 10 sessions:")
            for k, v in res.items():
                print(f"  {k:30s}" + "   ".join(f"{n}: n={x['n']:4d} avg {x['avg_pct']}% beat {x['beat_pct']}%" for n, x in v.items()))
            return 0
        if "--post" in argv:
            return 0 if nightly(s, force=True) else 1
        got = build(s)
        if not got:
            print("wall_strength: no walls stored for these ETFs")
            return 1
        day, rows, news, pics = got
        print(day, "news:", news or "none", "picture:", *pics)
        for r in card.order(rows):
            chg = "new" if r["chg"] is None else f"{r['chg'] * 100:+.1f}%"
            cells = "  ".join(f"{w.LABEL[k]}: {card.num(v['call'])}/{card.num(v['put'])}" for k, v in r["slices"].items())
            print(f"  {r['sym']:5s} {r['state']:16s} score {r['score']}  price {chg}  {cells}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
