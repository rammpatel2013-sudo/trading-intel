"""Nightly beta-reset monitor job (Phase 5 B1, 2026-11-04) -> ``beta_reset_daily``.

Free data only — no Convex: SPLV / SPHB / SPX daily closes from FMP via CVForge (via
``clients.fmp_prices``; Yahoo exit 2026-11-14) and Cboe COR3M / COR10D / COR90D index history from the Cboe
CDN (via ``clients.cboe``). Full recompute each run (5 years), upserted per date,
so the first run is the backfill and re-runs are idempotent (rule 5). Maths in
``market/beta_reset.py``. Descriptor only (rule 4). DSM ~17:50 ET.

2026-11-22: Cboe posts the day's row in the COR history CSVs only after our 17:50 run, so the
newest row always had COR3M / COR10D / COR90D = NULL (11/20 blank on a big correlation day).
``fill_latest`` now fills the newest SPX date from ``prices.fetch_cboe_index_close`` (Cboe quote,
then FMP). The next night's full recompute overwrites it with the official CSV close.

2026-12-01: credit leg - HYG / IEI daily closes (same FMP source) -> HYG/IEI ratio, credit state and the
combined ``verdict``. A failed HYG/IEI fetch leaves the credit columns NULL and never blocks the job.

Manual run:
    python -m trading_intel.scheduler.jobs.beta_reset
"""

from __future__ import annotations

import uuid
from datetime import date
from collections.abc import Callable
from typing import Any

import structlog
from sqlalchemy.orm import Session

from trading_intel.market import beta_reset as br
from trading_intel.memory.models import BetaResetDaily

log = structlog.get_logger(__name__)

PERIOD = "5y"
COR_NAMES = ("COR3M", "COR10D", "COR90D")


def _closes(price_source: Any, symbol: str) -> dict[date, float]:
    df = price_source.daily_history(symbol, period=PERIOD)
    out = {}
    for d, c in zip(df["date"], df["close"]):
        dd = d.date() if hasattr(d, "date") else d
        if c == c and c:
            out[dd] = float(c)
    return out


def _credit_closes(price_source: Any) -> tuple[dict[date, float], dict[date, float]]:
    try:
        return _closes(price_source, "HYG"), _closes(price_source, "IEI")
    except Exception as exc:  # noqa: BLE001 - context only; never block the job
        log.warning("beta_reset.credit_failed", error=str(exc)[:160])
        return {}, {}


def _cor(cboe: Any) -> dict[str, dict[date, float]]:
    out: dict[str, dict[date, float]] = {}
    for name in COR_NAMES:
        try:
            out[name] = dict(cboe.index_history(name))
        except Exception as exc:  # noqa: BLE001 — context only; never block the job
            log.warning("beta_reset.cor_failed", name=name, error=str(exc))
            out[name] = {}
    return out


def _fetch_one(name: str, day: date) -> float | None:
    from trading_intel.clients.prices import fetch_cboe_index_close

    return fetch_cboe_index_close(f"_{name}", fmp_sym=f"^{name}", as_of=day)


def fill_latest(
    cor: dict[str, dict[date, float]], day: date | None,
    fetch: Callable[[str, date], float | None] = _fetch_one,
) -> list[str]:
    """Fill ``day`` (the newest SPX close) for any COR series the history CSV does not have yet.

    Only the newest day: a live quote is today's value, so it must never fill an older gap.
    Returns the names filled.
    """
    filled: list[str] = []
    if day is None:
        return filled
    for name in COR_NAMES:
        series = cor.setdefault(name, {})
        if day in series:
            continue
        try:
            v = fetch(name, day)
        except Exception as exc:  # noqa: BLE001 - context only; never block the job
            log.warning("beta_reset.cor_fill_failed", name=name, error=str(exc))
            v = None
        if v is not None:
            series[day] = float(v)
            filled.append(name)
    return filled


def upsert(session: Session, rows: list[br.BetaResetRow]) -> int:
    for r in rows:
        session.merge(
            BetaResetDaily(**{k: getattr(r, k) for k in BetaResetDaily.__table__.columns.keys()})
        )
    session.commit()
    return len(rows)


def run(session: Session, price_source: Any, cboe: Any) -> dict:
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="beta_reset")
    spx = _closes(price_source, "SPX")
    splv = _closes(price_source, "SPLV")
    sphb = _closes(price_source, "SPHB")
    hyg, iei = _credit_closes(price_source)
    cor = _cor(cboe)
    filled = fill_latest(cor, max(spx) if spx else None)
    rows = br.compute(spx, splv, sphb, cor, hyg, iei)
    n = upsert(session, rows)
    last = rows[-1] if rows else None
    bound.info(
        "beta_reset.done",
        rows=n,
        last=last.date.isoformat() if last else None,
        label=last.label if last else None,
        verdict=last.verdict if last else None,
        cor_rows={k: len(v) for k, v in cor.items()},
        cor_filled_latest=filled,
    )
    return {"rows": n, "read": br.plain_read(last), "last": last.as_dict() if last else None}


def main() -> None:
    from trading_intel.clients.cboe import CboeClient
    from trading_intel.clients.fmp_prices import fmp_price_source
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.scheduler.jobs._script_report import configure_logging

    configure_logging()
    with make_session_factory(get_settings())() as session:
        out = run(session, fmp_price_source(), CboeClient())
    print(out["read"])


if __name__ == "__main__":
    main()
