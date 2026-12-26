"""Daily VIX / VVIX / term-structure / credit snapshot job -> ``vix_data``.

Pulls the SAME-DAY VIX close, VVIX and the index term structure (VIX9D/VIX3M/VIX6M)
from CBOE (VIX's trailing-20 stdev from the stored history), HY/IG credit OAS from
FRED filed under each observation's own date (FRED posts a day late), classifies the VIX regime
zone, and computes the variance risk premium (VRP = VIX - SPX 20-day realized
vol, in vol points) from the stored ``quotes_daily.rv20``. Upserts one row per
date. VVIX's 20-day stdev is computed from the stored history (CBOE only gives
the live level). Idempotent: re-running for the same date updates that row in
place (CLAUDE.md rule 5). Descriptive data only — no signals (rule 4).

Run manually (FRED key in .env; CBOE reached over HTTP):
    python -m trading_intel.scheduler.jobs.vix_snapshot
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import structlog
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from trading_intel.clients.cboe import CboeClient
from trading_intel.clients.fred import FredClient
from trading_intel.dashboard.vix_view import classify_zone
from trading_intel.memory.models import QuoteDaily, VixData
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)

#: Underlying whose realized vol anchors the variance risk premium (VRP = VIX - RV).
VRP_SYMBOL = "SPX"
_ET = ZoneInfo("America/New_York")


def _latest_realized_vol(session: Session, *, symbol: str = VRP_SYMBOL) -> float | None:
    """Most recent stored 20-day realized vol (decimal) for ``symbol``.

    Returns ``None`` when there is no row, no ``rv20``, or the table is absent
    (e.g. a unit-test session that only created ``vix_data``).
    """
    try:
        val = session.execute(
            select(QuoteDaily.rv20)
            .where(QuoteDaily.symbol == symbol, QuoteDaily.rv20.is_not(None))
            .order_by(QuoteDaily.date.desc())
            .limit(1)
        ).scalar_one_or_none()
    except SQLAlchemyError:
        # A failed read (e.g. missing table) leaves the transaction needing a
        # rollback before the snapshot write can proceed. VRP is best-effort.
        session.rollback()
        return None
    return float(val) if val is not None else None


def _term_structure(cboe: CboeClient) -> dict[str, float | None]:
    """CBOE index term structure, degrading to empty on any fetch/shape failure."""
    try:
        return cboe.term_structure() or {}
    except Exception as exc:  # a CBOE outage / shape change must not kill the snapshot
        log.warning("vix_snapshot.term_structure_failed", error=str(exc))
        return {}


#: FRED observations re-applied by date on every run (catches FRED's one-day lag).
_CREDIT_BACKFILL_OBS = 10


#: vix_data column -> Cboe history file name (``<name>_History.csv``).
_HISTORY_NAMES = {"VIX": "VIX", "VVIX": "VVIX", "VIX9D": "VIX9D", "VIX3M": "VIX3M", "VIX6M": "VIX6M"}


def _history_close(cboe: CboeClient, name: str, as_of: date) -> float | None:
    """Close for ``as_of`` from Cboe's daily history file; ``None`` when the file or the date is
    missing. 2026-11-21: on 11/20 the live quote feed returned nothing for all five (VIX 27 -> 40
    day filed empty) - the history file is the second source, and the only one for a past date."""
    getter = getattr(cboe, "index_history", None)
    if getter is None:
        return None
    try:
        for d, v in getter(name) or []:
            if d == as_of:
                return float(v)
    except Exception as exc:  # a broken history file must not kill the snapshot
        log.warning("vix_snapshot.history_failed", name=name, error=str(exc)[:120])
    return None


#: 2026-12-10 (alembic 0102): extra vol indexes filed beside the VIX term - vix_data column -> index name.
_EXTRA_INDEXES = {"vxn": "VXN", "rvx": "RVX"}
_EXTRA_REFILL_DAYS = 10


def _fill_extra_indexes(session: Session, cboe: CboeClient, as_of: date,
                        index_close: Callable[[str, date], float | None] | None) -> dict[str, float | None]:
    """VXN / RVX close for ``as_of`` (FMP first, then the Cboe history file) and a refill of the last
    ``_EXTRA_REFILL_DAYS`` stored rows still missing them from the Cboe history files (those get the day's
    row the next morning). Never raises - a missing index just stays empty."""
    out: dict[str, float | None] = {}
    hist: dict[str, dict[date, float]] = {}
    for col, name in _EXTRA_INDEXES.items():
        v = None
        if index_close is not None:
            try:
                v = index_close(name, as_of)
            except Exception as exc:  # noqa: BLE001 - one missing index never kills the snapshot
                log.warning("vix_snapshot.extra_fmp_failed", name=name, error=str(exc)[:120])
        try:
            hist[col] = {d: float(x) for d, x in (getattr(cboe, "index_history", lambda _n: [])(name) or [])}
        except Exception as exc:  # noqa: BLE001
            log.warning("vix_snapshot.extra_history_failed", name=name, error=str(exc)[:120])
            hist[col] = {}
        out[col] = float(v) if v is not None else hist[col].get(as_of)
    try:
        rows = session.execute(
            select(VixData).where(VixData.date < as_of).order_by(VixData.date.desc()).limit(_EXTRA_REFILL_DAYS)
        ).scalars().all()
        for r in rows:
            for col in _EXTRA_INDEXES:
                if getattr(r, col) is None and r.date in hist[col]:
                    setattr(r, col, hist[col][r.date])
    except Exception as exc:  # noqa: BLE001
        log.warning("vix_snapshot.extra_refill_failed", error=str(exc)[:120])
    return out


#: 2026-12-24: vix_data column -> Cboe history file, settled every run. Cboe's file is the official close but only gets
#: the day's row the next morning, so the evening run files FMP's quote and the next run corrects it.
_SETTLE = {"vix": "VIX", "vvix": "VVIX", "vix9d": "VIX9D", "vix3m": "VIX3M", "vix6m": "VIX6M"}
SETTLE_DAYS = 40


def settle_history(session: Session, cboe: CboeClient, as_of: date, days: int = SETTLE_DAYS) -> list[str]:
    """Fill empty VIX-family cells of the last ``days`` stored sessions, and replace a quote that differs from the
    official close. Returns "date column old -> new" per change. Never raises.

    Why: 11/23, 11/24, 11/25, 11/27 and 12/23 were empty and 11/30-12/02 held quotes up to 0.18 off."""
    done: list[str] = []
    try:
        hist = {}
        for col, name in _SETTLE.items():
            rows = getattr(cboe, "index_history", lambda _n: [])(name) or []
            hist[col] = {d: float(x) for d, x in rows if x and float(x) > 0}
        stored = session.execute(
            select(VixData).where(VixData.date < as_of).order_by(VixData.date.desc()).limit(days)
        ).scalars().all()
        for r in stored:
            for col, h in hist.items():
                new, old = h.get(r.date), getattr(r, col)
                if new is None or (old is not None and abs(float(old) - new) < 0.005):
                    continue
                setattr(r, col, new)
                done.append(f"{r.date} {col} {old} -> {new}")
                if col == "vix":
                    r.vega_zone = classify_zone(new)
                    rv = session.execute(select(QuoteDaily.rv20).where(
                        QuoteDaily.symbol == VRP_SYMBOL, QuoteDaily.date == r.date)).scalar_one_or_none()
                    r.vrp = new - float(rv) * 100.0 if rv is not None else r.vrp
        session.commit()
    except Exception as exc:  # noqa: BLE001 - a repair must never kill the snapshot
        session.rollback()
        log.warning("vix_snapshot.settle_failed", error=str(exc)[:160])
        return []
    if done:
        log.info("vix_snapshot.settled", n=len(done), changes=done[:60])
    return done


def ensure(session: Session, settings: object, day: date, feeds: tuple | None = None) -> bool:
    """True when ``day`` has VIX, VVIX, VIX9D and VIX3M in ``vix_data``; asks the sources once more when not.
    2026-12-24: the 16:45 run missed 12/23 and nothing asked again before the 19:00 readers."""
    def full() -> bool:
        r = session.get(VixData, day)
        return r is not None and None not in (r.vix, r.vvix, r.vix9d, r.vix3m)

    if full():
        return True
    try:
        fred, cboe, move_close, index_close = feeds or build_feeds(settings)
        run(session, fred, cboe, as_of=day, move_close=move_close, index_close=index_close, live=False)
    except Exception as exc:  # noqa: BLE001 - the caller says "no data" instead
        session.rollback()
        log.warning("vix_snapshot.ensure_failed", day=day.isoformat(), error=str(exc)[:160])
    return full()


def _dated(series: pd.Series | None) -> dict[date, float]:
    """``{observation date: value}`` for a FRED series; ``{}`` when it carries no dates.

    FRED posts each day's value the NEXT day, so a value can only be filed under the
    date it belongs to — never under the run date (the pre-2026-10-29 bug: every
    ``vix`` / ``hy_oas`` / ``ig_oas`` sat one session late).
    """
    if series is None or series.empty:
        return {}
    idx = series.index
    if not isinstance(idx, pd.DatetimeIndex):
        try:
            idx = pd.DatetimeIndex(idx)
        except (TypeError, ValueError):
            return {}
        if idx.year.min() < 1990:  # a RangeIndex coerced to epoch nanoseconds — not dates
            return {}
    return {ts.date(): float(v) for ts, v in zip(idx, series.to_numpy()) if v == v}


def _fred_same_day_vix(fred: FredClient, as_of: date) -> float | None:
    """FRED VIXCLS for ``as_of`` — only if FRED already has that date (it usually doesn't)."""
    try:
        from trading_intel.clients.fred import VIX_SERIES

        return _dated(fred.series(VIX_SERIES)).get(as_of)
    except Exception as exc:  # noqa: BLE001 — fallback only
        log.warning("vix_snapshot.fred_vix_failed", error=str(exc))
        return None


def _apply_credit(session: Session, fred: FredClient, as_of: date) -> tuple[float | None, float | None]:
    """File FRED HY/IG OAS under their own observation dates; return ``as_of``'s pair.

    The last ``_CREDIT_BACKFILL_OBS`` observations are re-applied to rows that exist,
    so yesterday's row gets yesterday's spread when FRED posts it this morning.
    """
    from trading_intel.clients.fred import HY_OAS_SERIES, IG_OAS_SERIES

    try:
        hy = _dated(fred.series(HY_OAS_SERIES))
        ig = _dated(fred.series(IG_OAS_SERIES))
    except Exception as exc:  # noqa: BLE001 — credit is best-effort
        log.warning("vix_snapshot.credit_failed", error=str(exc))
        return None, None
    recent = sorted(set(hy) | set(ig))[-_CREDIT_BACKFILL_OBS:]
    for d in recent:
        if d == as_of:
            continue
        prior = session.get(VixData, d)
        if prior is not None:
            prior.hy_oas = hy.get(d, prior.hy_oas)
            prior.ig_oas = ig.get(d, prior.ig_oas)
    return hy.get(as_of), ig.get(as_of)


def _stale_copy(session: Session, as_of: date, vix: float | None, vvix: float | None,
                term: dict[str, float | None]) -> bool:
    """2026-11-13 data check D7: on 9/23 VVIX / VIX9D / VIX3M / VIX6M were filed as an exact copy of
    9/22 while VIX itself moved (the Cboe feed served the prior day's quotes). True when all four
    equal the last stored session's values and VIX did not."""
    prior = session.execute(
        select(VixData).where(VixData.date < as_of).order_by(VixData.date.desc()).limit(1)
    ).scalars().first()
    if prior is None or vix is None or prior.vix is None:
        return False
    now = (vvix, term.get("VIX9D"), term.get("VIX3M"), term.get("VIX6M"))
    old = (prior.vvix, prior.vix9d, prior.vix3m, prior.vix6m)
    if any(v is None for v in now) or any(v is None for v in old):
        return False
    same = all(abs(float(a) - float(b)) < 1e-9 for a, b in zip(now, old, strict=True))
    return same and abs(float(vix) - float(prior.vix)) > 1e-9


def run(
    session: Session,
    fred: FredClient,
    cboe: CboeClient,
    *,
    as_of: date | None = None,
    move_close: Callable[[date], float | None] | None = None,
    index_close: Callable[[str, date], float | None] | None = None,
    live: bool = True,
) -> None:
    """Fetch today's macro vol snapshot and upsert it into ``vix_data``.

    VIX is Cboe's SAME-DAY close (the ``_VIX`` quote, run after 16:15 ET). FRED's
    VIXCLS posts a day late, so it is only a fallback when it already carries
    ``as_of`` — otherwise ``vix`` stays empty rather than filing yesterday's close
    under today (2026-10-29 fix: the 10/23 row held 19.03, the 10/22 close; the
    real 10/23 close was 19.45).
    """
    as_of = as_of or eastern_now().date()
    if not is_trading_session(as_of):
        # A holiday run would file the last session's Cboe close under a closed day.
        log.info("vix_snapshot.skipped_non_session", as_of=as_of.isoformat())
        return
    # First: a failed rv20 read rolls the session back, which would undo the credit
    # back-fill below if it ran later.
    rv20 = _latest_realized_vol(session)
    settle_history(session, cboe, as_of)
    # live=False (``--as-of`` re-run of a past day): the live quotes belong to today, so only the
    # history files are read.
    vvix = cboe.vvix() if live else None
    term = dict(_term_structure(cboe)) if live else {}
    missing = [k for k in _HISTORY_NAMES if (vvix if k == "VVIX" else term.get(k)) is None]
    for k in missing:
        v = _history_close(cboe, _HISTORY_NAMES[k], as_of)
        if k == "VVIX":
            vvix = v
        else:
            term[k] = v
    if missing:
        log.warning("vix_snapshot.quote_gaps_filled_from_history", date=as_of.isoformat(),
                    live=live, missing=missing,
                    still_missing=[k for k in missing if (vvix if k == "VVIX" else term.get(k)) is None])
    # 2026-11-23: third source = FMP through CVForge (the path MOVE and the cockpit VIX tab already use).
    # Cboe's live quotes answer 403 from the NAS since 11/20 and its history file only gets the day's row
    # the next morning, so the 16:xx run filed VIX / VVIX / term = empty on 11/20 and 11/23.
    if index_close is not None:
        gaps = [k for k in _HISTORY_NAMES if (vvix if k == "VVIX" else term.get(k)) is None]
        for k in gaps:
            try:
                v = index_close(k, as_of)
            except Exception as exc:  # noqa: BLE001 - one missing index never kills the snapshot
                log.warning("vix_snapshot.fmp_failed", name=k, error=str(exc)[:120])
                v = None
            if v is None:
                continue
            if k == "VVIX":
                vvix = float(v)
            else:
                term[k] = float(v)
        if gaps:
            log.warning("vix_snapshot.gaps_filled_from_fmp", date=as_of.isoformat(), missing=gaps,
                        still_missing=[k for k in gaps if (vvix if k == "VVIX" else term.get(k)) is None])
    vix = term.get("VIX")
    if vix is None:
        vix = _fred_same_day_vix(fred, as_of)
        log.warning("vix_snapshot.cboe_vix_missing", fallback=vix)
    hy_oas, ig_oas = _apply_credit(session, fred, as_of)
    if _stale_copy(session, as_of, vix, vvix, term):
        log.warning("vix_snapshot.stale_copy", date=as_of.isoformat(),
                    note="VVIX / VIX9D / VIX3M / VIX6M equal the last session while VIX moved - not filed")
        vvix = None
        term = {"VIX": vix}
    move = None
    if move_close is not None:
        try:
            move = move_close(as_of)
        except Exception as exc:  # MOVE is optional; never kill the snapshot over it
            log.warning("vix_snapshot.move_failed", error=str(exc)[:120])

    def _sd20(col, today_val: float | None) -> float | None:
        prior = list(
            session.execute(
                select(col).where(VixData.date < as_of).order_by(VixData.date.desc()).limit(19)
            ).scalars()
        )
        window = [v for v in [today_val, *prior] if v is not None]
        return float(pd.Series(window).std(ddof=0)) if len(window) >= 2 else None

    # 2026-12-24: one more try after the other calls (12/23: the VIX family answered nothing, MOVE and VXN seconds later did).
    if index_close is not None and vix is None:
        for k in _HISTORY_NAMES:
            try:
                v = index_close(k, as_of) if (vvix if k == "VVIX" else term.get(k)) is None else None
            except Exception as exc:  # noqa: BLE001
                log.warning("vix_snapshot.fmp_retry_failed", name=k, error=str(exc)[:120])
                v = None
            if v is not None and k == "VVIX":
                vvix = float(v)
            elif v is not None:
                term[k] = float(v)
        vix = term.get("VIX")

    vix_sd20 = _sd20(VixData.vix, vix)
    vvix_sd20 = _sd20(VixData.vvix, vvix)

    vrp = (vix - rv20 * 100.0) if (vix is not None and rv20 is not None) else None

    row = session.get(VixData, as_of)
    if row is None:
        row = VixData(date=as_of)
        session.add(row)
    row.vix = vix if vix is not None else row.vix
    row.vvix = vvix if vvix is not None else row.vvix
    row.move = move if move is not None else row.move  # 2026-11-13: ICE BofA MOVE close from FMP (^MOVE); None when unavailable
    row.hy_oas = hy_oas if hy_oas is not None else row.hy_oas
    row.ig_oas = ig_oas if ig_oas is not None else row.ig_oas
    row.vix_sd20 = vix_sd20
    row.vvix_sd20 = vvix_sd20
    row.vega_zone = classify_zone(row.vix)
    row.vix9d = term["VIX9D"] if term.get("VIX9D") is not None else row.vix9d
    row.vix3m = term["VIX3M"] if term.get("VIX3M") is not None else row.vix3m
    row.vix6m = term["VIX6M"] if term.get("VIX6M") is not None else row.vix6m
    row.vrp = vrp if vrp is not None else row.vrp
    extra = _fill_extra_indexes(session, cboe, as_of, index_close)
    row.vxn = extra.get("vxn")
    row.rvx = extra.get("rvx")
    session.commit()
    log.info(
        "vix_snapshot.done",
        date=as_of.isoformat(), vix=vix, vvix=vvix, zone=row.vega_zone,
        hy_oas=hy_oas, ig_oas=ig_oas,
        vix9d=row.vix9d, vix3m=row.vix3m, vix6m=row.vix6m, vrp=vrp, vxn=row.vxn, rvx=row.rvx,
    )


def build_feeds(settings: object) -> tuple[FredClient, CboeClient, Callable | None, Callable | None]:
    """The four sources ``run`` takes (FRED, Cboe, MOVE close, FMP index close) - shared by ``main`` and the
    pre-brief refill (``brief_prefill``, 2026-11-24)."""
    fred = FredClient(settings)
    cboe = CboeClient()
    move_close = None
    index_close = None
    try:
        from trading_intel.clients.cvforge import CVForgeClient

        cvf = CVForgeClient(settings)

        today = eastern_now().date()

        def index_close(name: str, d: date) -> float | None:
            """FMP close for a Cboe index (^VIX, ^VVIX, ^VIX9D, ^VIX3M, ^VIX6M, ^VXN, ^RVX): the live quote when
            ``d`` is today (run after 16:15 ET = the close), else the end-of-day history row."""
            sym = "^" + name
            if d == today:
                data = cvf.fmp("quote", {"symbol": sym})
                r = data[0] if isinstance(data, list) and data else {}
                ts = r.get("timestamp")
                if ts is not None and datetime.fromtimestamp(float(ts), _ET).date() != d:
                    r = {}  # a stale quote from an earlier session is never filed under today: ask the history row
                v = r.get("price")
                if v not in (None, 0):
                    return float(v)
            data = cvf.fmp("historical-price-eod/light",
                           {"symbol": sym, "from": d.isoformat(), "to": d.isoformat()})
            for r in data if isinstance(data, list) else []:
                if str(r.get("date", ""))[:10] == d.isoformat():
                    v = r.get("price", r.get("close"))
                    return float(v) if v not in (None, 0) else None
            return None

        def move_close(d: date) -> float | None:
            data = cvf.fmp("historical-price-eod/light",
                           {"symbol": "^MOVE", "from": d.isoformat(), "to": d.isoformat()})
            for r in data if isinstance(data, list) else []:
                if str(r.get("date", ""))[:10] == d.isoformat():
                    v = r.get("price", r.get("close"))
                    return float(v) if v is not None else None
            return None
    except Exception as exc:  # no CVForge key on this box: MOVE stays empty, as before
        log.warning("vix_snapshot.move_client_unavailable", error=str(exc)[:120])
    from trading_intel.clients import yahoo_index

    return fred, cboe, move_close, yahoo_index.behind(index_close)      # 2026-12-24: Yahoo's closing quote when FMP has none


def main() -> None:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    settings = get_settings()
    fred, cboe, move_close, index_close = build_feeds(settings)
    session_factory = make_session_factory(settings)
    import argparse

    ap = argparse.ArgumentParser(description="VIX / VVIX / term / credit snapshot")
    ap.add_argument("--as-of", help="YYYY-MM-DD: re-file a past session from the history files")
    args = ap.parse_args()
    as_of = date.fromisoformat(args.as_of) if args.as_of else None
    with session_factory() as session:
        run(session, fred, cboe, as_of=as_of, move_close=move_close, index_close=index_close,
            live=as_of is None)


if __name__ == "__main__":
    main()
