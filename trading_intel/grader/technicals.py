"""Trade grader - price picture (2026-12-02). Pure transforms, no I/O.

Bars in, plain numbers out:
  frame()          OHLC(V) bars -> the same bars plus EMA8, EMA21, SMA50, RSI14, MACD 12/26/9
  bias()           one timeframe's lean, -1 (down) .. +1 (up), from where price sits vs its averages,
                   RSI and the MACD histogram
  blended_bias()   4H 50% + daily 35% + weekly 15% (Mithil's swing weighting, 2026-12-02)
  weekly()         daily bars -> weekly bars (Friday close)
  swing()          the active swing low -> high on the daily chart, its Fibonacci levels and the
                   anchored VWAP from the swing low
  volume_profile() volume by price: point of control (POC), value area (70% of volume), thin-volume
                   pockets
Descriptors, not signals (rule 4).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from trading_intel.market.avwap import wavg
from trading_intel.prices.technicals import ema, rsi, sma

TF_WEIGHTS = {"4h": 0.50, "d": 0.35, "w": 0.15}
FIBS = (0.382, 0.5, 0.618)


def frame(bars: pd.DataFrame) -> pd.DataFrame:
    """Bars (columns o, h, l, c[, v]) plus ema8, ema21, sma50, rsi, macd, sig, hist."""
    out = bars.copy()
    c = out["c"].astype(float)
    out["ema8"] = ema(c, 8)
    out["ema21"] = ema(c, 21)
    out["sma50"] = sma(c, 50)
    out["rsi"] = rsi(c, 14)
    line = ema(c, 12) - ema(c, 26)
    out["macd"] = line
    out["sig"] = line.ewm(span=9, adjust=False).mean()
    out["hist"] = out["macd"] - out["sig"]
    return out


def bias(fr: pd.DataFrame) -> float:
    """Lean of one timeframe, -1..+1: average of five votes on the last bar.

    close vs EMA8, EMA8 vs EMA21, close vs SMA50 (skipped while SMA50 is not ready),
    (RSI - 50) / 25 clipped to -1..1, and the sign of the MACD histogram.
    """
    last = fr.iloc[-1]
    votes = [
        np.sign(last["c"] - last["ema8"]),
        np.sign(last["ema8"] - last["ema21"]),
    ]
    if pd.notna(last.get("sma50")):
        votes.append(np.sign(last["c"] - last["sma50"]))
    if pd.notna(last.get("rsi")):
        votes.append(float(np.clip((last["rsi"] - 50.0) / 25.0, -1.0, 1.0)))
    if pd.notna(last.get("hist")):
        votes.append(np.sign(last["hist"]))
    return float(np.mean(votes)) if votes else 0.0


def blended_bias(by_tf: dict[str, float]) -> float:
    """Weighted lean across timeframes (weights renormalised over the ones present)."""
    w = {k: v for k, v in TF_WEIGHTS.items() if k in by_tf}
    tot = sum(w.values())
    return float(sum(by_tf[k] * v for k, v in w.items()) / tot) if tot else 0.0


def weekly(daily: pd.DataFrame) -> pd.DataFrame:
    """Daily bars indexed by date -> weekly bars ending Friday."""
    d = daily.copy()
    d.index = pd.to_datetime(d.index)
    agg = {"o": "first", "h": "max", "l": "min", "c": "last"}
    if "v" in d.columns:
        agg["v"] = "sum"
    return d.resample("W-FRI").agg(agg).dropna(subset=["c"])


@dataclass(frozen=True)
class Swing:
    low: float
    high: float
    low_date: object
    high_date: object
    fibs: dict[float, float]
    avwap: float | None


def swing(daily: pd.DataFrame, *, high_lookback: int = 30, low_lookback: int = 45) -> Swing:
    """Active swing: highest high of the last ``high_lookback`` sessions and the lowest low in the
    ``low_lookback`` sessions up to it. Fib retracements measured down from the high; anchored VWAP
    (typical price x volume) from the swing low to the last bar."""
    d = daily.dropna(subset=["h", "l", "c"])
    recent = d.iloc[-high_lookback:]
    hi_ix = recent["h"].idxmax()
    pos = d.index.get_loc(hi_ix)
    before = d.iloc[max(0, pos - low_lookback) : pos + 1]
    lo_ix = before["l"].idxmin()
    hi, lo = float(d.at[hi_ix, "h"]), float(d.at[lo_ix, "l"])
    fibs = {f: round(hi - f * (hi - lo), 2) for f in FIBS}
    av = None
    if "v" in d.columns:
        seg = d.loc[lo_ix:]
        v = wavg(zip(seg["h"], seg["l"], seg["c"], seg["v"].fillna(0), strict=True))      # the house VWAP (market/avwap.py)
        av = round(v, 2) if v is not None else None
    return Swing(lo, hi, lo_ix, hi_ix, fibs, av)


@dataclass(frozen=True)
class Profile:
    poc: float
    val: float
    vah: float
    thin: list[float]
    bins: np.ndarray
    vol: np.ndarray


def volume_profile(bars: pd.DataFrame, *, step: float | None = None, area: float = 0.70) -> Profile:
    """Spread each bar's volume evenly over its high-low range in ``step`` price bins.

    POC = busiest bin; value area = the busiest bins holding ``area`` of all volume (VAL..VAH);
    thin = bins inside the value-area span with under 25% of the POC's volume (fast-move pockets).
    """
    b = bars.dropna(subset=["h", "l", "v"])
    lo, hi = float(b["l"].min()), float(b["h"].max())
    if step is None:
        step = max(0.05, round((hi - lo) / 60.0, 2))
    edges = np.arange(np.floor(lo / step) * step, hi + step, step)
    vol = np.zeros(len(edges))
    for hh, ll, v in zip(b["h"].to_numpy(float), b["l"].to_numpy(float), b["v"].to_numpy(float), strict=False):
        ix = np.where((edges >= ll - step) & (edges <= hh))[0]
        if len(ix):
            vol[ix] += v / len(ix)
    poc_i = int(vol.argmax())
    order = np.argsort(vol)[::-1]
    cum = np.cumsum(vol[order]) / max(vol.sum(), 1e-12)
    keep = order[: int(np.searchsorted(cum, area)) + 1]
    val, vah = float(edges[keep].min()), float(edges[keep].max() + step)
    lo_span, hi_span = float(edges[keep].min()), float(edges[keep].max())
    thin_mask = (edges >= lo - step) & (vol < 0.25 * vol[poc_i])
    thin = [round(float(x), 2) for x in edges[thin_mask] if lo_span - 10 * step <= x <= hi_span]
    return Profile(round(float(edges[poc_i] + step / 2), 2), round(val, 2), round(vah, 2), thin, edges, vol)


def realized_vol(close: pd.Series, n: int) -> float | None:
    """Annualised close-to-close realized vol over the last ``n`` sessions."""
    lr = np.log(close.astype(float)).diff().dropna()
    if len(lr) < n:
        return None
    return float(lr.iloc[-n:].std() * np.sqrt(252))


def thin_pocket(profile: Profile) -> tuple[float, float] | None:
    """Widest run of consecutive thin bins (the air pocket), as (low, high)."""
    if not profile.thin:
        return None
    step = float(profile.bins[1] - profile.bins[0]) if len(profile.bins) > 1 else 1.0
    runs, start, prev = [], profile.thin[0], profile.thin[0]
    for x in profile.thin[1:]:
        if x - prev > step * 1.5:
            runs.append((start, prev + step))
            start = x
        prev = x
    runs.append((start, prev + step))
    lo, hi = max(runs, key=lambda r: r[1] - r[0])
    return (round(lo, 2), round(hi, 2))
