"""house_chain.py - created 2026-12-22. THE reader of a finished day's option chain for vol work.

Source order (Mithil 12/22: "optiondata for live data ... Convexvalue back up"):
    1. optionsdata.ai   ``od_full:<root>``           every expiry, SPX / SPY / QQQ + the big seven (16:30)
    2. Convex           ``cvx_full`` / ``cvx_full_set`` (SPX / SPY / QQQ), ``convex_eod`` / ``_set`` (stocks, ~19:08)
Only PRICES are read (bid / ask); the vendor's IV and delta are never used. The 08:35 book (``convex_am``) is never
read, and neither is another day's chain: before 12/22 the 17:00-18:45 vol jobs took "the newest chain", which for
stocks was YESTERDAY's (today's is saved ~19:08), and filed it under today. No chain for the day -> None.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, time, timedelta

import pandas as pd
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from trading_intel.greeks import defs as D  # noqa: N812
from trading_intel.memory.models import OiChainEod
from trading_intel.timeutils import session_close
from trading_intel.vol import house_vol as H  # noqa: N812

OWN_OD, OWN_CVX = "own_od", "own_cvx"          # compass_daily.iv_src: our IV, from whose prices
OWN = (OWN_OD, OWN_CVX)
AM_ROOTS = {"SPX", "SPXO", "NDX", "RUT", "VIX"}  # od roots settled at the open
_CACHE: OrderedDict[tuple, tuple] = OrderedDict()
_CACHE_MAX = 1500


def _is_am(symbol: str, source: str) -> bool:
    if source.startswith("od_full:"):
        root = source.split(":", 1)[1]
        return root in AM_ROOTS
    return source.endswith("_set")


def _plain(symbol: str, source: str) -> bool:
    """False for an adjusted root (od_full:B1SPY, a different deliverable). SPX keeps SPX + SPXW + SPXO."""
    if not source.startswith("od_full:"):
        return True
    root = source.split(":", 1)[1]
    return root == symbol or root in {symbol + "W", symbol + "O"}


def closing_rows(session: Session, symbol: str, day: date) -> tuple[list[dict], str | None]:
    """(rows expiry / strike / cp / bid / ask / am, which source) of ``day``'s closing chain; ([], None) if none."""
    c = OiChainEod
    sym = symbol.upper()
    got = session.execute(
        select(c.source, c.expiry, c.strike, c.cp, c.bid_price, c.ask_price).where(
            c.symbol == sym, c.ts >= datetime.combine(day, time.min), c.ts < datetime.combine(day + timedelta(days=1), time.min),
            c.expiry >= day + timedelta(days=H.MIN_DTE), c.expiry <= day + timedelta(days=H.MAX_DTE),
            c.bid_price > 0, c.ask_price > 0,
            or_(c.source.like("od_full:%"), c.source.in_(("cvx_full", "cvx_full_set", "convex_eod", "convex_eod_set"))))
    ).all()
    fam: dict[str, list[dict]] = {}
    for src, e, k, cp, b, a in got:
        if not _plain(sym, src):
            continue
        name = "od" if src.startswith("od_full:") else ("full" if src.startswith("cvx_full") else "eod")
        fam.setdefault(name, []).append({"expiry": e, "strike": float(k), "cp": cp, "bid": b, "ask": a,
                                         "am": _is_am(sym, src)})
    for name, label in (("od", OWN_OD), ("full", OWN_CVX), ("eod", OWN_CVX)):
        if fam.get(name):
            return fam[name], label
    return [], None


def read(session: Session, symbol: str, day: date, curve: D.RateCurve | None = None) -> tuple[list[H.Expiry], str | None]:
    """Every expiry of the day's closing chain, solved. Kept in memory for the jobs that share one evening run."""
    key = (id(session.get_bind()), symbol.upper(), day)
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    rows, src = closing_rows(session, symbol, day)
    if not rows:
        return [], None                                   # not cached: the chain may land later tonight
    curve = curve if curve is not None else rate_curve(session, day)
    out = (H.read_chain(rows, datetime.combine(day, session_close(day)), curve), src)
    _CACHE[key] = out
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return out


def rate_curve(session: Session, day: date) -> D.RateCurve | None:
    """The live rate (D2); None (= zero) when it can't be read - 30-day numbers move by under 0.1 vol point."""
    from sqlalchemy.exc import SQLAlchemyError

    try:
        with session.begin_nested():
            return D.load_rate_curve(session, day)
    except SQLAlchemyError:
        return None


def solved_chain(session: Session, symbol: str, day: date) -> pd.DataFrame | None:
    """The day's closing chain with our IV and delta (for greeks.surface.build_delta_surface), or None."""
    rows = H.solved_rows(read(session, symbol, day)[0])
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["expiration"] = pd.to_datetime(df["expiration"])
    return df


def clear() -> None:
    _CACHE.clear()
