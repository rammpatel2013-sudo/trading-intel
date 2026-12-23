"""wall_levels - call / put walls per name x DTE window, from THE one definition (2026-12-11 wall audit).

For each liquid name in the newest ``oi_chain_daily`` day, reads the name's newest ``convex%`` book through
``get_walls`` (greeks/wall_def.py: raw OI since 12/21, matched-OI view beside it, call wall at or above spot, put wall at or below it, own-IV fix on
the 08:35 book) for each window in ``WINDOWS`` and upserts one row per window into ``wall_levels``.

Run after ``oi_chain_daily`` (append to the same evening DSM step; no new task):
    python -m trading_intel.scheduler.jobs.wall_levels            # newest day
Descriptor only (rule 4).
"""

from __future__ import annotations

import sys
import uuid
from datetime import date

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.config import get_settings
from trading_intel.market.clean_iv import book_kind
from trading_intel.mcp.extra_tools import _latest_oi_ts, get_walls
from trading_intel.memory.db import make_session_factory
from trading_intel.memory.models import OiChainDaily, WallLevel
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

WINDOWS = (0, 7, 30, 60)   # DTE windows stored; the readers pick one
MIN_OI = 50_000            # liquid names only (calls + puts), same bar as the stock tab


def _book_kind(session: Session, sym: str, ts) -> str:
    return "am" if book_kind(session, sym, ts) == "am" else "eod"


def run(session: Session, *, day: date | None = None) -> int:
    """Walls for every liquid name on ``day`` (default: the newest oi_chain_daily day). Returns rows upserted."""
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="wall_levels")
    day = day or session.execute(select(func.max(OiChainDaily.ts))).scalar_one_or_none()
    if day is None:
        bound.info("wall_levels.no_days")
        return 0
    syms = session.execute(
        select(OiChainDaily.symbol).where(
            OiChainDaily.ts == day,
            (func.coalesce(OiChainDaily.call_oi, 0) + func.coalesce(OiChainDaily.put_oi, 0)) >= MIN_OI,
        )
    ).scalars().all()
    now = eastern_now().replace(tzinfo=None)
    n = 0
    for sym in syms:
        ts = _latest_oi_ts(session, sym)
        if ts is None or ts.date() != day:
            continue
        for w in WINDOWS:
            res = get_walls(session, sym, dte_max=w)
            if not res.get("found"):
                continue
            magnet = res.get("magnet") or {}
            mv = res.get("matched_view") or {}
            session.merge(WallLevel(
                symbol=sym, ts=day, book=_book_kind(session, sym, ts), dte_max=w,
                call_wall=res.get("call_wall"), call_wall_gxoi=res.get("call_wall_gxoi"),
                put_wall=res.get("put_wall"), put_wall_gxoi=res.get("put_wall_gxoi"),
                magnet=magnet.get("strike"), magnet_gxoi=magnet.get("gxoi"),
                spot=res.get("spot"), matched_oi_removed=mv.get("matched_oi_removed", res.get("matched_oi_removed")),
                basis=res.get("basis"), matched_call_wall=mv.get("call_wall"), matched_put_wall=mv.get("put_wall"),
                source="convex", ingested_at=now,
            ))
            n += 1
        if n % 400 == 0:
            session.commit()
    session.commit()
    bound.info("wall_levels.done", day=day.isoformat(), names=len(syms), rows=n)
    return n


def load_walls(session: Session, symbol: str, *, dte_max: int = 60, days: int = 10, book: str | None = None) -> list[dict]:
    """The ONE reader: newest-first walls for ``symbol`` at the chosen DTE window (0, 7, 30 or 60)."""
    q = select(WallLevel).where(WallLevel.symbol == symbol.strip().upper(), WallLevel.dte_max == int(dte_max))
    if book:
        q = q.where(WallLevel.book == book)
    rows = session.execute(q.order_by(WallLevel.ts.desc(), WallLevel.book).limit(days)).scalars().all()
    return [{"date": r.ts, "book": r.book, "dte_max": r.dte_max, "call_wall": r.call_wall, "put_wall": r.put_wall,
             "call_wall_gxoi": r.call_wall_gxoi, "put_wall_gxoi": r.put_wall_gxoi, "magnet": r.magnet,
             "spot": r.spot, "matched_oi_removed": r.matched_oi_removed, "basis": r.basis,
             "matched_call_wall": r.matched_call_wall, "matched_put_wall": r.matched_put_wall} for r in rows]


if __name__ == "__main__":  # pragma: no cover
    s = get_settings()
    with make_session_factory(s)() as sess:
        run(sess)
        from trading_intel.scheduler.jobs import wall_strength   # 2026-12-22: ETFs getting stronger / weaker

        wall_strength.nightly(sess)      # never raises
