"""Desk brief gamma from OUR closing chain (2026-12-21) - the one GEX definition, no second vendor pull.

Before: ``desk_gamma_daily`` came from its own CVForge call at 19:00 - after-hours price, same-day options already
gone - so SPY / SMH disagreed with the main table (greeks_snapshots -> compass_daily) in size and sometimes in sign.
Now both read the chain bank's closing pull (source ``cvforge_bank``), so for every name
    total_gex = greeks_snapshots.gex_total x S^2      ($ per 1% move: gamma x OI x 100 x S^2 x 0.01, calls +, puts -)
    st_gex    = the same sum over expiries up to ``st_days`` ahead (contracts that expired that day are out of both since
                2026-12-23)
A name without a closing row is left out (blank beats a number made another way). Descriptor only (rule 4).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from trading_intel.chain_bank import BANK_SOURCE
from trading_intel.greeks.roots import INDEX_SYMBOLS, base_root
from trading_intel.market.house_gamma import gex_usd
from trading_intel.memory.models import GreeksChain, GreeksSnapshot
from trading_intel.timeutils import session_close

CLOSING_CHAIN_FROM = date(2026, 11, 23)  # first session with a stored closing pull; older rows = the 19:00 method
CHUNK = 200


def closing_ts(session: Session, day: date) -> datetime | None:
    """The bank's last pull of ``day``, only if it was taken at or after that session's close."""
    g = GreeksSnapshot
    ts = session.execute(
        select(func.max(g.ts)).where(
            g.source == BANK_SOURCE,
            g.ts >= datetime.combine(day, time(0)),
            g.ts < datetime.combine(day + timedelta(days=1), time(0)),
        )
    ).scalar()
    ts = ts.replace(tzinfo=None) if ts else None
    return ts if ts and ts.time() >= session_close(day) else None


def _short_dated(session: Session, syms: list[str], ts: datetime, day: date, last: date) -> dict[str, float]:
    """Net gamma x OI up to ``last``, with the same rows as the total: 0 < IV < 5, plain option root only."""
    c = GreeksChain
    near = func.sum(case((c.expiry <= last, case((c.cp == "C", 1.0), else_=-1.0) * func.coalesce(c.gxoi, 0.0)), else_=0.0))
    by: dict[str, dict[str, float]] = defaultdict(dict)
    for i in range(0, len(syms), CHUNK):
        q = (
            select(c.symbol, c.root, near)
            .where(c.symbol.in_(syms[i : i + CHUNK]), c.ts == ts, c.source == BANK_SOURCE, c.iv > 0, c.iv < 5,
                   c.expiry > day)
            .group_by(c.symbol, c.root)
        )
        for s, root, v in session.execute(q).all():
            by[s][(root or "").upper()] = float(v or 0.0)
    out = {}
    for s, roots in by.items():
        base = base_root(s)
        if s.upper() not in INDEX_SYMBOLS and base in roots:  # same rule as roots.plain_only
            roots = {r: v for r, v in roots.items() if r in (base, "")}
        out[s] = sum(roots.values())
    return out


def closing_rows(session: Session, day: date, st_days: int) -> list[dict]:
    """One row per name for ``desk_gamma_daily``; [] when that day has no closing pull."""
    ts = closing_ts(session, day)
    if ts is None:
        return []
    g = GreeksSnapshot
    snap = {
        s: (float(sp), float(gx))
        for s, sp, gx in session.execute(
            select(g.symbol, g.spot, g.gex_total).where(
                g.source == BANK_SOURCE, g.ts == ts, g.spot > 0, g.gex_total.is_not(None)
            )
        ).all()
    }
    near = _short_dated(session, sorted(snap), ts, day, day + timedelta(days=st_days))
    return [
        {
            "symbol": s,
            "spot": sp,
            "st_gex": gex_usd(near[s], sp) if s in near else None,
            "total_gex": gex_usd(gx, sp),
        }
        for s, (sp, gx) in snap.items()
    ]
