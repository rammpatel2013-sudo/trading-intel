"""futures_bars - created 2026-12-05. Bank 15-minute bars (24 hours) for the auction read -> bars_15m.

ES and NQ futures (FMP ESUSD / NQUSD = front month, continuous) and the cash indexes SPX / NDX (FMP ^GSPC / ^NDX,
for the futures-to-index basis). FMP serves futures only at 15 minutes and up (1 / 5 min come back empty, checked
2026-12-05), history back to at least 2026-10-01. Upsert on symbol + ts + source, so any re-run is safe (rule 5).

auction_read calls ``bank()`` itself on every run (last 5 days), so no DSM task of its own; this module's main is for
the one-time back-fill and checks:

    python -m trading_intel.scheduler.jobs.futures_bars              # last 5 calendar days
    python -m trading_intel.scheduler.jobs.futures_bars --days 70    # back-fill
Descriptor data only (rule 4); no AI (rule 7).
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy.orm import Session

from trading_intel.errors import DataSourceError
from trading_intel.timeutils import eastern_now, eastern_today

log = structlog.get_logger(__name__)

# our symbol -> FMP symbol
SYMBOLS: dict[str, str] = {"ES": "ESUSD", "NQ": "NQUSD", "SPX": "^GSPC", "NDX": "^NDX"}
SOURCE = "fmp"
CHUNK_DAYS = 7  # FMP caps one historical-chart answer; a week of 15-min bars is ~460 rows


def _num(v: Any) -> float | None:  # noqa: ANN401
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def parse(symbol: str, rows: object, stamp: datetime) -> list[dict]:
    """FMP historical-chart rows (``date`` = Eastern wall clock, bar start) -> bars_15m rows."""
    out: list[dict] = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, Mapping):
            continue
        try:
            ts = datetime.strptime(str(r.get("date"))[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        hi, lo = _num(r.get("high")), _num(r.get("low"))
        if hi is None or lo is None:
            continue
        out.append({"symbol": symbol, "ts": ts, "source": SOURCE, "open": _num(r.get("open")), "high": hi,
                    "low": lo, "close": _num(r.get("close")), "volume": _num(r.get("volume")) or 0.0,
                    "ingested_at": stamp})
    # FMP sometimes repeats a bar across chunk edges -> one row per key
    return list({(x["symbol"], x["ts"]): x for x in out}.values())


def fetch(cv: Any, symbol: str, start: date, end: date, stamp: datetime) -> list[dict]:  # noqa: ANN401
    """All 15-min bars for one symbol between two days (inclusive), week by week, two tries per chunk."""
    rows: list[dict] = []
    d = start
    while d <= end:
        e = min(end, d + timedelta(days=CHUNK_DAYS - 1))
        raw = None
        for attempt in range(2):
            try:
                raw = cv.fmp("historical-chart/15min", {"symbol": SYMBOLS[symbol], "from": d.isoformat(),
                                                        "to": e.isoformat()})
                break
            except DataSourceError as exc:
                log.warning("futures_bars.fetch_failed", symbol=symbol, start=str(d), error=str(exc)[:120])
                if attempt == 0:
                    time.sleep(2)
        rows += parse(symbol, raw, stamp)
        d = e + timedelta(days=1)
    return rows


def bank(session: Session, cv: Any, days: int = 5, symbols: tuple[str, ...] = tuple(SYMBOLS)) -> dict[str, int]:  # noqa: ANN401
    """Pull the last ``days`` calendar days for each symbol and upsert them. Returns rows written per symbol."""
    from trading_intel.equity.store import upsert
    from trading_intel.memory.models_flow import Bars15m

    end = eastern_today()
    start = end - timedelta(days=max(1, days))
    stamp = eastern_now()
    out: dict[str, int] = {}
    for sym in symbols:
        rows = fetch(cv, sym, start, end, stamp)
        out[sym] = upsert(session, Bars15m, rows, ["symbol", "ts", "source"], chunk=2000) if rows else 0
    session.commit()
    log.info("futures_bars.banked", **out)
    return out


def main(argv: list[str] | None = None) -> int:
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="futures_bars")
    ap.add_argument("--days", type=int, default=5)
    a = ap.parse_args(argv)
    st = get_settings()
    cv = CVForgeClient(st, timeout=60.0)
    with make_session_factory(st)() as s:
        got = bank(s, cv, days=a.days)
    for k, v in got.items():
        print(f"{k}: {v} bars")
    from trading_intel.scheduler.track import report

    report(rows_written=sum(got.values()))
    return 0 if any(got.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
