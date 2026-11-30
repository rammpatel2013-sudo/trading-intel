"""'Is it SAFE for new buying?' checklist (2026-11-23) - Mithil's daily paper sheet, automated.

Sheet (photo 11/23): four columns TSX / QQQ / SPY / IWM.
  Part 1 "What is the market doing?" (weekly trend):
      13-week average rising - 34-week average rising - 13-week EMA above 34-week EMA -
      weekly MACD histogram above 0 OR rising
  Mood rows (market-wide): VIX above its 8- and 20-day EMA (rising) - NYSE+Nasdaq new lows < 500 -
      spike-bounce in effect - SPX ATR trend model - 12-month SPX return (Antonacci)
  Part 2 "Is it SAFE for new buying?" (all nine must pass, per index):
      weekly MACD histogram rising - daily MACD histogram rising - 8-day EMA above 20-day EMA -
      close above 13-week EMA - close above 50-day average - weekly Elder bar not red -
      daily Elder bar not red - MACD 12/25/5 histogram positive - 13-day Force Index positive
Left off on purpose ([stated] 11/23): DANC model (rules unknown), CNN Fear & Greed (not collected),
AAII (replaced by the Cboe put/call in the bottom checklist), overbought / breadth divergence (no rule set).
SPX ATR model ([stated] 11/23 "agree"): 14-day ATR, line 3 ATRs from price, trails the trend; bull while SPX
closes above it.

Reads banked rows only (equity_bars, vix_data, breadth_snapshots). Pure math below the reader. Descriptor only
(rule 4) - not a trade signal.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from trading_intel.market import bottom_math as bmx

INDEXES = ("TSX", "QQQ", "SPY", "IWM")
ATR_N, ATR_K = 14, 3.0


# ── pure math ────────────────────────────────────────────────────────────────
def sma(v: Sequence[float], n: int) -> list[float | None]:
    return [None if i + 1 < n else sum(v[i + 1 - n:i + 1]) / n for i in range(len(v))]


def macd(v: Sequence[float], fast: int, slow: int, sig: int) -> list[float]:
    """MACD histogram with any settings (bmx.macd is fixed 12/26/9)."""
    f, s = bmx.ema(v, fast), bmx.ema(v, slow)
    line = [a - b for a, b in zip(f, s, strict=True)]
    sg = bmx.ema(line, sig)
    return [a - b for a, b in zip(line, sg, strict=True)]


def force13(close: Sequence[float], vol: Sequence[float | None]) -> float | None:
    """Elder's 13-day Force Index: 13-day EMA of (close - prior close) x volume. None without volume."""
    if len(close) < 15 or any(x is None or x <= 0 for x in vol[-30:]):
        return None
    raw = [(close[i] - close[i - 1]) * float(vol[i]) for i in range(1, len(close))]
    return bmx.ema(raw, 13)[-1]


def atr_trend(high: Sequence[float], low: Sequence[float], close: Sequence[float],
              n: int = ATR_N, k: float = ATR_K) -> dict[str, Any] | None:
    """ATR trailing line. Bull: line = highest (close - k*ATR) since the turn, flips bear on a close below it;
    bear: line = lowest (close + k*ATR), flips bull on a close above it."""
    if len(close) < n + 2:
        return None
    tr = [high[0] - low[0]] + [max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
                               for i in range(1, len(close))]
    atr: list[float] = []
    for i, t in enumerate(tr):
        atr.append(t if i == 0 else (atr[-1] * (n - 1) + t) / n)   # Wilder smoothing
    bull, line, flip = True, close[n] - k * atr[n], n
    for i in range(n + 1, len(close)):
        if bull:
            line = max(line, close[i] - k * atr[i])
            if close[i] < line:
                bull, line, flip = False, close[i] + k * atr[i], i
        else:
            line = min(line, close[i] + k * atr[i])
            if close[i] > line:
                bull, line, flip = True, close[i] - k * atr[i], i
    return {"bull": bull, "line": line, "atr": atr[-1], "since_idx": flip}


def _rising(v: Sequence[float | None]) -> bool | None:
    return None if len(v) < 2 or v[-1] is None or v[-2] is None else v[-1] > v[-2]


def index_checks(dates: Sequence[date], close: Sequence[float], vol: Sequence[float | None]) -> dict[str, Any]:
    """Every per-index row of the sheet from daily closes (oldest first). None = not enough data."""
    out: dict[str, Any] = {"as_of": dates[-1].isoformat() if dates else None,
                           "close": close[-1] if close else None}
    wk = bmx.weekly(list(zip(dates, close, strict=True)))
    ok_w, ok_d = len(wk) >= 40, len(close) >= 60
    w13, w34 = (sma(wk, 13), sma(wk, 34)) if ok_w else ([], [])
    we13, we34 = (bmx.ema(wk, 13), bmx.ema(wk, 34)) if ok_w else ([], [])
    wh = bmx.macd(wk)[2] if ok_w else []
    dh = bmx.macd(close)[2] if ok_d else []
    d8, d20 = (bmx.ema(close, 8), bmx.ema(close, 20)) if ok_d else ([], [])
    d50 = sma(close, 50) if ok_d else []
    h5 = macd(close, 12, 25, 5) if ok_d else []
    we, de = bmx.elder(wk), bmx.elder(close)
    fi = force13(close, vol)
    out["trend"] = {
        "sma13w_rising": _rising(w13),
        "sma34w_rising": _rising(w34),
        "ema13w_above_34w": (we13[-1] > we34[-1]) if ok_w else None,
        "wk_macd_pos_or_rising": ((wh[-1] > 0) or (wh[-1] > wh[-2])) if ok_w else None,
    }
    out["safe"] = {
        "wk_macd_rising": _rising(wh) if ok_w else None,
        "day_macd_rising": _rising(dh) if ok_d else None,
        "ema8_above_20": (d8[-1] > d20[-1]) if ok_d else None,
        "above_13w_ema": (close[-1] > we13[-1]) if ok_w else None,
        "above_50d": (close[-1] > d50[-1]) if ok_d and d50[-1] is not None else None,
        "elder_week_not_red": None if we is None else we != "red",
        "elder_day_not_red": None if de is None else de != "red",
        "macd_12_25_5_pos": (h5[-1] > 0) if ok_d else None,
        "force13_pos": None if fi is None else fi > 0,
    }
    out["elder_week"], out["elder_day"] = we, de
    vals = list(out["safe"].values())
    out["passed"] = sum(v is True for v in vals)
    out["checked"] = sum(v is not None for v in vals)
    out["safe_now"] = out["checked"] == len(vals) and out["passed"] == len(vals)
    return out


