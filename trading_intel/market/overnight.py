"""overnight.py - created 2026-11-22 (monday1 #9). The overnight read: prior close -> 09:30 open.

[stated] Mithil 11/19 "overnight high low index value is imp as well as premarket option trade ... this
overnight drift is kind of clearing event"; 11/22 "not planning to trade overnight" -> one summary, no
overnight greek re-pricing. Approved 11/22: SPY / QQQ / IWM only; window = prior close to 09:30, filed to the
NEXT session; shown as one line on the 0DTE card; no new table, no new DSM task.

Owner tables only (DB rule 1), computed on read:
  bars_1m (source cvforge_mas)  extended-hours 1-minute bars, written by scheduler/jobs/overnight_bars.py
  equity_bars                   prior session close
  tas_prints (session gth/pre)  overnight + pre-market SPX/SPXW prints on the session's 0DTE expiry
Descriptor, not a signal (rule 4).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.etf_flows.close_flow import EARLY_CLOSE
from trading_intel.timeutils import is_trading_session

SYMBOLS = ("SPY", "QQQ", "IWM")
SOURCE = "cvforge_mas"
OPEN = time(9, 30)


def prev_session(d: date) -> date:
    p = d - timedelta(days=1)
    while not is_trading_session(p):
        p -= timedelta(days=1)
    return p


def window(d: date) -> tuple[datetime, datetime]:
    """[prior session's close, d 09:30) in naive Eastern. Early closes start the window at 13:00."""
    p = prev_session(d)
    h, m = EARLY_CLOSE.get(p, (16, 0))
    return datetime.combine(p, time(h, m)), datetime.combine(d, OPEN)


def in_window(ts: datetime, d: date) -> bool:
    lo, hi = window(d)
    return lo <= ts < hi


def drift(prior: float | None, bars: list[tuple[float, float, float]]) -> dict[str, Any] | None:
    """bars = [(high, low, close)] in time order -> overnight high / low / last vs the prior close (pure)."""
    if not prior or not bars:
        return None
    hi = max(b[0] for b in bars)
    lo = min(b[1] for b in bars)
    last = bars[-1][2]
    pct = lambda x: round(100 * (x / prior - 1), 2)  # noqa: E731
    return {"prior_close": round(prior, 2), "high": round(hi, 2), "low": round(lo, 2), "last": round(last, 2),
            "drift_pct": pct(last), "high_pct": pct(hi), "low_pct": pct(lo), "bars": len(bars)}


def etf_overnight(session: Session, d: date) -> dict[str, Any]:
    lo, hi = window(d)
    p = prev_session(d)
    out: dict[str, Any] = {}
    for sym in SYMBOLS:
        pr = session.execute(text("SELECT close FROM equity_bars WHERE symbol = :s AND date = :p"),
                             {"s": sym, "p": p}).scalar()
        rows = session.execute(text(
            "SELECT high, low, close FROM bars_1m WHERE symbol = :s AND source = :src AND ts >= :lo AND ts < :hi "
            "AND high IS NOT NULL AND low IS NOT NULL AND close IS NOT NULL ORDER BY ts"),
            {"s": sym, "src": SOURCE, "lo": lo, "hi": hi}).all()
        r = drift(float(pr) if pr is not None else None, [(float(a), float(b), float(c)) for a, b, c in rows])
        if r:
            out[sym] = r
    return out


def tape_overnight(session: Session, d: date) -> dict[str, Any] | None:
    """Overnight (gth) + pre-market SPX/SPXW prints on d's 0DTE expiry: size, call share, bought share."""
    rows = session.execute(text(
        "SELECT session, cp, side, COUNT(*), SUM(size), SUM(notional) FROM tas_prints "
        "WHERE trade_date = :d AND session IN ('gth', 'pre') AND root IN ('SPX', 'SPXW') AND expiry = :d "
        "GROUP BY session, cp, side"), {"d": d}).all()
    if not rows:
        return None
    n = sum(int(r[3]) for r in rows)
    lots = sum(float(r[4] or 0) for r in rows)
    prem = sum(float(r[5] or 0) for r in rows)
    call = sum(float(r[4] or 0) for r in rows if r[1] == "C")
    buy = sum(float(r[4] or 0) for r in rows if r[2] == "buy")
    sell = sum(float(r[4] or 0) for r in rows if r[2] == "sell")
    return {"prints": n, "contracts": int(lots), "premium_musd": round(prem / 1e6, 1),
            "call_pct": round(100 * call / lots, 1) if lots else None,
            "bought_pct": round(100 * buy / (buy + sell), 1) if buy + sell else None,
            "by_session": {s: sum(int(r[3]) for r in rows if r[0] == s) for s in ("gth", "pre")}}


def summary(session: Session, d: date) -> dict[str, Any]:
    lo, hi = window(d)
    return {"session": d.isoformat(), "from": lo.isoformat(timespec="minutes"), "to": hi.isoformat(timespec="minutes"),
            "etfs": etf_overnight(session, d), "tape": tape_overnight(session, d),
            "source": "bars_1m cvforge_mas (extended hours) vs equity_bars prior close; tas_prints gth + pre"}
