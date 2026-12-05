"""Additional MCP tool functions — one granular reader per collected table.

Companion to ``trading_intel.mcp.tools``. Split out to keep each module under
the 400-line cap (CLAUDE.md code style). Same contract as ``tools``: every
function takes a ``Session`` (plus args) and returns a JSON-serialisable dict.

Tools are READ-ONLY by design (FlashAlpha rule 4 + rule 1 spirit). They never
call ConvexValue, never write to ``signals``, and never persist anything —
everything stored here arrived via a scheduled collector job.

Coverage (table -> tool):
    oi_chain_eod     -> get_walls, get_oi_changes, get_straddle
    gex_rolling/term -> get_gex_term
    vol_richness     -> get_vol_richness
    vix_data         -> get_vix
    index_skew_daily -> get_index_skew
    iv_tenor_snapshots-> get_iv_tenor
    vix_options_chain-> get_vix_options
    live_gex         -> get_live_gex
    intraday_flow    -> get_intraday_flow
    delta_flow       -> get_delta_flow
    research_notes   -> get_research_note
    surface_reports  -> get_surface_report
    watchlist_entries-> get_research_watchlist
    signals          -> get_signals
    confluence files -> get_confluence (reports/confluence/*.json; computes when missing)
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.config import Settings
from trading_intel.timeutils import live_expiry_floor, same_day_years, same_front_basis
from trading_intel.dashboard.skew_data import vix_options_today
from trading_intel.dashboard.ticker_data import (
    intraday_by_strike,
    latest_snapshot,
    load_intraday_flow_series,
    load_latest_intraday_flow,
)
from trading_intel.errors import ComputationError
from trading_intel.flow.report import build_flow_report
from trading_intel.flow.scorecard import build_scorecard
from trading_intel.greeks.straddle import atm_straddle, straddle_decay
from trading_intel.mcp.tools import _iso_day, _iso_ts, _normalise_symbols, _num
from trading_intel.memory.models import (
    DeltaFlow,
    GexRolling,
    GexTerm,
    GreeksSnapshot,
    IndexSkewDaily,
    IvTenorSnapshot,
    LiveGex,
    OiChainEod,
    QuoteDaily,
    ResearchNote,
    Signal,
    SqueezeMetricsDaily,
    SurfaceReport,
    VixData,
    VolRichness,
    VolSurfaceCM,
    WatchlistEntry,
)
from trading_intel.prices.realized_vol import rv_rolloff_projection
from trading_intel.market.clean_iv import book_fix

log = structlog.get_logger(__name__)

_TOP_DEFAULT = 15


# ── oi_chain_eod ───────────────────────────────────────────────────────


def _latest_oi_ts(session: Session, symbol: str) -> datetime | None:
    return session.execute(
        select(OiChainEod.ts)
        .where(OiChainEod.symbol == symbol, OiChainEod.source.like("convex%"))
        .order_by(OiChainEod.ts.desc())
        .limit(1)
    ).scalar_one_or_none()


def _expiry_floor(ts: datetime) -> date:
    """First expiry still alive in the book stamped ``ts`` (its same-day expiry drops at 16:15 ET).

    Holds for ANY later read too — the Friday book read on the weekend no longer
    carries Friday's settled contracts (2026-10-29 fix; see ``timeutils.same_day_settled``).
    """
    return live_expiry_floor(ts.date())


def get_walls(
    session: Session,
    symbol: str,
    *,
    dte_max: int = 60,
    spot_override: float | None = None,
    drop_matched: bool = True,
) -> dict[str, Any]:
    """Call-wall / put-wall for one ticker from the latest EOD per-strike chain.

    The *call wall* is the strike carrying the most call-side gamma-OI (``gxoi``)
    — dealer-defended resistance / a pin; the *put wall* is the analogous put-side
    support. Sums ``gxoi`` by strike within each side over options with
    ``dte <= dte_max`` from the newest ``oi_chain_eod`` snapshot. Regime
    descriptor only — never a signal (FlashAlpha rule 4).

    ``drop_matched`` (default on, 2026-11-13 data check D2): at each strike + expiry the
    open interest held on BOTH sides (min(call OI, put OI) - box / conversion financing,
    e.g. the 7000 / 8000 piles) is removed before the walls are picked. It cancels in net
    gamma but used to win the wall contest (8000 / 7000 with spot near 7,550).
    """
    sym = symbol.strip().upper()
    dte_c = max(0, min(int(dte_max), 365))
    ts = _latest_oi_ts(session, sym)
    if ts is None:
        return {"symbol": sym, "found": False, "call_wall": None, "put_wall": None}

    raw = session.execute(
        select(
            OiChainEod.expiry,
            OiChainEod.strike,
            OiChainEod.cp,
            func.sum(OiChainEod.gxoi).label("gxoi"),
            func.sum(OiChainEod.oi).label("oi"),
            func.avg(OiChainEod.iv).label("iv"),
        )
        .where(
            OiChainEod.symbol == sym,
            OiChainEod.source.like("convex%"),
            OiChainEod.ts == ts,
            OiChainEod.dte <= dte_c,
            OiChainEod.expiry >= _expiry_floor(ts),
        )
        .group_by(OiChainEod.expiry, OiChainEod.strike, OiChainEod.cp)
    ).all()
    if not raw:
        return {"symbol": sym, "found": False, "call_wall": None, "put_wall": None}
    # 2026-11-21: the 08:35 book's vendor IV is broken on some expiries (11/13 fake 7,860 call wall from a 0.23%
    # IV) -> rescale gamma-OI to our own IVs from the quote mids. End-of-day books are unchanged.
    fix = book_fix(session, sym, ts)
    if fix is not None:
        raw = [_Raw(r.expiry, r.strike, r.cp, fix.gxoi(r.expiry, r.strike, r.cp, r.oi, r.gxoi), r.oi)
               for r in raw]
    rows, matched_oi = _walls_rows(raw, drop_matched=drop_matched)

    out: dict[str, Any] = {"symbol": sym, "as_of": _iso_day(ts), "dte_max": dte_c,
                           "matched_removed": bool(drop_matched), "matched_oi_removed": matched_oi}
    if fix is not None:
        out["iv_source"] = "own IVs from the 08:35 quote mids (gamma-OI rescaled)"
    if drop_matched:
        out["matched_note"] = ("open interest held on both the call and the put at the same strike "
                               "and expiry (box / conversion financing) is left out of the walls")
    snap = latest_snapshot(session, sym)
    spot = _num(snap.spot) if snap is not None else None
    if spot_override is not None:
        spot = float(spot_override)
    out["spot"] = spot
    # A wall is a level price has to GO THROUGH: the call wall sits at/above
    # spot, the put wall at/below. Unconstrained, the 2026-10-22 brief named
    # 8,000 as BOTH walls — the Dec collar pile (500K calls / 400K puts) beat
    # every strike near price on raw γ·OI. The pile is still worth naming, so
    # it is reported separately as the ``magnet`` (largest γ·OI either side).
    for label, code in (("call", "C"), ("put", "P")):
        side = [
            {"strike": _num(r.strike), "gxoi": _num(r.gxoi), "oi": _num(r.oi)}
            for r in rows
            if str(r.cp).upper().startswith(code) and r.gxoi is not None
        ]
        side.sort(key=lambda d: (d["gxoi"] or 0.0), reverse=True)
        out[f"{label}_top_strikes"] = side[:5]
        if spot is not None:
            keep = (lambda d: d["strike"] >= spot) if code == "C" else (lambda d: d["strike"] <= spot)
            side = [d for d in side if d["strike"] is not None and keep(d)]
        out[f"{label}_wall"] = side[0]["strike"] if side else None
        out[f"{label}_wall_gxoi"] = side[0]["gxoi"] if side else None
    by_strike: dict[float, float] = {}
    for r in rows:
        if r.gxoi is not None and r.strike is not None:
            by_strike[float(r.strike)] = by_strike.get(float(r.strike), 0.0) + float(r.gxoi)
    if by_strike:
        mk = max(by_strike, key=by_strike.get)
        out["magnet"] = {"strike": mk, "gxoi": by_strike[mk]}
    out["found"] = True
    return out


class _Raw:
    """A grouped (expiry, strike, cp) row with gxoi rescaled to own IVs."""

    __slots__ = ("expiry", "strike", "cp", "gxoi", "oi")

    def __init__(self, expiry: Any, strike: Any, cp: Any, gxoi: float | None, oi: Any) -> None:
        self.expiry, self.strike, self.cp, self.gxoi, self.oi = expiry, strike, cp, gxoi, oi


class _WallRow:
    """One (strike, side) total after the matched-pair removal (same attribute names as the
    old grouped query rows, so the wall code below is unchanged)."""

    __slots__ = ("strike", "cp", "gxoi", "oi")

    def __init__(self, strike: float, cp: str, gxoi: float, oi: float) -> None:
        self.strike, self.cp, self.gxoi, self.oi = strike, cp, gxoi, oi


def _walls_rows(raw: list, *, drop_matched: bool) -> tuple[list[_WallRow], float]:
    """Sum (expiry, strike, cp) rows to (strike, cp). With ``drop_matched`` each side keeps only
    the OI above min(call OI, put OI) at that strike + expiry; gxoi is scaled the same way
    (gamma·OI is linear in OI). Returns the rows and the total matched OI removed (both sides)."""
    by_k: dict[tuple, dict[str, tuple[float, float]]] = {}
    for r in raw:
        if r.strike is None or r.cp is None:
            continue
        side = "C" if str(r.cp).upper().startswith("C") else "P"
        k = (r.expiry, float(r.strike))
        g0, o0 = by_k.setdefault(k, {}).get(side, (0.0, 0.0))
        by_k[k][side] = (g0 + float(r.gxoi or 0.0), o0 + float(r.oi or 0.0))
    tot: dict[tuple[float, str], list[float]] = {}
    removed = 0.0
    for (_exp, strike), sides in by_k.items():
        m = 0.0
        if drop_matched and "C" in sides and "P" in sides:
            m = max(0.0, min(sides["C"][1], sides["P"][1]))
        for side, (g, oi) in sides.items():
            keep = 1.0 if oi <= 0 else max(0.0, oi - m) / oi
            acc = tot.setdefault((strike, side), [0.0, 0.0])
            acc[0] += g * keep
            acc[1] += oi * keep
        removed += 2.0 * m
    rows = [_WallRow(k, side, v[0], v[1]) for (k, side), v in tot.items()]
    return rows, removed


def _prev_oi_ts(session: Session, symbol: str, ts: datetime) -> datetime | None:
    """Timestamp of the EOD snapshot immediately before ``ts`` (or None)."""
    return session.execute(
        select(OiChainEod.ts)
        .where(OiChainEod.symbol == symbol, OiChainEod.source.like("convex%"), OiChainEod.ts < ts)
        .order_by(OiChainEod.ts.desc())
        .limit(1)
    ).scalar_one_or_none()


def _snapshot_spot_on(session: Session, symbol: str, ts: datetime) -> float | None:
    """Aggregate-snapshot spot for ``symbol`` on the calendar date of ``ts``."""
    row = session.execute(
        select(GreeksSnapshot.spot)
        .where(GreeksSnapshot.symbol == symbol, GreeksSnapshot.source == "convex",
               func.date(GreeksSnapshot.ts) == ts.date())
        .order_by(GreeksSnapshot.ts.desc())
        .limit(1)
    ).scalar_one_or_none()
    return _num(row) if row is not None else None


def _straddle_from_oi(
    session: Session,
    symbol: str,
    ts: datetime,
    spot: float,
    dte_max: int,
    floor: date | None = None,
) -> dict[str, Any] | None:
    """ATM straddle dict from one ``oi_chain_eod`` snapshot, or None if unpriceable.

    ``floor`` = first expiry to include (settled expiries below it are skipped).
    A dte-0 leg (the morning index book's same-day expiry) is priced with the real
    time left to 16:00, not the one-hour floor a whole-day count would hit.
    """
    from trading_intel.market.expiry_floor import first_live_expiry

    floor = max(floor or ts.date(), first_live_expiry(ts))  # 2026-12-05: a 16:00 book's same-day expiry settled
    rows = session.execute(
        select(OiChainEod.strike, OiChainEod.cp, OiChainEod.dte, OiChainEod.iv, OiChainEod.expiry).where(
            OiChainEod.symbol == symbol,
            OiChainEod.source.like("convex%"),
            OiChainEod.ts == ts,
            OiChainEod.expiry >= floor,
            OiChainEod.dte <= dte_max,
            OiChainEod.iv.isnot(None),
        )
    ).all()
    if not rows:
        return None
    d0 = same_day_years(ts.date()) * 365.0  # in days, for the dte-0 leg
    fix = book_fix(session, symbol, ts)   # 2026-11-21: own IVs on the 08:35 book (None for EOD books)
    frame = pd.DataFrame(
        [{"opt_kind": r.cp, "strike": r.strike,
          "iv": fix.iv(r.expiry, r.strike, r.iv) if fix is not None else r.iv,
          "expiration": r.dte if r.dte else d0} for r in rows]
    )
    try:
        res = atm_straddle(frame, float(spot))
    except ComputationError:
        return None
    if not res:
        return None
    if isinstance(res.get("dte"), (int, float)) and res["dte"] < 1:
        res["dte"] = 0  # the same-day leg was priced in fractional days; report it as 0DTE
    out = {k: (_num(v) if isinstance(v, float) else v) for k, v in res.items()}
    if fix is not None:
        out["iv_source"] = "own IVs from the 08:35 quote mids"
    return out


def get_straddle(session: Session, symbol: str, *, dte_max: int = 400) -> dict[str, Any]:
    """ATM straddle price + expected-move range + day-over-day decay (latest EOD chain).

    The at-the-money straddle (ATM call + ATM put) is the market's compact
    expected-move read: ``spot +/- straddle`` brackets the day's likely range, and
    "is the straddle decaying vs the prior session?" is VS3D's charm-validity
    cross-check -- charm leads only while the straddle bleeds; a straddle repricing
    *up* means other flows are overpowering it. Priced with Black-Scholes from each
    ATM leg's stored ``iv`` (the chain carries iv, not premium) over the front
    expiration in the newest ``oi_chain_eod`` snapshot. Regime descriptor only --
    never a signal (FlashAlpha rule 4). See
    ``docs/learning/vs3d-dealer-exposure-digest.md``.
    """
    sym = symbol.strip().upper()
    dte_c = max(0, min(int(dte_max), 400))
    ts = _latest_oi_ts(session, sym)
    if ts is None:
        return {"symbol": sym, "found": False, "straddle": None}
    snap = latest_snapshot(session, sym)
    spot = _num(snap.spot) if snap is not None else None
    if spot is None or spot <= 0:
        return {"symbol": sym, "found": False, "straddle": None, "reason": "no spot"}

    floor = _expiry_floor(ts)
    cur = _straddle_from_oi(session, sym, ts, float(spot), dte_c, floor)
    if not cur:
        return {"symbol": sym, "found": False, "straddle": None}

    out: dict[str, Any] = {"symbol": sym, "as_of": _iso_day(ts), "dte_max": dte_c}
    out.update(cur)

    prev_ts = _prev_oi_ts(session, sym, ts)
    if prev_ts is not None and not same_front_basis(prev_ts, ts):
        out["decay"] = None  # 10/22 front-expiry change: yesterday's book isn't comparable
        prev_ts = None
    if prev_ts is not None:
        # 2026-11-10 fix: price the SAME expiry in the prior book (today's 0DTE at yesterday's
        # close = the straddle the market paid for this session; VolSignals' "61 pts"). The old
        # same-offset rule priced yesterday's own expiring contract at its close (~0 time left,
        # e.g. 22.7 on 11/09) and called a normal bleed "repricing_up".
        prev_spot = _snapshot_spot_on(session, sym, prev_ts) or spot
        prev = _straddle_from_oi(
            session, sym, prev_ts, float(prev_spot), dte_c + 7, floor
        )
        if prev and prev.get("straddle"):
            try:
                decay = straddle_decay(float(cur["straddle"]), float(prev["straddle"]))
            except ComputationError:
                decay = None
            if decay is not None:
                decay["as_of_prior"] = _iso_day(prev_ts)
                decay["prior_straddle"] = prev["straddle"]
                decay["prior_note"] = "same expiry, priced at the prior session's close"
            out["decay"] = decay
    out["found"] = True
    return out


def get_oi_changes(
    session: Session, symbol: str, *, dte_max: int = 60, top: int = _TOP_DEFAULT
) -> dict[str, Any]:
    """Biggest day-over-day open-interest changes per strike (latest EOD snapshot).

    Reads ``oi_chain_eod`` (vendor ``oi_ch`` -> ``oi_change``). Returns the strikes
    with the largest absolute OI change plus net call / put OI-change totals — a
    descriptive read on where positioning was added or closed. Rule 4: descriptor
    only, never a signal.
    """
    sym = symbol.strip().upper()
    dte_c = max(0, min(int(dte_max), 365))
    top_c = max(1, min(int(top), 100))
    ts = _latest_oi_ts(session, sym)
    if ts is None:
        return {"symbol": sym, "found": False, "rows": [], "count": 0}

    rows = session.execute(
        select(
            OiChainEod.expiry,
            OiChainEod.strike,
            OiChainEod.cp,
            OiChainEod.dte,
            OiChainEod.oi,
            OiChainEod.oi_change,
            OiChainEod.volume,
            OiChainEod.source,
        ).where(
            OiChainEod.symbol == sym,
            OiChainEod.source.like("convex%"),
            OiChainEod.ts == ts,
            OiChainEod.dte <= dte_c,
            OiChainEod.expiry >= _expiry_floor(ts),
        )
    ).all()
    if not rows:
        return {"symbol": sym, "found": False, "rows": [], "count": 0}

    # 2026-11-20: key by source too - SPX carries an AM-settled book (``convex_am_set``: SPX
    # monthly / SPXO) and a PM book (``convex_am``: SPXW) on the same expiry+strike+side; one key
    # made them overwrite each other (Dec 7000P showed -461k = SPXW OI minus both books' prior OI).
    def _key(r: Any) -> tuple:
        return (r.source, r.expiry, r.strike, r.cp)

    chg = {_key(r): r.oi_change for r in rows}
    source = "vendor oi_change"
    if not any(v for v in chg.values()):
        # 2026-11-13 data check D6: the vendor's oi_change was all zero on 11/12 (the newest book
        # was a morning pull before the counts rolled). Fall back to OI minus the newest earlier
        # book whose OI totals differ, matched on source + expiry + strike + side.
        prev = _prev_distinct_oi(session, sym, ts, rows)
        if prev is not None:
            pts, prev_oi = prev
            chg = {k: float(r.oi or 0.0) - prev_oi.get(k, 0.0) for r in rows for k in [_key(r)]}
            source = f"computed vs the {pts:%Y-%m-%d %H:%M} book (vendor oi_change was all zero)"
    recs = [
        {
            "expiry": _iso_day(r.expiry),
            "strike": _num(r.strike),
            "cp": r.cp,
            "dte": r.dte,
            "oi": _num(r.oi),
            "oi_change": _num(chg.get(_key(r))),
            "volume": _num(r.volume),
            "settle": "AM" if str(r.source or "").endswith("_set") else "PM",
        }
        for r in rows
    ]
    call_chg = sum((d["oi_change"] or 0) for d in recs if str(d["cp"]).upper().startswith("C"))
    put_chg = sum((d["oi_change"] or 0) for d in recs if str(d["cp"]).upper().startswith("P"))
    ranked = sorted(recs, key=lambda d: abs(d["oi_change"] or 0.0), reverse=True)[:top_c]
    return {
        "symbol": sym,
        "as_of": _iso_day(ts),
        "oi_change_source": source,
        "dte_max": dte_c,
        "net_call_oi_change": float(call_chg),
        "net_put_oi_change": float(put_chg),
        "rows": ranked,
        "count": len(ranked),
        "found": True,
    }


def _prev_distinct_oi(
    session: Session, sym: str, ts: datetime, rows: list
) -> tuple[datetime, dict[tuple, float]] | None:
    """The newest book before ``ts`` whose total OI differs from ``rows`` (an unrolled morning
    pull repeats the prior close's OI), as {(source, expiry, strike, cp): oi}.
    Looks back 6 books."""
    tot_now = sum(float(r.oi or 0.0) for r in rows)
    keys = {(r.source, r.expiry, r.strike, r.cp) for r in rows}
    cand = session.execute(
        select(OiChainEod.ts)
        .where(OiChainEod.symbol == sym, OiChainEod.source.like("convex%"), OiChainEod.ts < ts)
        .group_by(OiChainEod.ts)
        .order_by(OiChainEod.ts.desc())
        .limit(6)
    ).scalars().all()
    for pts in cand:
        prev = session.execute(
            select(OiChainEod.source, OiChainEod.expiry, OiChainEod.strike, OiChainEod.cp,
                   func.sum(OiChainEod.oi))
            .where(OiChainEod.symbol == sym, OiChainEod.source.like("convex%"), OiChainEod.ts == pts)
            .group_by(OiChainEod.source, OiChainEod.expiry, OiChainEod.strike, OiChainEod.cp)
        ).all()
        m = {(s, e, k, c): float(o or 0.0) for s, e, k, c, o in prev if (s, e, k, c) in keys}
        if m and abs(sum(m.values()) - tot_now) > 1e-6 * max(1.0, tot_now):
            return pts, m
    return None


# ── gex_rolling + gex_term ─────────────────────────────────────────────


def get_gex_term(session: Session, symbol: str) -> dict[str, Any]:
    """Rolling total GEX + per-expiration term structure for one ticker (latest EOD).

    ``gex_rolling`` carries net signed gamma-OI over the rolling window; the
    matching ``gex_term`` rows break that out per expiration so you can see where
    the gamma sits along the curve. Descriptor only (rule 4).
    """
    sym = symbol.strip().upper()
    roll = session.execute(
        select(GexRolling).where(GexRolling.symbol == sym).order_by(GexRolling.ts.desc()).limit(1)
    ).scalar_one_or_none()
    if roll is None:
        return {"symbol": sym, "found": False, "term": [], "count": 0}

    term_rows = session.execute(
        select(GexTerm.expiration, GexTerm.dte, GexTerm.gex)
        .where(
            GexTerm.symbol == sym,
            GexTerm.ts == roll.ts,
            GexTerm.source == roll.source,
        )
        .order_by(GexTerm.dte.asc())
    ).all()
    term = [
        {"expiration": _iso_day(r.expiration), "dte": r.dte, "gex": _num(r.gex)} for r in term_rows
    ]
    return {
        "symbol": sym,
        "as_of": _iso_day(roll.ts),
        "spot": _num(roll.spot),
        "window_days": roll.window_days,
        "gex_total": _num(roll.gex_total),
        "n_expirations": roll.n_expirations,
        "term": term,
        "count": len(term),
        "found": True,
    }


# ── vol_richness ───────────────────────────────────────────────────────


def get_vol_richness(
    session: Session,
    symbols: list[str] | None = None,
    *,
    settings: Settings,
    horizon_dte: int = 30,
) -> dict[str, Any]:
    """Latest IV-vs-forecast-RV richness scan per symbol at one horizon.

    Reads ``vol_richness``: the variance-risk-premium (``vrp_pts``) standardized
    to the name's own history (``vrp_pctile`` / ``iv_rank``), term/skew context
    and the regime-gated descriptive ``label`` (rich/cheap). Descriptor only —
    rule 4.
    """
    syms = _normalise_symbols(session, symbols, settings)
    hz = int(horizon_dte)
    out_rows: list[dict[str, Any]] = []
    for sym in syms:
        row = session.execute(
            select(VolRichness)
            .where(VolRichness.symbol == sym, VolRichness.horizon_dte == hz)
            .order_by(VolRichness.ts.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row is None:
            continue
        out_rows.append(
            {
                "symbol": sym,
                "as_of": _iso_day(row.ts),
                "horizon_dte": hz,
                "iv_atm": _num(row.iv_atm),
                "fcst_rv": _num(row.fcst_rv),
                "vrp_pts": _num(row.vrp_pts),
                "vrp_pctile": _num(row.vrp_pctile),
                "iv_rank": _num(row.iv_rank),
                "term_slope": _num(row.term_slope),
                "skew_25d": _num(row.skew_25d),
                "regime_zone": row.regime_zone,
                "richness_score": _num(row.richness_score),
                "label": row.label,
            }
        )
    return {
        "symbols": syms,
        "horizon_dte": hz,
        "rows": out_rows,
        "count": len(out_rows),
        "found": bool(out_rows),
    }


# ── vix_data ───────────────────────────────────────────────────────────


def get_vix(session: Session, *, days: int = 60) -> dict[str, Any]:
    """VIX complex daily series: VIX/VVIX/MOVE, credit OAS, term structure, VRP.

    Reads ``vix_data``. Returns the recent series (oldest first) plus a summary of
    the latest values and the VEGA zone. Descriptor only (rule 4).
    """
    days_c = max(2, min(int(days), 365))
    rows = (
        session.execute(select(VixData).order_by(VixData.date.desc()).limit(days_c)).scalars().all()
    )
    if not rows:
        return {"rows": [], "count": 0, "found": False}
    rows = list(reversed(rows))
    series = [
        {
            "date": _iso_day(r.date),
            "vix": _num(r.vix),
            "vvix": _num(r.vvix),
            "move": _num(r.move),
            "hy_oas": _num(r.hy_oas),
            "ig_oas": _num(r.ig_oas),
            "vix9d": _num(r.vix9d),
            "vix3m": _num(r.vix3m),
            "vix6m": _num(r.vix6m),
            "vrp": _num(r.vrp),
            "vega_zone": r.vega_zone,
        }
        for r in rows
    ]
    # 2026-11-13 data check D7: a row whose VVIX / VIX9D / VIX3M / VIX6M exactly repeat the row
    # before while VIX moved is a stale vendor copy (9/23 = 9/22): blank those fields, flag it.
    keys = ("vvix", "vix9d", "vix3m", "vix6m")
    for a, b in zip(series, series[1:]):
        if (b["vix"] is not None and a["vix"] is not None and b["vix"] != a["vix"]
                and all(b[k] is not None and b[k] == a[k] for k in keys)):
            for k in keys:
                b[k] = None
            b["stale_copy"] = True
    last = rows[-1]
    summary = {
        "vix": _num(last.vix),
        "vvix": _num(last.vvix),
        "term_9d_3m": (
            _num(last.vix9d) - _num(last.vix3m)
            if last.vix9d is not None and last.vix3m is not None
            else None
        ),
        "vega_zone": last.vega_zone,
    }
    stale = [r["date"] for r in series if r.get("stale_copy")]
    out = {"rows": series, "count": len(series), "summary": summary, "found": True}
    if stale:
        out["stale_copy_dates"] = stale
    return out


# ── index_skew_daily ───────────────────────────────────────────────────


def get_index_skew(session: Session, *, days: int = 60) -> dict[str, Any]:
    """Index-level skew, dispersion & VIX-decomposition daily series.

    Reads ``index_skew_daily``: Cboe SKEW, Nations SDEX/TDEX/VOLI (+ proxies),
    SPX 25d RR and percentile, the VIX-options tail-hedging composite, the VIX
    term-structure decomposition descriptors, and the Cboe implied-correlation /
    dispersion family (COR1M/COR3M, VIXEQ, DSPX, VIXEQ-VIX spread + trailing
    percentiles). ``cor_slope`` = COR1M - COR3M (positive = near-term correlation
    stress; low COR1M + wide VIXEQ-VIX = a dispersion / "loaded spring" regime).
    Dispersion describes structure/fragility, not direction. Descriptor only
    (rule 4).
    """
    days_c = max(2, min(int(days), 365))
    rows = (
        session.execute(select(IndexSkewDaily).order_by(IndexSkewDaily.date.desc()).limit(days_c))
        .scalars()
        .all()
    )
    if not rows:
        return {"rows": [], "count": 0, "found": False}
    rows = list(reversed(rows))
    series = [
        {
            "date": _iso_day(r.date),
            "cboe_skew": _num(r.cboe_skew),
            "sdex": _num(r.sdex),
            "sdex_pctile_252d": _num(r.sdex_pctile_252d),
            "spx_rr_25d_30d": _num(r.spx_rr_25d_30d),
            "spx_rr_pctile_252d": _num(r.spx_rr_pctile_252d),
            "spx_skew_ratio_30d": _num(r.spx_skew_ratio_30d),
            "spx_skew_ratio_pctile_252d": _num(r.spx_skew_ratio_pctile_252d),
            "vvix": _num(r.vvix),
            "vix_tail_hedging_score": _num(r.vix_tail_hedging_score),
            "voli": _num(r.voli),
            "tdex": _num(r.tdex),
            "vix_term_9d_30d": _num(r.vix_term_9d_30d),
            "vix_term_3m_30d": _num(r.vix_term_3m_30d),
            "vvix_vix_ratio": _num(r.vvix_vix_ratio),
            # Cboe implied-correlation / dispersion family (migrations 0025/0027).
            "cor1m": _num(r.cor1m),
            "cor1m_pctile_252d": _num(r.cor1m_pctile_252d),
            "cor3m": _num(r.cor3m),
            "cor3m_pctile_252d": _num(r.cor3m_pctile_252d),
            "cor_slope": (
                _num(r.cor1m) - _num(r.cor3m)
                if r.cor1m is not None and r.cor3m is not None
                else None
            ),
            "vixeq": _num(r.vixeq),
            "vixeq_pctile_252d": _num(r.vixeq_pctile_252d),
            "dspx": _num(r.dspx),
            "dspx_pctile_252d": _num(r.dspx_pctile_252d),
            "vixeq_vix_spread": _num(r.vixeq_vix_spread),
        }
        for r in rows
    ]
    return {"rows": series, "count": len(series), "found": True}


# ── iv_tenor_snapshots ─────────────────────────────────────────────────


def get_iv_tenor(
    session: Session,
    *,
    symbols: list[str] | None = None,
    tenor_dte: int | None = None,
    days: int = 90,
) -> dict[str, Any]:
    """Constant-maturity forward IV for index ETFs (QQQ/SPY/SPX).

    Reads ``iv_tenor_snapshots``: ATM IV plus the 15Δ/25Δ call and put wings at
    fixed 30d (1M) / 90d (3M) tenors, interpolated in total-variance space (so the
    series doesn't sawtooth on expiry roll). Adds the derived 25Δ and 15Δ risk
    reversals (``iv_put - iv_call``; positive = the usual equity put-skew bid).

    ``symbols`` filters the roots (default: all stored); ``tenor_dte`` filters to
    one tenor (e.g. 30 or 90). ``rows`` is ordered (symbol, tenor, date asc);
    ``latest`` carries the most recent row per (symbol, tenor). Descriptor only
    (FlashAlpha rule 4) — the index ETFs are excluded from the per-strike chain,
    so this is the only stored skew/term read for them.
    """
    days_c = max(2, min(int(days), 365))
    # Caller-supplied roots only need uppercase + order-preserving dedupe here
    # (the watchlist-default path of _normalise_symbols isn't wanted for this tool).
    syms: list[str] | None = None
    if symbols:
        seen: set[str] = set()
        syms = []
        for s in symbols:
            u = s.strip().upper()
            if u and u not in seen:
                seen.add(u)
                syms.append(u)
    filters = []
    if syms:
        filters.append(IvTenorSnapshot.symbol.in_(syms))
    if tenor_dte is not None:
        filters.append(IvTenorSnapshot.tenor_dte == int(tenor_dte))

    # Window relative to the latest stored row (not wall-clock), so the read is
    # stable regardless of when it's called or whether collection is behind.
    max_ts = session.execute(select(func.max(IvTenorSnapshot.ts)).where(*filters)).scalar()
    if max_ts is None:
        return {"rows": [], "count": 0, "latest": [], "found": False}
    cutoff = max_ts - timedelta(days=days_c)

    stmt = (
        select(IvTenorSnapshot)
        .where(IvTenorSnapshot.ts >= cutoff, *filters)
        .order_by(
            IvTenorSnapshot.symbol.asc(),
            IvTenorSnapshot.tenor_dte.asc(),
            IvTenorSnapshot.ts.asc(),
        )
    )
    rows = session.execute(stmt).scalars().all()
    if not rows:
        return {"rows": [], "count": 0, "latest": [], "found": False}

    def _rr(put: float | None, call: float | None) -> float | None:
        return (put - call) if (put is not None and call is not None) else None

    series: list[dict[str, Any]] = []
    for r in rows:
        series.append(
            {
                "symbol": r.symbol,
                "ts": _iso_day(r.ts),
                "tenor_dte": r.tenor_dte,
                "iv_atm": _num(r.iv_atm),
                "iv_call_25d": _num(r.iv_call_25d),
                "iv_put_25d": _num(r.iv_put_25d),
                "iv_call_15d": _num(r.iv_call_15d),
                "iv_put_15d": _num(r.iv_put_15d),
                "rr_25d": _num(_rr(r.iv_put_25d, r.iv_call_25d)),
                "rr_15d": _num(_rr(r.iv_put_15d, r.iv_call_15d)),
                "spot": _num(r.spot),
                "n_expiries": r.n_expiries,
            }
        )

    # Most recent row per (symbol, tenor) — series is date-ascending, so the last
    # write per key wins.
    latest: dict[str, dict[str, Any]] = {}
    for row in series:
        latest[f"{row['symbol']}:{row['tenor_dte']}"] = row

    return {
        "rows": series,
        "count": len(series),
        "latest": list(latest.values()),
        "found": True,
    }


# ── quotes_daily: realized-vol roll-off projection ─────────────────────


def get_rv_rolloff(
    session: Session,
    *,
    symbol: str = "SPY",
    window: int = 21,
    horizon: int = 10,
    lookback: int | None = None,
) -> dict[str, Any]:
    """Trailing-``window`` realized-vol roll-off projection for one symbol.

    Reads ``quotes_daily`` closes and projects how the trailing-``window``
    realized vol drifts over the next ``horizon`` sessions purely as past
    returns age out of the window (calm / zero-return-tape assumption).
    Surfaces Doc McGraw's "the big down-days age out of the 21-day window ->
    measured RV drifts to a floor -> the floor becomes a launchpad for
    systematic (vol-target / CTA) buying" mechanic. Mechanical accounting,
    descriptor only (rule 4) — not a directional signal.

    ``symbol`` defaults to SPY (a maintained index ETF, ~identical realized vol to
    SPX). SPX itself is not in the daily quotes refresh so its ``quotes_daily``
    closes go stale — pass ``symbol="SPX"`` only once SPX is added to the deployed
    ``WATCHLIST``.
    """
    sym = symbol.strip().upper()
    win = max(2, int(window))
    hz = max(1, int(horizon))
    lb = int(lookback) if lookback else max(win * 3, 90)
    rows = session.execute(
        select(QuoteDaily.date, QuoteDaily.close)
        .where(QuoteDaily.symbol == sym)
        .order_by(QuoteDaily.date.desc())
        .limit(lb)
    ).all()
    if len(rows) < win + 1:
        return {"symbol": sym, "rows": [], "count": 0, "found": False}
    rows = list(reversed(rows))
    closes = pd.Series([float(r.close) for r in rows], dtype=float)
    proj = rv_rolloff_projection(closes, window=win, horizon=hz)

    def _f(v: object) -> float | None:
        if v is None:
            return None
        v = float(v)
        return None if math.isnan(v) else v

    series = [
        {
            "session_offset": int(t.session_offset),
            "projected_rv": _f(t.projected_rv),
            "dropped_return": _f(t.dropped_return),
        }
        for t in proj.itertuples()
    ]
    valid = [s for s in series if s["projected_rv"] is not None]
    floor = min(valid, key=lambda s: s["projected_rv"], default=None)
    drops = [s for s in series if s["dropped_return"] is not None]
    cliff = max(drops, key=lambda s: abs(s["dropped_return"]), default=None)
    rv_now = series[0]["projected_rv"] if series else None
    summary = {
        "symbol": sym,
        "as_of": _iso_day(rows[-1].date),
        "window": win,
        "horizon": hz,
        "rv_now": rv_now,
        "rv_floor": floor["projected_rv"] if floor else None,
        "floor_offset": floor["session_offset"] if floor else None,
        "rv_drift": (floor["projected_rv"] - rv_now if floor and rv_now is not None else None),
        "max_dropoff_return": cliff["dropped_return"] if cliff else None,
        "max_dropoff_offset": cliff["session_offset"] if cliff else None,
        "n_closes": len(rows),
    }
    return {
        "symbol": sym,
        "rows": series,
        "count": len(series),
        "summary": summary,
        "found": True,
    }


# ── vix_options_chain ──────────────────────────────────────────────────


def get_vix_options(session: Session, date: str | None = None) -> dict[str, Any]:
    """Stored EOD VIX-options chain (per expiry/strike/kind) — latest, or one past day.

    Reads ``vix_options_chain`` via the dashboard reader. Returns the raw rows
    plus the call-side OI share — a read on VIX upside (tail-hedge) demand.
    ``date`` (YYYY-MM-DD) reads a past session (2026-11-14: the table keeps
    every day; the tool used to serve only the latest). Expiries with no IV,
    OI or volume on any row (holiday phantoms, e.g. 2026-11-25) are dropped.
    Descriptor only (rule 4).
    """
    as_of = _parse_day(date) if date else None
    if date and as_of is None:
        return {"rows": [], "count": 0, "found": False, "error": f"bad date {date!r}"}
    df = vix_options_today(session, as_of=as_of)
    if df is None or df.empty:
        return {"rows": [], "count": 0, "found": False, "date": date}
    df = _drop_phantom_vix_expiries(df)
    rows: list[dict[str, Any]] = []
    for _, r in df.iterrows():
        rows.append(
            {
                "expiration": _iso_day(r.get("expiration")),
                "strike": _num(r.get("strike")),
                "kind": r.get("opt_kind"),
                "delta": _num(r.get("delta")),
                "iv": _num(r.get("iv")),
                "oi": _num(r.get("oi")),
                "volume": _num(r.get("volume")),
            }
        )
    kind = df["opt_kind"].astype(str).str.lower()
    oi = pd.to_numeric(df["oi"], errors="coerce").fillna(0.0)
    total = float(oi.sum())
    call_oi = float(oi[kind.str.startswith("c")].sum())
    return {
        "rows": rows,
        "count": len(rows),
        "call_oi_share": (call_oi / total) if total > 0 else None,
        "found": True,
        "date": as_of.isoformat() if as_of else None,
    }


def _parse_day(text: str) -> date | None:
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _drop_phantom_vix_expiries(df: pd.DataFrame) -> pd.DataFrame:
    """Same rule as the vix_options job: drop expiries dead on every row."""
    cols = [c for c in ("iv", "oi", "volume") if c in df.columns]
    if not cols or df.empty:
        return df
    vals = df[cols].apply(pd.to_numeric, errors="coerce").fillna(0.0).abs()
    alive = vals.gt(0).any(axis=1).groupby(df["expiration"]).transform("any")
    return df[alive]


# ── live_gex ───────────────────────────────────────────────────────────


def get_live_gex(session: Session, symbol: str) -> dict[str, Any]:
    """Latest intraday per-strike net GEX profile for one ticker.

    Reads ``live_gex`` (near-the-money delta band, refreshed every few minutes in
    RTH, pruned at EOD). Sums signed gamma-OI per strike (calls +, puts -) for the
    newest snapshot — the live gamma map. Descriptor only (rule 4).
    """
    sym = symbol.strip().upper()
    ts = session.execute(
        select(LiveGex.ts).where(LiveGex.symbol == sym).order_by(LiveGex.ts.desc()).limit(1)
    ).scalar_one_or_none()
    if ts is None:
        return {"symbol": sym, "found": False, "by_strike": [], "count": 0}

    rows = session.execute(
        select(LiveGex.strike, LiveGex.cp, LiveGex.gxoi, LiveGex.spot).where(
            LiveGex.symbol == sym, LiveGex.ts == ts
        )
    ).all()
    spot = next((_num(r.spot) for r in rows if r.spot is not None), None)
    by_strike: dict[float, float] = {}
    for r in rows:
        if r.strike is None or r.gxoi is None:
            continue
        sign = 1.0 if str(r.cp).upper().startswith("C") else -1.0
        by_strike[float(r.strike)] = by_strike.get(float(r.strike), 0.0) + sign * float(r.gxoi)
    profile = [{"strike": k, "net_gex": v} for k, v in sorted(by_strike.items())]
    net_total = sum(v for _, v in by_strike.items())
    return {
        "symbol": sym,
        "as_of": _iso_ts(ts),
        "spot": spot,
        "net_gex_total": net_total,
        "by_strike": profile,
        "count": len(profile),
        "found": True,
    }


# ── intraday_flow (0DTE/1DTE) ──────────────────────────────────────────


def get_intraday_flow(session: Session, symbol: str) -> dict[str, Any]:
    """Intraday 0DTE/1DTE volume-weighted exposure build for one ticker.

    Reads ``intraday_flow``: the aggregate cumulative gamma/delta/vanna/charm-vol
    time series (latest session) plus the latest per-strike bars. Focused names
    only (SPX/SPY/QQQ). Descriptor only (rule 4).
    """
    sym = symbol.strip().upper()
    ts, frame = load_latest_intraday_flow(session, sym)
    if ts is None:
        return {"symbol": sym, "found": False, "by_strike": [], "series": []}

    day = pd.Timestamp(ts).date()
    series_df = load_intraday_flow_series(session, sym, day=day)
    series = []
    for _, r in series_df.iterrows():
        series.append(
            {
                "ts": _iso_ts(r.get("ts")),
                "spot": _num(r.get("spot")),
                "gamma_vol": _num(r.get("gamma_vol")),
                "delta_vol": _num(r.get("delta_vol")),
                "vanna_vol": _num(r.get("vanna_vol")),
                "charm_vol": _num(r.get("charm_vol")),
            }
        )
    bs_df = intraday_by_strike(frame)
    by_strike = []
    for _, r in bs_df.iterrows():
        by_strike.append(
            {
                "strike": _num(r.get("strike")),
                "gamma_vol": _num(r.get("gamma_vol")),
                "delta_vol": _num(r.get("delta_vol")),
                "volume": _num(r.get("volume")),
            }
        )
    return {
        "symbol": sym,
        "as_of": _iso_ts(ts),
        "series": series,
        "by_strike": by_strike,
        "count": len(by_strike),
        "found": True,
    }


# ── delta_flow ─────────────────────────────────────────────────────────


def get_delta_flow(session: Session, symbol: str, *, days: int = 5) -> dict[str, Any]:
    """Intraday cumulative call/put delta-notional series for one ticker.

    Reads ``delta_flow``: 5-min snapshots of the running dollar-delta of the day's
    option flow, split call vs put and ALL expiries vs the NEXT expiry. Descriptor
    only (rule 4).
    """
    sym = symbol.strip().upper()
    days_c = max(1, min(int(days), 60))
    # Anchor the window to the latest stored row, not wall-clock, so the most
    # recent session is always returned even if collection paused (e.g. weekend).
    latest = session.execute(
        select(func.max(DeltaFlow.ts)).where(DeltaFlow.symbol == sym)
    ).scalar_one_or_none()
    if latest is None:
        return {"symbol": sym, "found": False, "rows": [], "count": 0}
    cutoff = latest - timedelta(days=days_c)
    rows = (
        session.execute(
            select(DeltaFlow)
            .where(DeltaFlow.symbol == sym, DeltaFlow.ts >= cutoff)
            .order_by(DeltaFlow.ts.asc())
        )
        .scalars()
        .all()
    )
    if not rows:
        return {"symbol": sym, "found": False, "rows": [], "count": 0}
    series = [
        {
            "ts": _iso_ts(r.ts),
            "spot": _num(r.spot),
            "next_expiry": _iso_day(r.next_expiry),
            "call_notional_all": _num(r.call_notional_all),
            "put_notional_all": _num(r.put_notional_all),
            "call_notional_next": _num(r.call_notional_next),
            "put_notional_next": _num(r.put_notional_next),
        }
        for r in rows
    ]
    last = rows[-1]
    net_all = None
    if last.call_notional_all is not None and last.put_notional_all is not None:
        net_all = float(last.call_notional_all) - float(last.put_notional_all)
    summary = {"as_of": _iso_ts(last.ts), "net_notional_all": net_all}
    return {
        "symbol": sym,
        "rows": series,
        "count": len(series),
        "summary": summary,
        "found": True,
    }


# ── research_notes / surface_reports ───────────────────────────────────


def get_research_note(session: Session, symbol: str) -> dict[str, Any]:
    """Latest narrative research note for one ticker (``research_notes``)."""
    sym = symbol.strip().upper()
    row = session.execute(
        select(ResearchNote)
        .where(ResearchNote.symbol == sym)
        .order_by(ResearchNote.as_of.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return {"symbol": sym, "found": False, "note_md": None}
    return {
        "symbol": sym,
        "as_of": _iso_day(row.as_of),
        "note_md": row.note_md,
        "sources": row.sources,
        "model": row.model,
        "found": True,
    }


def get_surface_report(session: Session, symbol: str) -> dict[str, Any]:
    """Latest interpretive vol-surface + flow report for one ticker (``surface_reports``)."""
    sym = symbol.strip().upper()
    row = session.execute(
        select(SurfaceReport)
        .where(SurfaceReport.symbol == sym)
        .order_by(SurfaceReport.as_of.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return {"symbol": sym, "found": False, "report_md": None}
    return {
        "symbol": sym,
        "as_of": _iso_day(row.as_of),
        "report_md": row.report_md,
        "flow_source": row.flow_source,
        "model": row.model,
        "found": True,
    }


# ── watchlist_entries ──────────────────────────────────────────────────


def get_research_watchlist(
    session: Session, *, active_only: bool = True, limit: int = 200
) -> dict[str, Any]:
    """Research-driven watchlist: tickers surfaced from uploaded reports.

    Reads ``watchlist_entries`` (LLM-extracted symbol + rationale + sentiment +
    themes from ingested research). Descriptive context only — never a signal
    (rule 4).
    """
    limit_c = max(1, min(int(limit), 1000))
    stmt = select(WatchlistEntry)
    if active_only:
        stmt = stmt.where(WatchlistEntry.active.is_(True))
    rows = (
        session.execute(stmt.order_by(WatchlistEntry.added_at.desc()).limit(limit_c))
        .scalars()
        .all()
    )
    recs = [
        {
            "symbol": r.symbol,
            "rationale": r.rationale,
            "sentiment": _num(r.sentiment),
            "confidence": _num(r.confidence),
            "themes": r.themes,
            "added_at": _iso_ts(r.added_at),
            "active": r.active,
        }
        for r in rows
    ]
    return {"rows": recs, "count": len(recs), "found": bool(recs)}


# ── tas_daily_flow (accumulation / distribution scorecard) ─────────────


def get_flow_report(
    session: Session,
    *,
    lookback_days: int = 21,
    recent_days: int = 5,
    min_notional: float = 1_000_000.0,
    top: int = 25,
) -> dict[str, Any]:
    """Longitudinal option-flow report off the durable daily roll-up tables.

    Builds three views over ``tas_daily_flow`` + ``tas_daily_contract`` (which
    survive the 30-day raw-print prune): ``trend`` — per-name recent-vs-prior
    accumulation score, net-$delta change and a signed net-buy/sell streak;
    ``contracts`` — per (root, expiry, strike, cp) build over the window; and the
    ``new`` / ``fading`` name lists (freshly on vs dropping off the accumulation
    board). Extends the point-in-time ``get_flow_scorecard`` with the trend/churn
    dimension. Descriptive only (rule 4). Empty until ``tas_daily_rollup`` has
    populated the roll-up tables.
    """
    return build_flow_report(
        session,
        lookback_days=max(2, min(int(lookback_days), 365)),
        recent_days=max(1, int(recent_days)),
        min_notional=float(min_notional),
        top=max(1, min(int(top), 200)),
    )


def get_flow_scorecard(
    session: Session,
    *,
    lookback_days: int = 20,
    min_notional: float = 1_000_000.0,
    min_days: int = 2,
    limit: int = 40,
) -> dict[str, Any]:
    """Multi-day accumulation/distribution scorecard from ``tas_daily_flow``.

    Scores each name over ``lookback_days`` of the durable option-tape roll-up:
    ``accum_score`` in [-100, +100] (positive = persistent net buying =
    accumulation; negative = net selling = distribution), with the supporting
    ratios. Descriptive ranking only — never a signal (rule 4). Empty until the
    ``tas_daily_rollup`` job has populated the roll-up table.
    """
    days_c = max(1, min(int(lookback_days), 365))
    limit_c = max(1, min(int(limit), 500))
    board = build_scorecard(
        session,
        lookback_days=days_c,
        min_notional=float(min_notional),
        min_days=max(1, int(min_days)),
    )
    if board.empty:
        return {"rows": [], "count": 0, "lookback_days": days_c, "found": False}

    recs = [
        {
            "root": r["root"],
            "accum_score": _num(r["accum_score"]),
            "label": r["label"],
            "days_observed": int(r["days_observed"]),
            "days_net_buy": int(r["days_net_buy"]),
            "days_net_sell": int(r["days_net_sell"]),
            "total_notional": _num(r["total_notional"]),
            "net_dollar_delta": _num(r["net_dollar_delta"]),
            "buy_tilt": _num(r["buy_tilt"]),
            "persistence": _num(r["persistence"]),
        }
        for r in board.head(limit_c).to_dict("records")
    ]
    n_accum = int((board["label"] == "accumulation").sum())
    n_distrib = int((board["label"] == "distribution").sum())
    return {
        "rows": recs,
        "count": len(recs),
        "lookback_days": days_c,
        "n_accumulation": n_accum,
        "n_distribution": n_distrib,
        "found": True,
    }


# ── signals ────────────────────────────────────────────────────────────


def get_signals(
    session: Session, symbol: str | None = None, *, days: int = 30, limit: int = 100
) -> dict[str, Any]:
    """Recent rows from the ``signals`` table (read-only).

    The only validated alerts in the system (written exclusively by
    ``strategies/*`` per rule 4). This tool just reads them back — it never
    writes. ``symbol`` filters to one root; ``days`` bounds the lookback.
    """
    days_c = max(1, min(int(days), 365))
    limit_c = max(1, min(int(limit), 500))
    sym = symbol.strip().upper() if symbol else None
    # Anchor to the latest stored signal so the window doesn't depend on wall-clock.
    max_stmt = select(func.max(Signal.ts))
    if sym:
        max_stmt = max_stmt.where(Signal.symbol == sym)
    latest = session.execute(max_stmt).scalar_one_or_none()
    if latest is None:
        return {"symbol": sym, "rows": [], "count": 0, "found": False}
    cutoff = latest - timedelta(days=days_c)
    stmt = select(Signal).where(Signal.ts >= cutoff)
    if sym:
        stmt = stmt.where(Signal.symbol == sym)
    rows = session.execute(stmt.order_by(Signal.ts.desc()).limit(limit_c)).scalars().all()
    recs = [
        {
            "ts": _iso_ts(r.ts),
            "symbol": r.symbol,
            "signal_type": r.signal_type,
            "confidence": _num(r.confidence),
            "payload": r.payload,
        }
        for r in rows
    ]
    return {
        "symbol": sym,
        "rows": recs,
        "count": len(recs),
        "found": bool(recs),
    }


def get_vol_surface_cm(
    session: Session,
    *,
    symbol: str = "SPX",
    compare_sessions: int = 5,
) -> dict[str, Any]:
    """Constant-maturity delta-vol surface — today + a prior compare date.

    Reads ``vol_surface_cm`` (the full smile at fixed forward rungs). Returns the
    latest banked day plus the day ``compare_sessions`` trading days earlier
    (default 5 ≈ weekly) so the report/read can diff the surface at a FIXED
    horizon. Descriptor only (FlashAlpha rule 4).
    """
    sym = symbol.strip().upper()
    max_ts = session.execute(
        select(func.max(VolSurfaceCM.ts)).where(VolSurfaceCM.symbol == sym)
    ).scalar()
    if max_ts is None:
        return {"symbol": sym, "found": False, "rows_now": [], "rows_prior": []}

    dates = session.execute(
        select(VolSurfaceCM.ts)
        .where(VolSurfaceCM.symbol == sym, VolSurfaceCM.ts <= max_ts)
        .distinct()
        .order_by(VolSurfaceCM.ts.desc())
    ).scalars().all()
    prior_ts = None
    if len(dates) > compare_sessions:
        prior_ts = dates[compare_sessions]
    elif len(dates) > 1:
        prior_ts = dates[-1]

    def _rows(ts) -> list[dict[str, Any]]:
        rows = session.execute(
            select(VolSurfaceCM)
            .where(VolSurfaceCM.symbol == sym, VolSurfaceCM.ts == ts)
            .order_by(VolSurfaceCM.dte.asc(), VolSurfaceCM.delta.asc())
        ).scalars().all()
        return [
            {
                "ts": _iso_day(r.ts),
                "dte": r.dte,
                "delta": _num(r.delta),
                "side": r.side,
                "iv": _num(r.iv),
                "spot": _num(r.spot),
                "near_expiry": (_iso_day(r.near_expiry) if r.near_expiry else None),
            }
            for r in rows
        ]

    return {
        "symbol": sym,
        "found": True,
        "ts_now": _iso_day(max_ts),
        "ts_prior": (_iso_day(prior_ts) if prior_ts else None),
        "compare_sessions": compare_sessions,
        "rows_now": _rows(max_ts),
        "rows_prior": (_rows(prior_ts) if prior_ts else []),
    }


def get_squeezemetrics(session: Session, *, days: int = 60, window: int = 252) -> dict[str, Any]:
    """SqueezeMetrics DIX + GEX daily series with trailing-year percentiles.

    Reads ``squeezemetrics_daily`` (their free CSV, 2011→). Returns the recent
    ``days`` rows (oldest first) plus the latest row's percentile of gex and
    dix over the trailing ``window`` sessions and the plain-English gamma lane
    (``low`` ≤30th, ``high`` ≥70th). Read gex by PERCENTILE, not sign (their
    model and our OI book disagree on sign some days). Descriptor only (rule 4).
    """
    from trading_intel.market.squeezemetrics import gex_regime_label, percentile_rank

    days_c = max(2, min(int(days), 2000))
    need = max(days_c, int(window) + 1)
    rows = (
        session.execute(
            select(SqueezeMetricsDaily).order_by(SqueezeMetricsDaily.date.desc()).limit(need)
        )
        .scalars()
        .all()
    )
    if not rows:
        return {"rows": [], "count": 0, "found": False}
    rows = list(reversed(rows))
    last = rows[-1]
    hist = rows[-(int(window) + 1) : -1]
    gex_pct = percentile_rank([r.gex for r in hist], last.gex)
    dix_pct = percentile_rank([r.dix for r in hist], last.dix)
    series = [
        {"date": _iso_day(r.date), "spx_price": _num(r.spx_price), "dix": _num(r.dix), "gex": _num(r.gex)}
        for r in rows[-days_c:]
    ]
    return {
        "rows": series,
        "count": len(series),
        "found": True,
        "latest": {
            "date": _iso_day(last.date),
            "gex": _num(last.gex),
            "gex_pctile": gex_pct,
            "gex_lane": gex_regime_label(gex_pct),
            "dix": _num(last.dix),
            "dix_pctile": dix_pct,
            "window_sessions": len(hist),
        },
        "note": "Their GEX model; use percentile vs trailing year, not sign.",
    }


# ── confluence read-out (reports/confluence/*.json) ───────────────────


def get_confluence(
    session: Session,
    *,
    symbol: str = "SPX",
    day: str | None = None,
    window: float = 25.0,
    out_dir: object = None,
) -> dict[str, Any]:
    """SPX confluence read-out: zones where 3+ of 5 level layers agree.

    Returns the stored ``confluence_YYYYMMDD.json`` for ``day`` (latest when None), or
    computes it on the fly from banked tables when the file is missing or was built with
    a different ``window``. Never writes. Positioning read, not a trade signal (rule 4).
    """
    from pathlib import Path

    from trading_intel.api.confluence import get_confluence as _get

    try:
        d = date.fromisoformat(day) if day else None
    except ValueError:
        return {"found": False, "reason": f"bad date {day!r}; use YYYY-MM-DD"}
    w = max(5.0, min(float(window), 100.0))
    return _get(session, symbol=symbol, day=d, window=w,
                out_dir=Path(out_dir) if out_dir is not None else None)
