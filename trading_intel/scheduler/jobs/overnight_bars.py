"""Scheduled job: SPY / QQQ / IWM extended-hours 1-minute bars -> ``bars_1m`` (2026-11-22, monday1 #9).

CVForge /mas (rule 1: via ``CVForgeClient.aggs``) serves 04:00-20:00 minute bars. We keep only the minutes
between the prior session's close and the 09:30 open (``market/overnight.window``), source ``cvforge_mas``,
upsert on symbol+ts+source (rule 5). Read by ``market/overnight.summary`` for the 0DTE card's overnight line.
Load: 3 calls a day (one per symbol); back-fill = one call per symbol per 4 calendar days.

DSM: chained in front of "TI 0DTE card live" (09:45) - no new task. Manual / back-fill:
    python -m trading_intel.scheduler.jobs.overnight_bars [--day 2026-11-20] [--backfill 260]
Descriptive only (rule 4).
"""
from __future__ import annotations

import argparse
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.flow.bank import save_bars_1m
from trading_intel.market import overnight as ov
from trading_intel.timeutils import eastern_today, is_trading_session

log = structlog.get_logger(__name__)
ET = ZoneInfo("America/New_York")
CHUNK_DAYS = 4          # ~950 ext+RTH minutes per day -> 4 days stay under the 5,000-row limit


def to_rows(sym: str, results: list[dict], days: set[date]) -> list[dict]:
    """Vendor bars (t = UTC epoch ms) -> bars_1m rows (naive Eastern) inside the overnight window of ``days``."""
    out = []
    for x in results:
        try:
            ts = datetime.fromtimestamp(int(x["t"]) / 1000, tz=timezone.utc).astimezone(ET).replace(tzinfo=None)
        except (KeyError, TypeError, ValueError):
            continue
        hit = next((k for k in days if ov.in_window(ts, k)), None)
        if hit is not None:
            out.append({"symbol": sym, "ts": ts, "source": ov.SOURCE, "open": x.get("o"), "high": x.get("h"),
                        "low": x.get("l"), "close": x.get("c"), "volume": x.get("v")})
    return out


def sessions(today: date, n: int) -> list[date]:
    out, d = [], today
    while len(out) < n:
        if is_trading_session(d):
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def run(session: Session, settings: Settings | None = None, *, day: date | None = None, backfill: int = 0,
        client=None) -> dict:
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="overnight_bars")
    today = day or eastern_today()
    if not backfill and not is_trading_session(today):
        return {"status": "skipped", "reason": "not a trading session"}
    want = sessions(today, max(1, backfill))
    if client is None:
        from trading_intel.clients.cvforge import CVForgeClient
        client = CVForgeClient(settings or get_settings())
    stored, failed = 0, []
    for i in range(0, len(want), CHUNK_DAYS):
        chunk = want[i:i + CHUNK_DAYS]
        frm, to = ov.prev_session(chunk[0]), chunk[-1]
        for sym in ov.SYMBOLS:
            try:
                df = client.aggs(sym, frm=frm.isoformat(), to=to.isoformat(), multiplier=1, timespan="minute",
                                 limit=5000)
                res = df.to_dict("records") if hasattr(df, "to_dict") else list(df)
            except Exception as exc:  # noqa: BLE001 - one bad chunk must not stop the rest
                failed.append(f"{sym}:{frm}")
                bound.warning("overnight_bars.fetch_failed", symbol=sym, frm=str(frm), error=str(exc)[:120])
                continue
            rows = to_rows(sym, res, set(chunk))
            if rows:
                stored += save_bars_1m(session, rows)
        session.commit()
    out = {"status": "done", "sessions": len(want), "first": want[0].isoformat(), "last": want[-1].isoformat(),
           "rows": stored, "failed": failed}
    bound.info("overnight_bars.done", **out)
    return out


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--day", default=None)
    ap.add_argument("--backfill", type=int, default=0, help="sessions of history (one-off), e.g. 260")
    a = ap.parse_args()
    settings = get_settings()
    with make_session_factory(settings)() as session:
        print(run(session, settings, day=date.fromisoformat(a.day) if a.day else None, backfill=a.backfill))


if __name__ == "__main__":
    main()
