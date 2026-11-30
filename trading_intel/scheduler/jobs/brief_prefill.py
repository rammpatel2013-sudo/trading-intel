"""Pre-brief refill (2026-11-24): make sure the LAST session's SPX bar and VIX row are banked before the
09:00 daily brief reads them.

Why: on 11/24 the brief read SPX bars and VIX that stopped at 11/20 - the 16:xx collectors had filed no
11/23 SPX bar (FMP's index history lagged the close) and an 11/23 VIX row with only MOVE (Cboe live quotes
refused from the NAS). Nothing re-tried until the next evening, so the tape pillar, price board, vol state
and the map grade all read Friday. This job runs at the start of ``letters_digest`` (no new DSM task):

* SPX bar missing for the last session -> re-pull SPX (5 days) through the normal ``quotes_daily`` path;
  by the next morning FMP's history has the official row.
* VIX row missing or VIX empty -> re-file that session with ``vix_snapshot --as-of`` (history files + FMP).

At most a few CVForge calls; a no-op when both rows are there. Best-effort: the brief still renders, and the
freshness gate in ``daily_brief`` says what is still missing.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.memory.models import QuoteDaily, VixData
from trading_intel.timeutils import eastern_today, is_trading_session

log = structlog.get_logger(__name__)
SPX = "SPX"


def last_session(today: date) -> date:
    """The trading session before ``today``."""
    d = today - timedelta(days=1)
    while not is_trading_session(d):
        d -= timedelta(days=1)
    return d


def spx_bar_date(session: Session) -> date | None:
    return session.execute(select(func.max(QuoteDaily.date)).where(QuoteDaily.symbol == SPX)).scalar()


def vix_date(session: Session) -> date | None:
    """Newest session with a real VIX close (a row holding only MOVE does not count)."""
    return session.execute(select(func.max(VixData.date)).where(VixData.vix.isnot(None))).scalar()


def run(session: Session, settings: Any = None, *, today: date | None = None,
        prices: Any = None, feeds: Any = None) -> dict[str, Any]:
    """Refill the last session's SPX bar / VIX row when missing. ``prices`` / ``feeds`` = test seams."""
    today = today or eastern_today()
    want = last_session(today)
    out: dict[str, Any] = {"session": want.isoformat(), "spx_before": None, "vix_before": None}
    spx = spx_bar_date(session)
    out["spx_before"] = spx.isoformat() if spx else None
    if spx is None or spx < want:
        try:
            from trading_intel.scheduler.jobs import quotes_daily

            if prices is None:
                from trading_intel.clients.fmp_prices import fmp_price_source

                prices = fmp_price_source(settings)
            quotes_daily.run(session, prices, settings=settings, period="5d", symbols=[SPX])
        except Exception as exc:  # noqa: BLE001 - best-effort
            session.rollback()
            log.warning("brief_prefill.spx_failed", error=str(exc)[:160])
        spx = spx_bar_date(session)
    out["spx_after"] = spx.isoformat() if spx else None
    vx = vix_date(session)
    out["vix_before"] = vx.isoformat() if vx else None
    if vx is None or vx < want:
        try:
            from trading_intel.scheduler.jobs import vix_snapshot

            fred, cboe, move_close, index_close = feeds or vix_snapshot.build_feeds(settings)
            vix_snapshot.run(session, fred, cboe, as_of=want, move_close=move_close,
                             index_close=index_close, live=False)
        except Exception as exc:  # noqa: BLE001 - best-effort
            session.rollback()
            log.warning("brief_prefill.vix_failed", error=str(exc)[:160])
        vx = vix_date(session)
    out["vix_after"] = vx.isoformat() if vx else None
    out["complete"] = bool(spx and spx >= want and vx and vx >= want)
    log.info("brief_prefill.done", **out)
    return out
