"""Cross-asset vol board - pure maths (2026-12-10).

Mithil 12/10 14:50 sent the Moontower "Cross-Asset Volatility Daily" (8 pages) - "can we create this kind of report?"
-> 14:59 "yes, full build with simulation first". Same questions on OUR data: for ~20 ETFs (US indexes, world, rates,
credit, oil, gold, copper, FX) is 1-month implied vol high or low against its own past year, against what the price
has actually done (realized vol), and against the past year of realized outcomes (the cone)?

Inputs (all from Postgres, read by vol/cross_asset_data.py): daily bars (equity_bars) for realized vol and
correlations, IV30 / IV60 / 25-delta skew history (compass_daily, incl. the skew_history back-fill rows), today's and
last week's full chains (greeks_chain cvforge_bank) for the term curve and the skew-by-delta curve, Cboe indexes
(vix_data: VIX, VIX6M, VVIX, MOVE, VXN, RVX) for the VIX panels and the ✱ cross-checks.
Descriptors only (rule 4) - nothing here writes to ``signals``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from trading_intel.chain_bank import LIVE_MIN_OI, _interp, _lin, const_maturity

TRADING_DAYS = 252
RV_N = 21                 # ~30 calendar days of sessions = the "1-month" realized vol
YEAR = 252
TWO_YEARS = 504
MIN_PCT_OBS = 20          # a percentile needs at least this many past points
MIN_Z_OBS = 60
TENORS = (30, 60, 91, 182, 365)                 # 1M 2M 3M 6M 1Y (days)
TENOR_LABELS = ("1M", "2M", "3M", "6M", "1Y")
DELTAS = (("p10", -0.10), ("p25", -0.25), ("atm", None), ("c25", 0.25), ("c10", 0.10))
DELTA_LABELS = ("10D put", "25D put", "ATM", "25D call", "10D call")
MIN_EXP_OI_SHARE = 0.01  # expiries holding less of the open interest are skipped in the curves
THIN_VOL20 = 5_000        # options traded a day (20-session average) below this = thin market, signals carry less weight
RICH, CHEAP = 75.0, 25.0


@dataclass(frozen=True)
class Asset:
    sym: str
    name: str
    group: str


UNIVERSE: tuple[Asset, ...] = (
    Asset("SPY", "S&P 500", "US"), Asset("IWM", "Russell 2000", "US"), Asset("QQQ", "Nasdaq 100", "US"),
    Asset("FEZ", "Euro Stoxx 50", "World"), Asset("EWG", "Germany", "World"), Asset("EWJ", "Japan", "World"),
    Asset("EFA", "Developed ex-US", "World"), Asset("EEM", "Emerging", "World"), Asset("EWZ", "Brazil", "World"),
    Asset("FXI", "China", "World"),
    Asset("USO", "Oil", "Cross-asset"), Asset("GLD", "Gold", "Cross-asset"), Asset("CPER", "Copper", "Cross-asset"),
    Asset("TLT", "20Y+ Treasuries", "Cross-asset"), Asset("IEF", "7-10Y Treasuries", "Cross-asset"),
    Asset("LQD", "IG credit", "Cross-asset"), Asset("HYG", "High-yield credit", "Cross-asset"),
    Asset("FXE", "Euro", "Cross-asset"), Asset("FXY", "Yen", "Cross-asset"),
)
SYMBOLS = tuple(a.sym for a in UNIVERSE)
NAME = {a.sym: a.name for a in UNIVERSE}
GROUP = {a.sym: a.group for a in UNIVERSE}
GROUPS = ("US", "World", "Cross-asset")
# approximate modified duration -> Treasury ETF price vol to yield vol in basis points (how MOVE is quoted)
DURATION = {"IEF": 7.1, "TLT": 16.3}
# correlation rows read as the yield / USDJPY, not the ETF price (bond ETFs fall when yields rise, FXY falls when
# USDJPY rises) -> sign flipped
FLIP = {"IEF": "10Y yield", "TLT": "30Y yield", "FXY": "USD/JPY"}
CORR_SET = (("SPY", "S&P"), ("IWM", "R2K"), ("EEM", "EM"), ("IEF", "10Y"), ("HYG", "HY"), ("USO", "Oil"),
            ("GLD", "Gold"), ("FXY", "JPY"))
ROLL_PAIRS = (("SPY", "IEF", "S&P vs 10Y yield"), ("SPY", "LQD", "S&P vs IG bonds"), ("IWM", "HYG", "R2K vs HY bonds"),
              ("SPY", "USO", "S&P vs oil"), ("SPY", "GLD", "S&P vs gold"), ("EWJ", "FXY", "Japan vs USD/JPY"))
# ✱ cross-checks: our ETF 1M ATM IV vs the Cboe index on the same market (vix_data column). The Cboe indexes price
# the whole smile, so they sit ABOVE at-the-money IV by the skew (Moontower 12/08: SPX ATM 16.7 vs VIX 22.5) - the
# check passes when ATM minus index is inside (low, high) vol points; it catches a broken chain, not a 1-pt miss.
CROSS = {"SPY": ("vix", "VIX", -7.0, 1.5), "QQQ": ("vxn", "VXN", -7.0, 1.5), "IWM": ("rvx", "RVX", -7.0, 1.5)}


# ── realized vol ───────────────────────────────────────────────────────
def rv_cc(close: Sequence[float], n: int = RV_N) -> float | None:
    """Close-to-close realized vol over the last ``n`` returns, annualized decimal."""
    c = np.asarray(close, float)
    if len(c) < n + 1:
        return None
    r = np.diff(np.log(c[-(n + 1):]))
    r = r[np.isfinite(r)]
    return float(np.std(r, ddof=1) * math.sqrt(TRADING_DAYS)) if len(r) >= n // 2 else None


def rv_yz(o: Sequence[float], h: Sequence[float], lo: Sequence[float], c: Sequence[float],
          n: int = RV_N) -> float | None:
    """Yang-Zhang realized vol (overnight + open-to-close + Rogers-Satchell), annualized decimal, last ``n`` days."""
    o, h, lo, c = (np.asarray(x, float) for x in (o, h, lo, c))
    if len(c) < n + 1 or np.any(~np.isfinite(o[-n:])) or np.any(o[-n:] <= 0):
        return None
    on = np.log(o[-n:] / c[-(n + 1):-1])
    oc = np.log(c[-n:] / o[-n:])
    rs = np.log(h[-n:] / c[-n:]) * np.log(h[-n:] / o[-n:]) + np.log(lo[-n:] / c[-n:]) * np.log(lo[-n:] / o[-n:])
    if not (np.all(np.isfinite(on)) and np.all(np.isfinite(oc)) and np.all(np.isfinite(rs))):
        return None
    k = 0.34 / (1.34 + (n + 1) / (n - 1))
    var = np.var(on, ddof=1) + k * np.var(oc, ddof=1) + (1 - k) * float(np.mean(rs))
    return float(math.sqrt(var * TRADING_DAYS)) if var > 0 else None


def rv_blend(bars: pd.DataFrame, n: int = RV_N) -> float | None:
    """Average of close-to-close and Yang-Zhang over the last ``n`` sessions (either one alone if the other fails)."""
    if bars is None or len(bars) < n + 1:
        return None
    cc = rv_cc(bars["close"].to_numpy(float), n)
    yz = rv_yz(bars["open"].to_numpy(float), bars["high"].to_numpy(float), bars["low"].to_numpy(float),
               bars["close"].to_numpy(float), n)
    got = [v for v in (cc, yz) if v is not None]
    return sum(got) / len(got) if got else None


def rv_series(bars: pd.DataFrame, n: int = RV_N) -> pd.Series:
    """Rolling realized vol (blend) per session, indexed by date - the cone and the IV-vs-RV charts."""
    if bars is None or len(bars) < n + 1:
        return pd.Series(dtype=float)
    b = bars.reset_index(drop=True)
    c = b["close"].astype(float)
    lr = np.log(c / c.shift(1))
    cc = lr.rolling(n).std(ddof=1) * math.sqrt(TRADING_DAYS)
    on = np.log(b["open"].astype(float) / c.shift(1))
    oc = np.log(c / b["open"].astype(float))
    hi, lo, op = b["high"].astype(float), b["low"].astype(float), b["open"].astype(float)
    rs = np.log(hi / c) * np.log(hi / op) + np.log(lo / c) * np.log(lo / op)
    k = 0.34 / (1.34 + (n + 1) / (n - 1))
    var = on.rolling(n).var(ddof=1) + k * oc.rolling(n).var(ddof=1) + (1 - k) * rs.rolling(n).mean()
    yz = np.sqrt(var.clip(lower=0) * TRADING_DAYS).where(var > 0)
    out = pd.concat([cc, yz], axis=1).mean(axis=1, skipna=True)
    out.index = pd.to_datetime(b["date"]).dt.date
    return out.dropna()


# ── ranks ──────────────────────────────────────────────────────────────
def _clean(vals: Sequence[float | None]) -> np.ndarray:
    a = np.asarray([v for v in vals if v is not None], float)
    return a[np.isfinite(a)]


def pct(history: Sequence[float | None], value: float | None, min_obs: int = MIN_PCT_OBS) -> float | None:
    """Where ``value`` sits in ``history``: share at or below it, 0-100. None with too little history."""
    h = _clean(history)
    if value is None or not np.isfinite(value) or len(h) < min_obs:
        return None
    return float((h <= value).mean() * 100)


def zscore(history: Sequence[float | None], value: float | None, min_obs: int = MIN_Z_OBS) -> float | None:
    h = _clean(history)
    if value is None or len(h) < min_obs:
        return None
    sd = float(np.std(h, ddof=1))
    return float((value - h.mean()) / sd) if sd > 0 else None


def cone(rv_hist: Sequence[float | None]) -> dict | None:
    """Past year of 1-month realized vol: low, 25th, median, 75th, high (decimals)."""
    h = _clean(rv_hist)
    if len(h) < MIN_PCT_OBS:
        return None
    lo, p25, med, p75, hi = np.percentile(h, [0, 25, 50, 75, 100])
    return {"lo": float(lo), "p25": float(p25), "med": float(med), "p75": float(p75), "hi": float(hi)}


def signal(iv_pct: float | None, spread_pct: float | None) -> tuple[str, str]:
    """(label, tone) from where IV sits in its year and where IV minus RV sits in its year."""
    if iv_pct is None or spread_pct is None:
        return "", "n"
    if iv_pct >= RICH and spread_pct >= RICH:
        return "Rich", "r"
    if iv_pct <= CHEAP and spread_pct <= CHEAP:
        return "Cheap", "g"
    if iv_pct >= RICH and spread_pct <= CHEAP:
        return "High IV, below RV", "a"
    if iv_pct <= CHEAP and spread_pct >= RICH:
        return "Low IV, above RV", "a"
    return "", "n"


def bp_vol(iv: float | None, sym: str) -> float | None:
    """Treasury ETF price vol (decimal) -> approximate yield vol in basis points a year."""
    d = DURATION.get(sym)
    return iv * 1e4 / d if iv is not None and d else None


# ── chain curves (term + skew by delta) ────────────────────────────────
def atm_paired(g: pd.DataFrame, spot: float) -> float | None:
    """ATM IV of one expiry from put + call PAIRS: the average of the put and the call IV at each strike within 10%
    of the price, interpolated at the price. The vendor's per-contract IV comes from last prices that can be hours
    stale; at one strike that error pushes the put and the call opposite ways, so the pair average cancels most of it
    (12/09 FXI 31.5: put 37.5%, call 14.0%). Falls back to out-of-the-money puts below / calls above the price."""
    near = g[(g["strike"] >= spot * 0.9) & (g["strike"] <= spot * 1.1) & (g["iv"] > 0) & (g["iv"] < 5)]
    if near.empty:
        return None
    pv = near.pivot_table(index="strike", columns="cp", values=["iv", "oi"], aggfunc="mean")
    if ("iv", "C") in pv and ("iv", "P") in pv:
        oi = pv[("oi", "C")].fillna(0) + pv[("oi", "P")].fillna(0)
        pair = ((pv[("iv", "C")] + pv[("iv", "P")]) / 2)[oi >= LIVE_MIN_OI].dropna()
        if len(pair) and pair.index.min() <= spot <= pair.index.max():
            return float(np.interp(spot, pair.index.to_numpy(float), pair.to_numpy(float)))
    otm = near[((near["cp"] == "P") & (near["strike"] <= spot)) | ((near["cp"] == "C") & (near["strike"] >= spot))]
    k = otm.groupby("strike")["iv"].mean()
    return _interp(k.index.to_numpy(float), k.to_numpy(float), spot) if len(k) > 1 else None


def curve(chain: pd.DataFrame, spot: float | None, day: date) -> dict:
    """ATM IV at 1M..1Y (pair-average ATM per expiry, total-variance interpolation as the chain bank) and the 1M
    skew by delta (10D / 25D put, ATM, 25D / 10D call). Expiries holding under 1% of the name's open interest are
    skipped (near-empty weeklies carry the stalest prices). ``chain``: expiry, strike, cp, iv, delta, oi, volume."""
    out: dict = {"term": {}, "skew": {}}
    if chain is None or chain.empty or not spot:
        return out
    c = chain.copy()
    c["oi"] = c["oi"].fillna(0)
    tot = float(c["oi"].sum()) or 1.0
    by_exp = c.groupby("expiry")["oi"].sum()
    keep = set(by_exp[by_exp >= MIN_EXP_OI_SHARE * tot].index)
    c["real"] = (c["oi"] >= LIVE_MIN_OI) | (c["volume"].fillna(0) > 0)
    dtes: list[float] = []
    cols: dict[str, list[float | None]] = {k: [] for k, _ in DELTAS}
    for exp, g in c[c["expiry"].isin(keep)].groupby("expiry"):
        t = (exp - day).days
        if t < 5:
            continue
        gv = g[(g["iv"] > 0) & (g["iv"] < 5) & g["real"]]
        calls, puts = gv[gv["cp"] == "C"], gv[gv["cp"] == "P"]
        dtes.append(float(t))
        for key, d in DELTAS:
            if d is None:
                cols[key].append(atm_paired(g, spot))
            else:
                side = puts if d < 0 else calls
                cols[key].append(_interp(side["delta"].to_numpy(float), side["iv"].to_numpy(float), d)
                                 if len(side) > 1 else None)
    for t in TENORS:
        out["term"][t] = const_maturity(dtes, cols["atm"], t)
    for key, _ in DELTAS:
        out["skew"][key] = const_maturity(dtes, cols[key], 30) if key == "atm" else _lin(dtes, cols[key], 30)
    return out


# ── correlations / beta ────────────────────────────────────────────────
def returns(bars: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Daily log returns, one column per name, rows = sessions where the name traded; FLIP names sign-flipped."""
    cols = {}
    for s, b in bars.items():
        if b is None or b.empty:
            continue
        c = pd.Series(b["close"].astype(float).to_numpy(), index=pd.to_datetime(b["date"]).dt.date)
        r = np.log(c / c.shift(1))
        cols[s] = -r if s in FLIP else r
    return pd.DataFrame(cols).sort_index()


