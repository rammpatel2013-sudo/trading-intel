"""swing_gate_data.py - created 2026-12-10. DB reads for the Swing Go/No-Go card (trading_intel/market/swing_gate.py).

Reads banked rows only (no vendor calls): macro_series (FRED, written by the macro_series job), vix_data.hy_oas (ICE
high-yield spread, cross-check), equity_bars SPX / SPY / HYG / IEF / RSP / QQEW, squeezemetrics_daily DIX (display-only line). Each part in its own try - a missing part shows as
"no data" on its row and the rest still builds. Descriptor only (rule 4).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import structlog

log = structlog.get_logger(__name__)

MACRO_DAYS = 900  # the curve check looks back 24 months
BARS_DAYS = 420  # 200 sessions + slack; HYG/IEF 52-week high
BAR_SYMS = ("SPX", "SPY", "HYG", "IEF", "RSP", "QQEW")  # RSP / QQEW: equal-weight breadth row (2026-12-19)


def collect(session: Any, today: date | None = None) -> dict[str, Any]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import MacroSeries, VixData
    from trading_intel.memory.models_equity import EquityBar
    from trading_intel.scheduler.jobs.macro_series import SERIES
    from trading_intel.timeutils import eastern_today

    today = today or eastern_today()
    out: dict[str, Any] = {"series": {}}
    _rollback(session)
    try:
        rows = session.execute(
            select(MacroSeries.series_id, MacroSeries.date, MacroSeries.value)
            .where(MacroSeries.series_id.in_(SERIES), MacroSeries.date >= today - timedelta(days=MACRO_DAYS),
                   MacroSeries.date <= today)
            .order_by(MacroSeries.date)
        ).all()
        for sid, d, v in rows:
            out["series"].setdefault(sid, []).append((d.isoformat(), float(v)))
    except Exception as exc:  # noqa: BLE001
        log.warning("swing_gate_data.macro_failed", error=str(exc)[:160])
        _rollback(session)
    try:
        vr = session.execute(
            select(VixData.date, VixData.hy_oas)
            .where(VixData.date >= today - timedelta(days=BARS_DAYS), VixData.date <= today,
                   VixData.hy_oas.is_not(None))
            .order_by(VixData.date)
        ).all()
        out["hy"] = [(d.isoformat(), float(v)) for d, v in vr]
    except Exception as exc:  # noqa: BLE001
        log.warning("swing_gate_data.hy_failed", error=str(exc)[:160])
        _rollback(session)
    try:
        br = session.execute(
            select(EquityBar.symbol, EquityBar.date, EquityBar.close)
            .where(EquityBar.symbol.in_(BAR_SYMS), EquityBar.date >= today - timedelta(days=BARS_DAYS),
                   EquityBar.date <= today, EquityBar.close.is_not(None))
            .order_by(EquityBar.date)
        ).all()
        for s, d, c in br:
            out.setdefault(s.lower(), []).append((d.isoformat(), float(c)))
    except Exception as exc:  # noqa: BLE001
        log.warning("swing_gate_data.bars_failed", error=str(exc)[:160])
        _rollback(session)
    try:   # 2026-12-10: DIX warning line (display only) - SqueezeMetrics' public file, banked nightly
        from trading_intel.memory.models import SqueezeMetricsDaily as SQ

        dr = session.execute(
            select(SQ.date, SQ.dix).where(SQ.date >= today - timedelta(days=BARS_DAYS), SQ.date <= today,
                                          SQ.dix.is_not(None)).order_by(SQ.date)
        ).all()
        out["dix"] = [(d.isoformat(), float(v)) for d, v in dr]
    except Exception as exc:  # noqa: BLE001
        log.warning("swing_gate_data.dix_failed", error=str(exc)[:160])
        _rollback(session)
    return out


def _rollback(session: Any) -> None:  # noqa: ANN401
    fn = getattr(session, "rollback", None)
    if callable(fn):
        fn()