TREND_ROWS = (
    ("sma13w_rising", "13-week average rising"),
    ("sma34w_rising", "34-week average rising"),
    ("ema13w_above_34w", "13-week EMA above 34-week EMA"),
    ("wk_macd_pos_or_rising", "Weekly MACD bar above 0 or rising"),
)
SAFE_ROWS = (
    ("wk_macd_rising", "Weekly MACD bar rising"),
    ("day_macd_rising", "Daily MACD bar rising"),
    ("ema8_above_20", "8-day EMA above 20-day EMA"),
    ("above_13w_ema", "Price above 13-week EMA"),
    ("above_50d", "Price above 50-day average"),
    ("elder_week_not_red", "Weekly Elder bar not red"),
    ("elder_day_not_red", "Daily Elder bar not red"),
    ("macd_12_25_5_pos", "MACD 12/25/5 positive"),
    ("force13_pos", "13-day Force Index positive"),
)


# ── reader ───────────────────────────────────────────────────────────────────
def read(session: Any, day: date | None = None, *, n: int = 500) -> dict[str, Any]:
    """The whole sheet for ``day`` (latest bar on or before it)."""
    from sqlalchemy import select

    from trading_intel.memory.models import BreadthSnapshot, VixData
    from trading_intel.memory.models_equity import EquityBar
    from trading_intel.market.exchange_breadth import spike_reads

    def bars(sym: str) -> list[Any]:
        q = select(EquityBar).where(EquityBar.symbol == sym)
        if day:
            q = q.where(EquityBar.date <= day)
        rows = session.execute(q.order_by(EquityBar.date.desc()).limit(n)).scalars().all()
        return list(reversed(rows))

    out: dict[str, Any] = {"indexes": {}}
    for sym in INDEXES:
        b = bars(sym)
        if len(b) < 60:
            out["indexes"][sym] = {"missing": True, "bars": len(b)}
            continue
        out["indexes"][sym] = index_checks([x.date for x in b], [float(x.close) for x in b],
                                           [float(x.volume) if x.volume else None for x in b])
    spx = bars("SPX")
    mood: dict[str, Any] = {}
    if len(spx) >= 30:
        c = [float(x.close) for x in spx]
        at = atr_trend([float(x.high or x.close) for x in spx], [float(x.low or x.close) for x in spx], c)
        if at:
            mood["atr"] = {"bull": at["bull"], "line": round(at["line"], 1), "atr": round(at["atr"], 1),
                           "since": spx[at["since_idx"]].date.isoformat(), "spx": c[-1]}
        yr = [x for x in spx if (spx[-1].date - x.date).days >= 365]
        if yr:
            ref = float(yr[-1].close)
            mood["ret12m"] = {"pct": 100 * (c[-1] / ref - 1), "from": yr[-1].date.isoformat()}
    vq = select(VixData).where(VixData.vix.isnot(None))
    if day:
        vq = vq.where(VixData.date <= day)
    vix = list(reversed(session.execute(vq.order_by(VixData.date.desc()).limit(120)).scalars().all()))
    if len(vix) >= 25:
        vc = [float(v.vix) for v in vix]
        e8, e20 = bmx.ema(vc, 8)[-1], bmx.ema(vc, 20)[-1]
        mood["vix"] = {"vix": vc[-1], "ema8": e8, "ema20": e20, "above8": vc[-1] > e8, "above20": vc[-1] > e20,
                       "date": vix[-1].date.isoformat()}
    bq = select(BreadthSnapshot).where(BreadthSnapshot.source == "nyse_nasdaq")
    if day:
        bq = bq.where(BreadthSnapshot.ts <= day)
    xr = list(reversed(session.execute(bq.order_by(BreadthSnapshot.ts.desc()).limit(10)).scalars().all()))
    if xr:
        sp = spike_reads([x.ts for x in xr], [x.new_lows for x in xr], [x.n_constituents for x in xr],
                         {x.date: float(x.close) for x in spx})
        mood["new_lows"] = {"lows": xr[-1].new_lows, "date": xr[-1].ts.isoformat()}
        mood["spike"] = {"day": sp["spike_day"].isoformat() if sp.get("spike_day") else None,
                         "bounce": bool(sp.get("bounce")), "peak": sp.get("peak_lows")}
    out["mood"] = mood
    ready = [v for v in out["indexes"].values() if not v.get("missing")]
    out["n_safe"] = sum(1 for v in ready if v["safe_now"])
    out["as_of"] = max((v["as_of"] for v in ready), default=None)
    return out
