"""Trade grader - market inputs (2026-12-02).

Everything the grader reads, gathered once per symbol into ``MarketInputs``:
  foundational database (read only, nothing written):
    equity_bars    daily OHLCV (owner of daily bars)
    greeks_chain   latest option snapshot for the symbol (chain bank, hourly): IV, last price, quote, OI, spot
    walls / gamma profile / gamma history / skew / earnings via the existing MCP read helpers
  read-time vendor call (not stored, like daytrade_live quotes): FMP 4-hour and 1-hour bars through the
  CVForge passthrough - the database keeps 1-minute bars for only a few sessions, too short for a 4H chart.
Descriptors, not signals (rule 4).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.errors import DataSourceError
from trading_intel.greeks.roots import plain_only
from trading_intel.timeutils import eastern_now

RISK_FREE = 0.037
BAR_COLS = {"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"}


@dataclass
class MarketInputs:
    symbol: str
    asof: datetime
    spot: float
    expiry: date
    cal_days: float
    sessions: int
    chain: pd.DataFrame                 # strike, cp, iv, px, oi (one expiry)
    expiries: list[date]
    daily: pd.DataFrame                 # o h l c v by date
    h4: pd.DataFrame                    # o h l c v by bar start
    h1: pd.DataFrame                    # o h l c v by bar start (volume profile)
    call_wall: float | None = None
    put_wall: float | None = None
    gamma_flip: float | None = None
    gamma_grid: list[float] = field(default_factory=list)
    gamma_vals: list[float] = field(default_factory=list)
    net_gex: float | None = None
    net_gex_pct: float | None = None    # where today's net GEX sits in its own last 120 days, 0..1
    rr25: float | None = None
    rr25_pct: float | None = None       # 252-day percentile of the 25-delta risk reversal
    earnings: date | None = None
    r: float = RISK_FREE
    sources: dict[str, str] = field(default_factory=dict)


# ------------------------------------------------------------------ database reads
def load_daily(session: Session, symbol: str, *, n: int = 400) -> pd.DataFrame:
    rows = session.execute(
        text("SELECT date, open, high, low, close, volume FROM equity_bars WHERE symbol = :s "
             "ORDER BY date DESC LIMIT :n"), {"s": symbol, "n": n}).all()
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"]).rename(columns=BAR_COLS)
    return df.set_index(pd.to_datetime(df.pop("date"))).sort_index().astype(float)


def latest_chain(session: Session, symbol: str) -> tuple[datetime | None, pd.DataFrame]:
    """Every contract of the symbol's latest snapshot (chain bank first, else the Convex EOD rows)."""
    for src in ("cvforge_bank", "convex"):
        ts = session.execute(text("SELECT max(ts) FROM greeks_chain WHERE symbol = :s AND source = :src"),
                             {"s": symbol, "src": src}).scalar()
        if ts is None:
            continue
        rows = session.execute(text(
            "SELECT expiry, strike, cp, iv, px_close, bid, ask, oi, spot, root FROM greeks_chain "
            "WHERE symbol = :s AND source = :src AND ts = :ts"), {"s": symbol, "src": src, "ts": ts}).all()
        if rows:
            # 2026-12-10: plain root only (MOD, not MOD1 - an adjusted contract is a different deliverable)
            df = plain_only(pd.DataFrame(rows, columns=["expiry", "strike", "cp", "iv", "px_close", "bid", "ask", "oi",
                                                        "spot", "root"]), symbol).drop(columns="root")
            df["src"] = src
            return ts, df
    return None, pd.DataFrame()


def leg_price(row: pd.Series) -> tuple[float | None, str]:
    """Best price for one contract: quote mid, else last trade, else none."""
    b, a = row.get("bid"), row.get("ask")
    if pd.notna(b) and pd.notna(a) and a > 0 and a >= b:
        return float((a + b) / 2), "mid"
    if pd.notna(row.get("px_close")) and row["px_close"] > 0:
        return float(row["px_close"]), "last"
    return None, "none"


def pick_expiry(expiries: list[date], today: date, *, lo: int = 21, hi: int = 50, aim: int = 35) -> date:
    """Expiry 21-50 days out closest to 35 (a 2-5 week swing with time to adjust)."""
    ok = [e for e in expiries if lo <= (e - today).days <= hi] or [e for e in expiries if (e - today).days >= 7]
    if not ok:
        raise ValueError("no usable expiry in the chain")
    return min(ok, key=lambda e: abs((e - today).days - aim))


def sessions_between(start: date, end: date) -> int:
    """Trading sessions from the day after ``start`` to ``end`` (weekdays, NYSE holidays removed)."""
    hol = [f"{y}-{md}" for y in (start.year, start.year + 1) for md in
           ("01-01", "01-19", "02-16", "04-03", "05-25", "06-19", "07-03", "09-07", "11-26", "12-25")]
    return max(1, int(np.busday_count(start + timedelta(days=1), end + timedelta(days=1), holidays=hol)))


