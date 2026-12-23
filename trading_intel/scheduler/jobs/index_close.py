"""index_close - created 2026-12-22. Today's index closes in equity_bars minutes after the bell, not hours or days later.

Why (Mithil 12/22 20:31 "one source of trust. One close, one live"): the 16:45 price task crashed on 12/21 and 12/22, so
NDX, IXIC, NYA, VIX and TSX had no bar for two sessions and SPX none for 12/22; Safety, one-read and bottom watch then
showed Monday's 7,349 as today's price. The official bar (FMP daily history, job quotes_daily) still wins: a row written
here carries ``close_src`` and is replaced when the official bar lands. An official row is never touched.

Source order: Schwab index quote (own trade time on or after the bell), then the FMP index quote through CVForge.
Called by the price owner (scripts/cvxmap/price_feed.py) from 5 minutes after the close until every index is in; no DSM
task. By hand:
    python -m trading_intel.scheduler.jobs.index_close            # today, after the close
    python -m trading_intel.scheduler.jobs.index_close --heal 10  # official FMP bars for the last 10 days' gaps
No signal; closes only."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.memory.models_equity import EquityBar
from trading_intel.timeutils import eastern_now, is_trading_session, session_close

log = structlog.get_logger(__name__)
ET = ZoneInfo("America/New_York")
# our name -> (Schwab key, minutes after the cash close its last print is final). VIX prints until 16:15.
INDEXES: dict[str, tuple[str, int]] = {
    "SPX": ("$SPX", 5), "NDX": ("$NDX", 5), "IXIC": ("$COMPX", 5), "NYA": ("$NYA", 5),
    "VIX": ("$VIX", 20),
}
MAX_MOVE = 0.20          # a print this far from yesterday's close is a bad quote (VIX exempt)


def due(day: date, now: datetime) -> list[str]:
    """Indexes whose close is final at ``now`` (naive Eastern)."""
    if not is_trading_session(day) or now.date() != day:
        return []
    bell = datetime.combine(day, session_close(day))
    return [s for s, (_, wait) in INDEXES.items() if now >= bell + timedelta(minutes=wait)]


def stored(session: Session, day: date) -> set[str]:
    return set(session.execute(select(EquityBar.symbol).where(
        EquityBar.date == day, EquityBar.symbol.in_(list(INDEXES)))).scalars())


def bar_from_quote(sym: str, q: Mapping[str, Any] | None, day: date) -> dict[str, Any] | None:
    """A Schwab ``parse_market`` row -> the daily bar, only when its last print is from ``day`` at or after the bell."""
    if not q or not q.get("last") or not q.get("t"):
        return None
    at = datetime.fromtimestamp(float(q["t"]) / 1000, ET).replace(tzinfo=None)
    bell = datetime.combine(day, session_close(day))
    if at.date() != day or at < bell - timedelta(seconds=5):
        return None
    c, prev = float(q["last"]), q.get("close")
    if sym != "VIX" and prev and abs(c / float(prev) - 1) > MAX_MOVE:
        return None
    o, h, lo = (float(q[k]) if q.get(k) else None for k in ("open", "high", "low"))
    return {"symbol": sym, "date": day, "open": o, "high": max(h, c) if h else None, "low": min(lo, c) if lo else None,
            "close": c, "volume": None, "close_src": "schwab"}


def bar_from_fmp(sym: str, day: date, prices: Any) -> dict[str, Any] | None:  # noqa: ANN401
    """The FMP index quote (clients/fmp_prices.quote_bar: only when the quote's own time is ``day``)."""
    b = prices.today_bar(sym, day)
    if b is None:
        return None
    return {"symbol": sym, "date": day, **{k: b[k] for k in ("open", "high", "low", "close")}, "volume": None,
            "close_src": "fmp_quote"}


def save(session: Session, rows: list[dict[str, Any]]) -> int:
    """New rows in; a provisional row is refreshed; an official one (close_src NULL) is left alone."""
    if not rows:
        return 0
    if session.get_bind().dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    st = insert(EquityBar).values(rows)
    st = st.on_conflict_do_update(
        index_elements=["symbol", "date"], where=EquityBar.close_src.is_not(None),
        set_={c: st.excluded[c] for c in ("open", "high", "low", "close", "close_src")})
    session.execute(st)
    session.commit()
    return len(rows)


def run(session: Session, *, now: datetime | None = None, market: Any = None, prices: Any = None) -> dict[str, Any]:  # noqa: ANN401
    """``market(keys) -> {key: parse_market row}``; ``prices`` = FmpPriceSource. Either may be missing or fail."""
    now = now or eastern_now().replace(tzinfo=None)
    day = now.date()
    want = [s for s in due(day, now) if s not in stored(session, day)]
    if not want:
        return {"day": day.isoformat(), "wanted": [], "saved": {}, "missing": []}
    quotes: dict[str, Any] = {}
    if market is not None:
        try:
            quotes = market([INDEXES[s][0] for s in want]) or {}
        except Exception as exc:  # noqa: BLE001 - the backup still runs
            log.warning("index_close.schwab_failed", error=type(exc).__name__)
    rows = []
    for s in want:
        row = bar_from_quote(s, quotes.get(INDEXES[s][0]), day)
        if row is None and prices is not None:
            try:
                row = bar_from_fmp(s, day, prices)
            except Exception as exc:  # noqa: BLE001
                log.warning("index_close.fmp_failed", symbol=s, error=type(exc).__name__)
        if row:
            rows.append(row)
    save(session, rows)
    got = {r["symbol"]: [r["close"], r["close_src"]] for r in rows}
    out = {"day": day.isoformat(), "wanted": want, "saved": got, "missing": [s for s in want if s not in got]}
    log.info("index_close.done", **out)
    return out


def gaps(session: Session, days: int, today: date) -> dict[str, list[date]]:
    """Sessions of the last ``days`` calendar days without a bar, or with only a provisional one, per index we keep."""
    since = today - timedelta(days=days)
    sess = [since + timedelta(days=i) for i in range(days) if is_trading_session(since + timedelta(days=i))]
    official: dict[str, set[date]] = {}
    for s, d, src in session.execute(select(EquityBar.symbol, EquityBar.date, EquityBar.close_src).where(
            EquityBar.symbol.in_(list(INDEXES)), EquityBar.date >= since)).all():
        official.setdefault(s, set())
        if src is None:
            official[s].add(d)
    return {s: miss for s, have in official.items() if (miss := [d for d in sess if d not in have])}


def schwab_market(settings: Any, http: Any, auth: Any = None) -> Any:  # noqa: ANN401
    from trading_intel.clients.schwab_auth import SchwabAuth
    from trading_intel.clients.schwab_quotes import get_market

    auth = auth or SchwabAuth(settings.SCHWAB_APP_KEY, settings.SCHWAB_APP_SECRET.get_secret_value(),
                              settings.SCHWAB_CALLBACK_URL, settings.SCHWAB_TOKEN_PATH, http=http)
    return lambda keys: get_market(keys, auth=auth, http=http)[0]


def main(argv: list[str] | None = None) -> int:
    import httpx

    from trading_intel.clients.fmp_prices import fmp_price_source
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="index_close")
    ap.add_argument("--heal", type=int, metavar="DAYS", help="official FMP bars for gaps in the last DAYS days")
    a = ap.parse_args(argv)
    st = get_settings()
    prices = fmp_price_source(st)
    with make_session_factory(st)() as s:
        if a.heal:
            from trading_intel.scheduler.jobs import quotes_daily

            today = eastern_now().date() + timedelta(days=1 if eastern_now().time() >= time(16, 20) else 0)
            miss = gaps(s, a.heal, today)
            if miss:
                quotes_daily.run(s, prices, settings=st, symbols=list(miss), period="1mo")
            left = gaps(s, a.heal, today)
            for sym in miss:
                print(sym, "filled" if sym not in left else "STILL MISSING " + ", ".join(map(str, left[sym])))
            print("index_close: no gaps" if not miss else f"index_close: {len(miss) - len(left)} of {len(miss)} filled")
            return 1 if left else 0
        with httpx.Client(timeout=15.0) as http:
            out = run(s, market=schwab_market(st, http), prices=prices)
    print(out)
    return 1 if out["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
