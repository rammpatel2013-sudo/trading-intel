"""What sits under each ETF board row (2026-11-23): the hidden-rotation read vs SPY and the component breadth.

DB reads + the weekly holdings collect for scheduler/jobs/etf_board.py (split out to keep the job under 400 lines).
Maths: etf_board/rotation.py, etf_board/components.py. Nothing here stores a derived number (rule 8); the only
write is the raw etf_holdings snapshot. Descriptors only (rule 4).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.equity.store import upsert
from trading_intel.etf_board import ETF_LIST
from trading_intel.etf_board import components as comp
from trading_intel.etf_board import rotation as rot
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar
from trading_intel.memory.models_etf import EtfHolding
from trading_intel.timeutils import eastern_now

ROT_KEYS = ("rs_ratio", "rs_mom", "quadrant", "tail", "rel20", "skew25", "skew_chg", "leg_flow", "leg_vol",
            "leg_skew", "rot_read", "rot_score", "cb_ma50_up", "cb_ma150_up", "cb_ma50_chg", "cb_bo_n", "cb_bo_hold",
            "cb_cover", "cb_n", "cb_series", "cb_px", "cb_leg", "leg_breadth")
RS_REF = "SPY"


def skew(session: Session, syms: list[str], day: date) -> dict[str, list[tuple]]:
    """compass_daily 25-delta put-minus-call skew (30d) per ETF, last ~10 sessions, oldest first."""
    q = (select(CompassDaily.symbol, CompassDaily.date, CompassDaily.skew25)
         .where(CompassDaily.symbol.in_(syms), CompassDaily.date <= day,
                CompassDaily.date >= day - timedelta(days=16), CompassDaily.skew25.is_not(None))
         .order_by(CompassDaily.date))
    out: dict[str, list[tuple]] = defaultdict(list)
    for s, d, v in session.execute(q).all():
        out[s].append((d, v))
    return out


def add_rotation(row: dict, bars: list[tuple], spy: list[tuple], skew: list[tuple], day: date) -> dict:
    """Hidden-rotation fields (trading_intel/etf_board/rotation.py) on one board row. Recomputed every build from
    equity_bars + compass_daily skew25 - not stored (rule 8: no copies)."""
    ref = {b[0]: b[4] for b in spy if b[0] <= day}
    pairs = [(b[4], ref[b[0]]) for b in bars if b[0] <= day and b[0] in ref]
    if row["symbol"] == RS_REF or len(pairs) < 2:
        return row
    cl, rf = [p[0] for p in pairs], [p[1] for p in pairs]
    g = rot.rrg(rot.rs_series(cl, rf))
    row.update(rs_ratio=g["rs_ratio"], rs_mom=g["rs_mom"], quadrant=g["quadrant"], tail=g["tail"],
               rel20=rot.rel_ret(cl, rf, 20))
    now = skew[-1][1] if skew and (day - skew[-1][0]).days <= 4 else None
    then = skew[-6][1] if len(skew) >= 6 else (skew[0][1] if len(skew) >= 3 else None)
    row["skew25"] = now
    row["skew_chg"] = None if now is None or then is None else (now - then) * (100 if abs(now) < 1 else 1)
    lg = rot.legs(row, now, then)
    row.update(leg_flow=lg["flow"], leg_vol=lg["vol"], leg_skew=lg["skew"], leg_breadth=lg.get("breadth"))
    if row["quadrant"]:
        row["rot_read"] = rot.read(row["quadrant"], lg)
        row["rot_score"] = rot.score(lg, row["quadrant"])
    return row


HOLDINGS_EVERY_DAYS = 7


def collect_holdings(session: Session, src: object, day: date) -> dict:
    """Weekly: FMP etf/holdings for the board ETFs that hold stocks -> etf_holdings (raw owner). Daily: refresh
    equity_bars for holdings outside the S&P 1500 (the equity pipeline already keeps the 1500 fresh)."""
    from trading_intel.equity import pipeline
    from trading_intel.memory.models_equity import EquityMember

    last = dict(session.execute(select(EtfHolding.etf, func.max(EtfHolding.as_of)).group_by(EtfHolding.etf)).all())
    now = eastern_now().replace(microsecond=0)
    pulled, empty = 0, []
    for etf in comp.STOCK_ETFS:
        if last.get(etf) and (day - last[etf]).days < HOLDINGS_EVERY_DAYS:
            continue
        rows = {}
        for h in src.etf_holdings(etf):
            sym = comp.norm_symbol(str(h.get("asset") or ""))
            w = h.get("weightPercentage")
            if sym and w is not None:
                rows[sym] = {"etf": etf, "symbol": sym, "as_of": day, "weight": float(w), "source": "fmp",
                             "ingested_at": now}
        if rows:
            pulled += upsert(session, EtfHolding, list(rows.values()), ["etf", "symbol", "as_of"])
        else:
            empty.append(etf)
    held = set(_holdings(session, day).get("_all", {}))
    members = set(session.execute(select(EquityMember.symbol).where(EquityMember.end_date.is_(None))).scalars())
    extra = sorted(held - members - set(ETF_LIST))
    bars = pipeline.refresh_bars(session, src, extra, day) if extra else 0
    return {"holdings_rows": pulled, "holdings_empty": empty, "component_bar_symbols": len(extra),
            "component_bar_rows": bars}


def _holdings(session: Session, day: date) -> dict[str, dict[str, float]]:
    """Latest snapshot <= day per ETF: {etf: {symbol: weight %}}, plus "_all" = every held symbol."""
    sub = (select(EtfHolding.etf, func.max(EtfHolding.as_of).label("d")).where(EtfHolding.as_of <= day)
           .group_by(EtfHolding.etf).subquery())
    q = select(EtfHolding.etf, EtfHolding.symbol, EtfHolding.weight).join(
        sub, (EtfHolding.etf == sub.c.etf) & (EtfHolding.as_of == sub.c.d))
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for e, s, w in session.execute(q).all():
        out[e][s] = w or 0.0
        out["_all"][s] = 1.0
    return out


def _component_closes(session: Session, syms: list[str], day: date) -> tuple[list[date], dict[str, dict]]:
    """(session dates from SPY bars, ~330 calendar days; {symbol: {date: close}})."""
    since = day - timedelta(days=330)
    dates = [d for (d,) in session.execute(select(EquityBar.date).where(
        EquityBar.symbol == RS_REF, EquityBar.date >= since, EquityBar.date <= day).order_by(EquityBar.date))]
    out: dict[str, dict] = defaultdict(dict)
    for i in range(0, len(syms), 500):
        for s, d, c in session.execute(select(EquityBar.symbol, EquityBar.date, EquityBar.close).where(
                EquityBar.symbol.in_(syms[i:i + 500]), EquityBar.date >= since, EquityBar.date <= day)).all():
            if c is not None:
                out[s][d] = c
    return dates, out


def add_components(rows: list[dict], session: Session, day: date) -> None:
    """Component breadth fields (etf_board/components.py) on the stock ETFs' rows - recomputed, not stored."""
    hold = _holdings(session, day)
    syms = sorted(hold.pop("_all", {}))
    if not syms:
        return
    dates, closes = _component_closes(session, syms, day)
    for r in rows:
        h = hold.get(r["symbol"])
        if not h:
            continue
        b = comp.breadth(dates, h, closes)
        etf = closes.get(r["symbol"]) or {}
        r.update(cb_ma50_up=b["ma50_up"], cb_ma150_up=b["ma150_up"], cb_ma50_chg=b["ma50_chg"], cb_bo_n=b["bo_n"],
                 cb_bo_hold=b["bo_hold"], cb_cover=b["cover"], cb_n=b["n_holdings"], cb_series=b["series"],
                 cb_px=[etf.get(d) for d in dates[-len(b["series"]):]] if b["series"] else [],
                 cb_leg=b["leg"] if b["cover"] else None)