# ------------------------------------------------------------------ vendor bars (read time, not stored)
def fmp_bars(cv: Any, symbol: str, interval: str, start: date, end: date) -> pd.DataFrame:  # noqa: ANN401
    """FMP historical-chart bars (``4hour`` / ``1hour``) through the CVForge passthrough, oldest first.
    Two tries; a vendor outage returns empty bars so the card still builds from daily/weekly."""
    raw = None
    for attempt in range(2):
        try:
            raw = cv.fmp(f"historical-chart/{interval}", {"symbol": symbol, "from": start.isoformat(),
                                                           "to": end.isoformat()})
            break
        except DataSourceError:
            if attempt == 0:
                time.sleep(2)
    df = pd.DataFrame(raw or [])
    if df.empty:
        return pd.DataFrame(columns=["o", "h", "l", "c", "v"])
    df = df.rename(columns=BAR_COLS)
    df.index = pd.to_datetime(df.pop("date"))
    return df[["o", "h", "l", "c", "v"]].astype(float).sort_index()


# ------------------------------------------------------------------ assembly
def gather(session: Session, cv: Any, symbol: str, *, expiry: date | None = None) -> MarketInputs:  # noqa: ANN401
    """Collect every input for one symbol. ``expiry`` None = auto (21-50 days, closest to 35)."""
    from trading_intel.mcp import em_tools, extra_tools, profile_tool, tools

    sym = symbol.strip().upper()
    now = eastern_now()
    today = now.date()
    ts, chain_all = latest_chain(session, sym)
    if chain_all.empty:
        raise ValueError(f"no option snapshot for {sym} in greeks_chain")
    expiries = sorted({pd.Timestamp(e).date() for e in chain_all["expiry"] if pd.Timestamp(e).date() > today})
    exp = expiry or pick_expiry(expiries, today)
    ch = chain_all[pd.to_datetime(chain_all["expiry"]).dt.date == exp].copy()
    if ch.empty:
        raise ValueError(f"{sym} has no {exp} contracts in the latest snapshot (try one of {expiries[:8]})")
    # the bank can carry two rows per strike/side (one empty); keep the one with data
    ch["_ok"] = ch["iv"].notna().astype(int) + ch["px_close"].notna().astype(int)
    ch = (ch.sort_values(["_ok", "oi"], ascending=False, na_position="last")
            .drop_duplicates(["strike", "cp"]).sort_values(["strike", "cp"]).drop(columns="_ok"))
    ch["px"], ch["px_src"] = zip(*(leg_price(r) for _, r in ch.iterrows()), strict=True)
    spot = float(ch["spot"].dropna().median())

    daily = load_daily(session, sym)
    cv_ok = cv is not None
    h4 = fmp_bars(cv, sym, "4hour", today - timedelta(days=150), today) if cv_ok else pd.DataFrame()
    h1 = fmp_bars(cv, sym, "1hour", today - timedelta(days=75), today) if cv_ok else pd.DataFrame()
    if cv_ok and not h4.empty:
        spot = float(h4["c"].iloc[-1])

    mi = MarketInputs(
        symbol=sym, asof=now, spot=spot, expiry=exp, cal_days=float((exp - today).days),
        sessions=sessions_between(today, exp),
        chain=ch[["strike", "cp", "iv", "px", "px_src", "oi"]].reset_index(drop=True),
        expiries=expiries, daily=daily, h4=h4, h1=h1,
        sources={"chain": f"greeks_chain {chain_all['src'].iloc[0]} @ {ts}", "daily": "equity_bars",
                 "4h/1h": "FMP via CVForge (read time, not stored)" if cv_ok else "unavailable"},
    )
    w = extra_tools.get_walls(session, sym, dte_max=60)
    mi.call_wall, mi.put_wall = w.get("call_wall"), w.get("put_wall")
    prof = profile_tool.get_profile(session, sym, span=0.08, n_points=81, greeks=("gamma",))
    if prof.get("found"):
        g = prof["profiles"]
        mi.gamma_grid, mi.gamma_vals = list(g["spot_ref"]), list(g["gamma"]["all"])
        mi.gamma_flip = g["gamma"].get("flip")
    gh = tools.get_gamma_history(session, sym, days=120)
    series = [r["gex_total"] for r in gh.get("rows", []) if r.get("gex_total") is not None]
    if series:
        mi.net_gex = float(series[-1])
        mi.net_gex_pct = float(np.mean(np.array(series) < series[-1]))
    sk = tools.get_skew_history(session, sym, horizon_dte=30, days=10).get("summary") or {}
    mi.rr25, mi.rr25_pct = sk.get("current_rr_25d"), sk.get("current_pctile_252d")
    ev = em_tools.get_earnings_calendar(session, sym, days=int(mi.cal_days) + 1).get("events") or []
    if ev:
        mi.earnings = pd.Timestamp(ev[0]["date"]).date()
    return mi
