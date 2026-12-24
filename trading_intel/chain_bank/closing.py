"""THE reader of a finished day's stored option chain (2026-12-23). One home per chain, no second copy.

Mithil 12/23 "make sure we are not story option chain data at multiple places", 03:47 "convex fine as long as optionsdata is
backup", 04:15 "closing pull only ... along with one home per chain". The list of homes: memory/chain_homes.py.

    SPX / SPY / QQQ   oi_chain_eod cvx_full + cvx_full_set    backup od_full:* (no contracts that expired that day)
    every other name  greeks_chain cvforge_bank, 16:05 run    backup od_full:<root> (the big seven only)
Days before the homes existed (11/20) come from the retired evening copy (greeks_chain source convex).
Rows are ORM rows (expiry, strike, cp, oi, volume, delta, iv, gxoi, dxoi, vxoi), plain contracts only, strikes within 30% of
the price, nothing that expired that day. IV work with our own IV reads vol/house_chain.py instead."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from statistics import median
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from trading_intel.chain_bank import BANK_SOURCE
from trading_intel.greeks.roots import base_root
from trading_intel.memory.models import GreeksChain, GreeksSnapshot, OiChainEod
from trading_intel.timeutils import eastern_today, is_trading_session, session_close

INDEX3 = ("SPX", "SPY", "QQQ")
FULL = ("cvx_full", "cvx_full_set")
HOMES_FROM = date(2026, 11, 20)
STRIKES = 0.30


@dataclass(frozen=True)
class Run:
    day: date
    ts: datetime
    place: str          # full / bank = the home; od = the backup; old = before the homes existed


def is_close(ts: datetime) -> bool:
    """The bank's closing pull: within the hour after the bell (13:05 on a half day)."""
    t = ts.replace(tzinfo=None)
    bell = datetime.combine(t.date(), session_close(t.date()))
    return bell <= t < bell + timedelta(hours=1)


def _bank(session: Session, sym: str, back: int) -> dict[date, datetime]:
    q = select(GreeksSnapshot.ts).where(GreeksSnapshot.symbol == sym, GreeksSnapshot.source == BANK_SOURCE)
    out: dict[date, datetime] = {}
    for ts in session.execute(q.order_by(GreeksSnapshot.ts.desc()).limit(back * 8)).scalars():
        if is_close(ts):
            out.setdefault(ts.date(), ts)
    return out


def _stored(session: Session, sym: str, day: date, *where: Any) -> datetime | None:  # noqa: ANN401
    """One quick look per day: a distinct over months of chains takes minutes."""
    return session.execute(select(OiChainEod.ts).where(
        OiChainEod.symbol == sym, OiChainEod.ts >= datetime.combine(day, time.min),
        OiChainEod.ts < datetime.combine(day + timedelta(days=1), time.min), *where).limit(1)).scalar()


def _runs(session: Session, sym: str, n: int, today: date) -> Iterator[Run]:
    bank = {} if sym in INDEX3 else _bank(session, sym, n + 5)
    day, stop = today, max(HOMES_FROM, today - timedelta(days=int(n * 1.6) + 15))
    while day >= stop:
        if is_trading_session(day):
            if sym in INDEX3 and (ts := _stored(session, sym, day, OiChainEod.source == FULL[0])):
                yield Run(day, ts, "full")
            elif day in bank:
                yield Run(day, bank[day], "bank")
            elif bank or sym in INDEX3:
                if ts := _stored(session, sym, day, OiChainEod.source.in_([f"od_full:{r}" for r in _od_roots(sym)])):
                    yield Run(day, ts, "od")
        day -= timedelta(days=1)
    seen: set[date] = set()
    old = select(GreeksChain.ts).where(GreeksChain.symbol == sym, GreeksChain.source == "convex",
                                       GreeksChain.ts < datetime.combine(HOMES_FROM, time.min))
    for ts in session.execute(old.distinct().order_by(GreeksChain.ts.desc())).scalars():
        if ts.date() not in seen:
            seen.add(ts.date())
            yield Run(ts.date(), ts, "old")


def _od_roots(sym: str) -> tuple[str, ...]:
    return (sym, sym + "W", sym + "O") if sym == "SPX" else (base_root(sym),)


def runs(session: Session, symbol: str, n: int = 60, *, today: date | None = None) -> list[Run]:
    """The last ``n`` days with a stored chain, newest first, one per day, each from its home."""
    out = []
    for r in _runs(session, symbol.upper(), n, today or eastern_today()):
        out.append(r)
        if len(out) == n:
            break
    return out