def add_impl_corr(rows: list[dict], session: Session, day: date) -> None:
    """impl_corr_30d / impl_corr_cover on the stock ETFs' rows (etf_board/impl_corr.py): IV30 of the ETF and its
    holdings = each one's newest compass_daily.iv30 within the last 7 days; weights = etf_holdings."""
    from trading_intel.etf_board.impl_corr import implied_corr

    hold = _holdings(session, day)
    names = sorted(hold.pop("_all", {}))
    if not names:
        return
    want = sorted(set(names) | {r["symbol"] for r in rows})
    ivs: dict[str, float] = {}
    for i in range(0, len(want), 500):
        q = (select(CompassDaily.symbol, CompassDaily.date, CompassDaily.iv30)
             .where(CompassDaily.symbol.in_(want[i:i + 500]), CompassDaily.date <= day,
                    CompassDaily.date >= day - timedelta(days=7), CompassDaily.iv30.is_not(None))
             .order_by(CompassDaily.date))
        for s, _d, v in session.execute(q).all():
            ivs[s] = v if v < 5 else v / 100.0     # newest wins; IV stored as a decimal (guard for vol points)
    for r in rows:
        h = hold.get(r["symbol"])
        res = implied_corr(ivs.get(r["symbol"]), h, ivs) if h else None
        if res:
            r.update(impl_corr_30d=round(res["rho"], 4), impl_corr_cover=round(res["cover"], 3), impl_corr_n=res["n"])


TRACK_DAYS = 400


def paper_track(session: Session, day: date) -> dict:
    """Stored rotation calls (compass_daily rot_read, 0080) scored vs SPY 5 / 10 / 20 sessions later."""
    since = day - timedelta(days=TRACK_DAYS)
    calls = [(d, s, r) for s, d, r in session.execute(select(CompassDaily.symbol, CompassDaily.date, CompassDaily.rot_read)
             .where(CompassDaily.symbol.in_(ETF_LIST), CompassDaily.date >= since, CompassDaily.date <= day,
                    CompassDaily.rot_read.is_not(None))).all()]
    if not calls:
        return {"since": None, "calls": 0, "by_read": {}}
    syms = sorted({c[1] for c in calls} | {RS_REF})
    closes: dict = defaultdict(dict)
    for s, d, c in session.execute(select(EquityBar.symbol, EquityBar.date, EquityBar.close).where(
            EquityBar.symbol.in_(syms), EquityBar.date >= since)).all():
        if c is not None:
            closes[s][d] = c
    dates = sorted(closes.get(RS_REF, {}))
    first = min(c[0] for c in calls)
    return {"since": first.isoformat(), "calls": len(calls), "horizons": list(rot.HORIZONS),
            "by_read": rot.track(calls, closes, closes.get(RS_REF, {}), dates)}
