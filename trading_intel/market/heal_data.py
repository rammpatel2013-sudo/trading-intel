"""Market repair checklist - DB reads (created 2026-12-10). Feeds trading_intel.market.heal_check.build.

Reads banked rows only (no vendor calls): equity_bars (index + ETF closes, S&P 1500 and Nasdaq 100 member bars),
vix_data (VIX, VIX3M, VXN, RVX), breadth_snapshots (NYSE + Nasdaq advancers / decliners -> our NYMO / NASI). Every part in its own try - a missing
part shows as "no data" on its rows, the rest still builds. Descriptor only (rule 4).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import structlog

from trading_intel.market import heal_check as hc

log = structlog.get_logger(__name__)

IDX = ("SPX", "IXIC", "IWM", "NYA", "RSP", "SMH", "SPY")
STOCKBEE_CODES = ("SP500", "SP400", "SP600")
COUNT_DAYS = 15
BARS_LOOKBACK_DAYS = 400  # 252 sessions + the 15 counted + slack for holidays


def collect(session: Any, today: date | None = None) -> dict[str, Any]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import BreadthSnapshot, VixData
    from trading_intel.memory.models_equity import EquityBar, EquityMember
    from trading_intel.timeutils import eastern_today

    today = today or eastern_today()
    h: dict[str, Any] = {"idx": {}, "vol": {}}
    _rollback(session)  # an earlier failed read on the shared session must not poison these
    try:
        rows = session.execute(
            select(EquityBar.symbol, EquityBar.date, EquityBar.close)
            .where(EquityBar.symbol.in_(IDX), EquityBar.date >= today - timedelta(days=200), EquityBar.date <= today,
                   EquityBar.close.is_not(None))
            .order_by(EquityBar.date)
        ).all()
        for s, d, c in rows:
            h["idx"].setdefault(s, []).append((d.isoformat(), float(c)))
        spx = h["idx"].get("SPX") or []
        h["ref_date"] = spx[-1][0] if spx else None
    except Exception as exc:  # noqa: BLE001
        log.warning("heal_data.idx_failed", error=str(exc)[:160])
        _rollback(session)
    # two reads: VIX / VIX3M never depend on the newer VXN / RVX columns (alembic 0102)
    for cols in ((("vix", "VIX"), ("vix3m", "VIX3M")), (("vxn", "VXN"), ("rvx", "RVX"))):
        try:
            vr = session.execute(
                select(VixData.date, *[getattr(VixData, c) for c, _ in cols])
                .where(VixData.date >= today - timedelta(days=150), VixData.date <= today)
                .order_by(VixData.date)
            ).all()
            for j, (_, key) in enumerate(cols, start=1):
                h["vol"][key] = [(r[0].isoformat(), float(r[j])) for r in vr if r[j] is not None]
        except Exception as exc:  # noqa: BLE001
            log.warning("heal_data.vol_failed", cols=[c for c, _ in cols], error=str(exc)[:160])
            _rollback(session)
    # 2026-12-10 (Mithil "yes"): NYMO / NASI from the full NYSE and Nasdaq common-stock lists (exchange_breadth
    # rows in breadth_snapshots, sources nyse / nasdaq). Fallback: S&P 500 McClellan / Nasdaq 100 members below.
    try:
        ex = session.execute(
            select(BreadthSnapshot.source, BreadthSnapshot.ts, BreadthSnapshot.advancers, BreadthSnapshot.decliners)
            .where(BreadthSnapshot.source.in_(("nyse", "nasdaq")), BreadthSnapshot.advancers.is_not(None),
                   BreadthSnapshot.decliners.is_not(None))
            .order_by(BreadthSnapshot.ts)
        ).all()
        ad = {"nyse": [], "nasdaq": []}
        for src, d, a, b in ex:
            ad[src].append((d.isoformat(), int(a), int(b)))
        if len(ad["nyse"]) >= 40:
            h["nymo"] = [(d, o) for d, o, _ in hc.mcclellan(ad["nyse"])][-5:]
            h["nymo_src"] = "NYSE"
        if len(ad["nasdaq"]) >= 40:
            h["nasi"] = hc.mcclellan(ad["nasdaq"])
            h["nasi_src"] = "Nasdaq"
    except Exception as exc:  # noqa: BLE001
        log.warning("heal_data.exchange_failed", error=str(exc)[:160])
        _rollback(session)
    # 2026-12-10 (Mithil "ok"): Titanic row - NYSE common-stock new highs / lows per day + a year of SPX closes
    try:
        nr = session.execute(
            select(BreadthSnapshot.ts, BreadthSnapshot.new_highs, BreadthSnapshot.new_lows,
                   BreadthSnapshot.n_constituents)
            .where(BreadthSnapshot.source == "nyse", BreadthSnapshot.ts <= today,
                   BreadthSnapshot.new_highs.is_not(None), BreadthSnapshot.new_lows.is_not(None),
                   BreadthSnapshot.n_constituents.is_not(None))
            .order_by(BreadthSnapshot.ts.desc()).limit(40)
        ).all()
        h["nyse_hl"] = [(d.isoformat(), int(a), int(b), int(n)) for d, a, b, n in reversed(nr)]
        sr = session.execute(
            select(EquityBar.date, EquityBar.close)
            .where(EquityBar.symbol == "SPX", EquityBar.date >= today - timedelta(days=BARS_LOOKBACK_DAYS),
                   EquityBar.date <= today, EquityBar.close.is_not(None))
            .order_by(EquityBar.date)
        ).all()
        h["spx_year"] = [(d.isoformat(), float(c)) for d, c in sr]
    except Exception as exc:  # noqa: BLE001
        log.warning("heal_data.titanic_failed", error=str(exc)[:160])
        _rollback(session)
    if "nymo" not in h:
        try:
            br = session.execute(
                select(BreadthSnapshot.ts, BreadthSnapshot.mcclellan_osc)
                .where(BreadthSnapshot.source == "fmp_sp500", BreadthSnapshot.mcclellan_osc.is_not(None))
                .order_by(BreadthSnapshot.ts.desc()).limit(5)
            ).all()
            h["nymo"] = [(d.isoformat(), float(v)) for d, v in reversed(br)]
            h["nymo_src"] = "S&P 500"
        except Exception as exc:  # noqa: BLE001
            log.warning("heal_data.nymo_failed", error=str(exc)[:160])
            _rollback(session)
    try:
        mem = session.execute(
            select(EquityMember.symbol, EquityMember.index_code)
            .where(EquityMember.index_code.in_((*STOCKBEE_CODES, "NDX100")), EquityMember.end_date.is_(None))
        ).all()
        sb_syms = {s for s, c in mem if c in STOCKBEE_CODES}
        ndx_syms = {s for s, c in mem if c == "NDX100"}
        panel: dict[str, list[tuple]] = {}
        q = (select(EquityBar.symbol, EquityBar.date, EquityBar.high, EquityBar.low, EquityBar.close,
                    EquityBar.volume)
             .where(EquityBar.symbol.in_(sorted(sb_syms | ndx_syms)),
                    EquityBar.date >= today - timedelta(days=BARS_LOOKBACK_DAYS), EquityBar.date <= today,
                    EquityBar.close.is_not(None))
             .order_by(EquityBar.symbol, EquityBar.date))
        for s, d, hi, lo, c, v in session.execute(q):
            panel.setdefault(s, []).append((d.isoformat(), _f(hi), _f(lo), float(c), v))
        spx_dates = [d for d, _ in h["idx"].get("SPX") or []][-COUNT_DAYS:]
        h["sb"] = hc.daily_counts({s: panel[s] for s in sb_syms if s in panel}, spx_dates) if spx_dates else {}
        if "nasi" not in h:
            h["nasi"] = hc.mcclellan(hc.adv_dec({s: panel[s] for s in ndx_syms if s in panel}))
            h["nasi_src"] = "Nasdaq 100"
        h["n_sb"], h["n_ndx"] = len(sb_syms & set(panel)), len(ndx_syms & set(panel))
    except Exception as exc:  # noqa: BLE001
        log.warning("heal_data.panel_failed", error=str(exc)[:160])
        _rollback(session)
    return h


def _f(x: object) -> float | None:
    try:
        return float(x) if x is not None else None  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _rollback(session: Any) -> None:  # noqa: ANN401
    fn = getattr(session, "rollback", None)
    if callable(fn):
        fn()