def rows(session: Session, symbol: str, run: Run, *, strikes: float | None = STRIKES) -> list[Any]:
    """The contracts of one run."""
    sym = symbol.upper()
    if run.place in ("bank", "old"):
        g = GreeksChain
        q = select(g).where(g.symbol == sym, g.ts == run.ts, g.source == (BANK_SOURCE if run.place == "bank" else "convex"))
        got = list(session.execute(q if run.place == "old" else q.where(g.expiry > run.day)).scalars())
        if run.place == "old":
            return got                                  # stored within 30% already
        plain = [r for r in got if (r.root or "").upper() in ("", base_root(sym))]
        got = plain or got
        px = [float(r.spot) for r in got if r.spot]
        spot = median(px) if px else None
    else:
        e = OiChainEod
        src = FULL if run.place == "full" else [f"od_full:{r}" for r in _od_roots(sym)]
        got = list(session.execute(select(e).where(e.symbol == sym, e.ts == run.ts, e.source.in_(src),
                                                   e.expiry > run.day)).scalars())
        got.sort(key=lambda r: r.source in ("cvx_full_set", "od_full:SPX"))        # PM contracts first
        from trading_intel.market.prices import close_of

        spot = close_of(session, sym, run.day)["value"] if strikes else None
    if spot and strikes:
        got = [r for r in got if abs(r.strike / spot - 1) <= strikes]
    return got


# ── the full closing chain of a stock (2026-12-23) ─────────────────────
# Mithil 12/23 16:11 "same rule as index", 16:12 "also DTE selection affects": a stock's walls, open interest and volume come
# from its full closing chain, for whichever days-to-expiry window is chosen. The evening Convex pull (oi_chain_eod
# convex_eod) holds only strikes near the price: a median 42% of a stock's open interest. SPX / SPY / QQQ keep their own book.
def full_stamps(session: Session, symbol: str, n: int = 1) -> list[datetime]:
    """The last ``n`` closing pulls of the full chain, newest first; empty for SPX / SPY / QQQ and names not in the bank."""
    sym = symbol.strip().upper()
    if sym in INDEX3:
        return []
    got = _bank(session, sym, n + 5)
    return [got[d] for d in sorted(got, reverse=True)[:n]]


def full_where(symbol: str) -> list[Any]:
    """SQL conditions: this stock's plain contracts in the full chain (MOD1 next to MOD is another deliverable)."""
    g, sym = GreeksChain, symbol.strip().upper()
    return [g.symbol == sym, g.source == BANK_SOURCE, or_(g.root.is_(None), g.root == "", g.root == base_root(sym))]


def full_rows(session: Session, symbol: str, ts: datetime, dte_max: int | None = None) -> list[Any]:
    """(expiry, strike, cp, gxoi, oi, volume, gamma, iv, dxoi) of one pull, contracts that expired that day left out."""
    g, day = GreeksChain, ts.date()
    q = select(g.expiry, g.strike, g.cp, g.gxoi, g.oi, g.volume, g.gamma, g.iv, g.dxoi).where(
        *full_where(symbol), g.ts == ts, g.expiry > day)
    if dte_max is not None:
        q = q.where(g.expiry <= day + timedelta(days=dte_max))
    return list(session.execute(q).all())


def full_beats(session: Session, symbol: str, other: datetime | None) -> datetime | None:
    """The newest full-chain pull unless ``other`` (the evening pull) is from a later day: then the bank missed a day."""
    got = full_stamps(session, symbol, 1)
    return got[0] if got and (other is None or got[0].date() >= other.date()) else None


FULL_SQL = ("greeks_chain c WHERE c.symbol = ANY(:syms) AND c.ts = :full AND c.source = 'cvforge_bank' AND c.oi > 0 "
            "AND c.expiry > :day AND (c.root IS NULL OR c.root = regexp_replace(upper(c.symbol), '[^A-Z0-9]', '', 'g'))")


def full_days(session: Session, day: date, back: int = 0) -> list[datetime]:
    """The full chain's closing pull of ``day`` and up to ``back`` sessions before it, newest first (for set-based SQL)."""
    s, lo = GreeksSnapshot, datetime.combine(day - timedelta(days=back * 2 + 5 if back else 0), time.min)
    got = session.execute(select(s.ts).where(s.source == BANK_SOURCE, s.ts >= lo, s.ts < datetime.combine(
        day + timedelta(days=1), time.min)).distinct()).scalars()
    by = {x.date(): x for x in sorted(got) if is_close(x)}
    return [by[d] for d in sorted(by, reverse=True)[:back + 1]]