def corr_matrix(rets: pd.DataFrame, syms: Sequence[str], n: int = RV_N) -> list[list[float | None]]:
    tail = rets.dropna(how="all").tail(n)
    out = []
    for a in syms:
        row = []
        for b in syms:
            if a not in tail or b not in tail:
                row.append(None)
                continue
            if a == b:
                row.append(1.0)
                continue
            pair = tail[[a, b]].dropna()
            row.append(float(pair[a].corr(pair[b])) if len(pair) >= n // 2 else None)
        out.append(row)
    return out


def rolling_corr(rets: pd.DataFrame, a: str, b: str, n: int = RV_N) -> pd.Series:
    if a not in rets or b not in rets:
        return pd.Series(dtype=float)
    return rets[a].rolling(n, min_periods=n // 2).corr(rets[b]).dropna()


def spot_vol_beta(vix: pd.Series, spx_close: pd.Series, n: int = 63) -> pd.Series:
    """VIX points per 1% S&P move: rolling slope of the daily VIX change on the daily % move (n sessions)."""
    df = pd.concat([vix.diff(), spx_close.pct_change() * 100], axis=1, keys=["dv", "r"]).dropna()
    cov = df["dv"].rolling(n).cov(df["r"])
    var = df["r"].rolling(n).var()
    return (cov / var).dropna()


def vol_of(series: pd.Series, n: int = RV_N) -> pd.Series:
    """Realized vol of a level series (log changes, annualized, percent) - e.g. realized vol of the VIX."""
    lr = np.log(series.astype(float) / series.astype(float).shift(1))
    return (lr.rolling(n).std(ddof=1) * math.sqrt(TRADING_DAYS) * 100).dropna()
