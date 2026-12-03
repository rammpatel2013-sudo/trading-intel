"""Stage scan maths (2026-12-02): our own 0-10 stage score, Weinstein stage labels, the stage-change price,
Mansfield RS, and dollar-volume-weighted industry-group price lines. Pure numpy, no DB. Descriptor only (rule 4).

Mithil 12/02 ("i want that kind of scan table view all of this", stageanalysis.net screenshots). Their SATA score
is proprietary; only its bands are public (6-10 strong / Stage 2 zone, 4-5 neutral, 0-3 weak). This is OUR score:
ten checks from Weinstein's book, one point each.

Weekly checks (week close = last session of the ISO week; the current week = "so far"):
    1 close above the 30-week average           6 Mansfield RS above 0 (beating SPY)
    2 30-week average higher than 4 weeks ago   7 Mansfield RS higher than 4 weeks ago
    3 10-week average above the 30-week         8 close at / above the prior 13-week closing high (breakout)
    4 10-week average higher than 2 weeks ago   9 up-week volume > down-week volume over 10 weeks
    5 close above the 40-week average          10 close within 15% of the 52-week high
Daily checks (2026-12-03, calibrated to stageanalysis.net's daily SATA on their 11/30 table: MAE 3.1 -> 1.1 points,
23 names; the slow 21 EMA / 50 / 200-day set missed the bounce): fast and momentum-led -
    1 close above the 20-day                     6 Mansfield RS (63-day) above 0
    2 20-day higher than 5 days ago              7 RS higher than 5 days ago
    3 10-day EMA above the 20-day                8 close at / above the prior 20-day closing high
    4 10-day EMA higher than 2 days ago          9 up-day volume > down-day volume over 20 days
    5 MACD histogram (12/26/9) above 0          10 close within 15% of the 52-week (252-day) high
The weekly score is unchanged (on the matching week it was already +0.5 vs theirs, MAE 0.8).

Stage (weekly, a state machine, so a stage only changes when its trigger fires):
    -> 2  close > prior 13-week closing high AND close > 40-week average AND score >= 6
    -> 4  close < prior 13-week closing low  AND close < 40-week average AND score <= 3
    2 -> 3  score <= 5 and close < 30-week average (topping)      4 -> 1  score >= 4 and close > 30-week (basing)
    first reading: rising 30-week + close above = 2, falling + below = 4, else a base of unknown side ("1/3")
Labels: 2A = first 6 weeks of Stage 2; 2B = late (26+ weeks in Stage 2 or 25%+ above the 30-week); else 2;
"-" when a Stage 2 close is under its 10-week average (pullback). 4A / 4 / 4B the same way down. 1, 3, 1/3.
Stage-change price: Stage 2 / 3 -> the lower of the prior 13-week closing low and the 40-week average (both must
break for Stage 4); Stage 1 / 4 / 1/3 -> the higher of the prior 13-week closing high and the 40-week average.

Group price line: each day's return = members' returns weighted by their prior 20-session dollar volume (a
member = close >= $2 and 50-session average dollar volume >= $2M that day); open / high / low from the same
weights on each member's open / high / low vs its prior close; starts at 100.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from trading_intel.equity.stage_groups import week_ends
from trading_intel.equity.stages import sma

CHECKS_W = ("Close above 30-week", "30-week rising", "10-week above 30-week", "10-week rising",
            "Close above 40-week", "Beating SPY (RS > 0)", "RS rising", "13-week closing high",
            "Up-week volume wins", "Within 15% of 52-week high")
CHECKS_D = ("Close above 20-day", "20-day rising", "10-day EMA above 20-day", "10-day EMA rising",
            "MACD histogram above 0", "Beating SPY (63-day RS > 0)", "RS rising", "20-day closing high",
            "Up-day volume wins", "Within 15% of 52-week high")
MIN_PRICE, MIN_DV = 2.0, 2_000_000.0
LIQ_W, WEIGHT_W = 50, 20
EARLY_WEEKS, LATE_WEEKS, LATE_EXT = 6, 26, 0.25
RET_CLIP = (-0.6, 1.5)


# ---------------------------------------------------------------- helpers
def _df(x: np.ndarray) -> pd.DataFrame:
    return pd.DataFrame(x if x.ndim == 2 else x.reshape(-1, 1))


def _back(df: pd.DataFrame, like: np.ndarray) -> np.ndarray:
    a = df.to_numpy(dtype=float)
    return a if like.ndim == 2 else a[:, 0]


def ema(x: np.ndarray, n: int) -> np.ndarray:
    """EMA down axis 0, NaN-aware (a gap keeps the last value); NaN until n values seen."""
    return _back(_df(x).ewm(span=n, adjust=False, ignore_na=True, min_periods=n).mean(), x)


def lag(x: np.ndarray, k: int) -> np.ndarray:
    out = np.full(x.shape, np.nan)
    if k < x.shape[0]:
        out[k:] = x[:-k]
    return out


def roll(x: np.ndarray, n: int, fn: str, *, prior: bool = False) -> np.ndarray:
    """Rolling max / min / sum over n rows, NaNs skipped (``prior``: the n rows BEFORE this one). NaN until the
    window is full."""
    r = getattr(_df(x).rolling(n, min_periods=1), fn)()
    full = _df(np.ones(x.shape)).rolling(n, min_periods=n).sum().notna()
    r = r.where(full)
    out = _back(r, x)
    return lag(out, 1) if prior else out


def ffill(x: np.ndarray) -> np.ndarray:
    return _back(_df(x).ffill(), x)


def mansfield(close: np.ndarray, bench: np.ndarray, n: int) -> np.ndarray:
    with np.errstate(all="ignore"):
        rs = close / bench.reshape(-1, *([1] * (close.ndim - 1)))
        return (rs / sma(rs, n) - 1) * 100


# ---------------------------------------------------------------- weekly bars
def to_weekly(dates: list[date], o: np.ndarray, h: np.ndarray, lo: np.ndarray, c: np.ndarray,
              v: np.ndarray) -> tuple[list[date], dict[str, np.ndarray]]:
    """Daily (day x sym) -> weekly OHLCV. A week with no close for a name is NaN for it."""
    ends = week_ends(dates)
    starts = [0] + [e + 1 for e in ends[:-1]]
    cnt = np.add.reduceat(np.isfinite(c).astype(int), starts, axis=0)
    has = cnt > 0
    cf = ffill(c)
    wc = np.where(has, cf[ends], np.nan)
    ob = ffill(o[::-1])[::-1]                         # first open at / after each day
    wo = np.where(has, ob[starts], np.nan)
    wo = np.where(np.isfinite(wo), wo, wc)
    wh = np.where(has, np.fmax.reduceat(h, starts, axis=0), np.nan)
    wl = np.where(has, np.fmin.reduceat(lo, starts, axis=0), np.nan)
    wv = np.where(has, np.add.reduceat(np.nan_to_num(v), starts, axis=0), np.nan)
    wh = np.fmax(wh, np.fmax(wo, wc))
    wl = np.fmin(wl, np.fmin(wo, wc))
    return [dates[e] for e in ends], {"o": wo, "h": wh, "l": wl, "c": wc, "v": wv}


# ---------------------------------------------------------------- the score
def score(c: np.ndarray, h: np.ndarray, v: np.ndarray, bench: np.ndarray, *, daily: bool) -> dict[str, np.ndarray]:
    """The ten checks + score (-1 = not enough history) for weekly (daily=False) or daily bars, time x sym."""
    if daily:
        fast, slow, long_, f_lag, s_lag, rs_n, rs_lag, hi_n, vol_n, yr_n = (ema(c, 10), sma(c, 20), sma(c, 50),
                                                                          2, 5, 63, 5, 20, 20, 252)
    else:
        fast, slow, long_, f_lag, s_lag, rs_n, rs_lag, hi_n, vol_n, yr_n = (sma(c, 10), sma(c, 30), sma(c, 40),
                                                                          2, 4, 52, 4, 13, 10, 52)
    mrs = mansfield(c, bench, rs_n)
    prev = lag(c, 1)
    up_v = roll(np.where(c > prev, v, 0.0), vol_n, "sum")
    dn_v = roll(np.where(c < prev, v, 0.0), vol_n, "sum")
    hi_prior = roll(c, hi_n, "max", prior=True)
    yr_hi = roll(np.fmax(h, c), yr_n, "max")
    with np.errstate(invalid="ignore"):
        if daily:                                       # momentum: MACD histogram (12/26/9) above 0
            macd = ema(c, 12) - ema(c, 26)
            hist = macd - ema(macd, 9)
            fifth = np.isfinite(hist) & (hist > 0)
        else:
            fifth = c > long_
        checks = np.stack([
            c > slow, slow > lag(slow, s_lag), fast > slow, fast > lag(fast, f_lag), fifth,
            mrs > 0, mrs > lag(mrs, rs_lag), c >= hi_prior, up_v > dn_v, c >= 0.85 * yr_hi,
        ])
    ok = np.isfinite(c) & np.isfinite(long_) & np.isfinite(mrs) & np.isfinite(lag(mrs, rs_lag))
    sc = np.where(ok, checks.sum(axis=0), -1).astype(np.int16)
    return {"score": sc, "checks": checks & ok, "fast": fast, "slow": slow, "long": long_, "mrs": mrs,
            "hi13": hi_prior, "lo13": roll(c, hi_n, "min", prior=True)}


# ---------------------------------------------------------------- the stage
def stages(c: np.ndarray, w: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Weekly state machine -> stage (0 n/a, 1, 2, 3, 4, 13 = base of unknown side), weeks in stage, label,
    stage-change price. ``w`` = score(..., daily=False)."""
    sc, ma10, ma30, ma40, hi13, lo13 = w["score"], w["fast"], w["slow"], w["long"], w["hi13"], w["lo13"]
    t_n, n = c.shape
    st = np.zeros((t_n, n), dtype=np.int8)
    wk = np.zeros((t_n, n), dtype=np.int16)
    cur = np.zeros(n, dtype=np.int8)
    run = np.zeros(n, dtype=np.int16)
    ma30_up = ma30 > lag(ma30, 4)
    ma30_dn = ma30 < lag(ma30, 4)
    for t in range(t_n):
        valid = sc[t] >= 0
        with np.errstate(invalid="ignore"):
            up = valid & (c[t] > hi13[t]) & (c[t] > ma40[t]) & (sc[t] >= 6)
            dn = valid & (c[t] < lo13[t]) & (c[t] < ma40[t]) & (sc[t] <= 3)
            first = np.where(ma30_up[t] & (c[t] > ma30[t]), 2, np.where(ma30_dn[t] & (c[t] < ma30[t]), 4, 13))
            top = (cur == 2) & (sc[t] <= 5) & (c[t] < ma30[t])
            base = (cur == 4) & (sc[t] >= 4) & (c[t] > ma30[t])
        nxt = np.where(cur == 0, first, cur)
        nxt = np.where(top, 3, nxt)
        nxt = np.where(base, 1, nxt)
        nxt = np.where(up, 2, nxt)
        nxt = np.where(dn, 4, nxt)
        nxt = np.where(valid, nxt, 0).astype(np.int8)
        run = np.where((nxt == cur) & valid, run + 1, np.where(valid, 1, 0)).astype(np.int16)
        cur = nxt
        st[t], wk[t] = cur, run
    with np.errstate(all="ignore"):
        ext = c / ma30 - 1
        lo_lvl = np.fmin(lo13, ma40)
        hi_lvl = np.fmax(hi13, ma40)
    nxt_px = np.where(np.isin(st, (2, 3)), lo_lvl, np.where(np.isin(st, (1, 4, 13)), hi_lvl, np.nan))
    label = np.full((t_n, n), "", dtype=object)
    for code, txt in ((1, "1"), (3, "3"), (13, "1/3")):
        label[st == code] = txt
    with np.errstate(invalid="ignore"):
        s2, s4 = st == 2, st == 4
        late2 = s2 & ((wk >= LATE_WEEKS) | (ext >= LATE_EXT))
        late4 = s4 & ((wk >= LATE_WEEKS) | (ext <= -LATE_EXT))
        early2, early4 = s2 & (wk <= EARLY_WEEKS) & ~late2, s4 & (wk <= EARLY_WEEKS) & ~late4
        label[s2] = "2"
        label[late2] = "2B"
        label[early2] = "2A"
        label[s4] = "4"
        label[late4] = "4B"
        label[early4] = "4A"
        dip = s2 & (c < ma10)
    label[dip] = label[dip] + "-"
    return {"stage": st, "weeks": wk, "label": label, "next": nxt_px}


# ---------------------------------------------------------------- liquidity + group price lines
def liquid(c: np.ndarray, v: np.ndarray) -> np.ndarray:
    """day x sym: close >= $2 and 50-session average dollar volume >= $2M (that day)."""
    dv = np.where(np.isfinite(c) & np.isfinite(v), c * v, np.nan)
    avg = sma(np.where(np.isfinite(dv), dv, 0.0), LIQ_W)
    with np.errstate(invalid="ignore"):
        return np.isfinite(c) & (c >= MIN_PRICE) & (avg >= MIN_DV)


def group_line(o: np.ndarray, h: np.ndarray, lo: np.ndarray, c: np.ndarray, v: np.ndarray,
               member: np.ndarray, min_n: int = 4) -> dict[str, np.ndarray]:
    """One group's daily OHLC + dollar volume (day vectors) from its members' day x sym arrays."""
    t_n = c.shape[0]
    dv = np.where(np.isfinite(c) & np.isfinite(v), c * v, 0.0)
    wgt = lag(sma(dv, WEIGHT_W), 1)
    pc = lag(c, 1)
    with np.errstate(all="ignore"):
        r = np.clip(c / pc - 1, *RET_CLIP)
        ro, rh, rl = o / pc - 1, h / pc - 1, lo / pc - 1
    use = member & lag(member.astype(float), 1).astype(bool) & np.isfinite(r) & np.isfinite(wgt) & (wgt > 0)
    wv = np.where(use, wgt, 0.0)
    tot = wv.sum(axis=1)
    n_used = use.sum(axis=1)

    def wavg(x: np.ndarray) -> np.ndarray:
        xx = np.where(use & np.isfinite(x), x, np.where(use, r, 0.0))   # missing open/high/low -> the close move
        with np.errstate(all="ignore"):
            return (xx * wv).sum(axis=1) / tot

    gr, go, gh, gl = wavg(r), wavg(np.clip(ro, *RET_CLIP)), wavg(np.clip(rh, *RET_CLIP)), wavg(np.clip(rl, *RET_CLIP))
    ok = (n_used >= min_n) & (tot > 0)
    out = {k: np.full(t_n, np.nan) for k in ("o", "h", "l", "c", "v", "n")}
    level = np.nan
    for t in range(t_n):
        if not ok[t]:
            if np.isfinite(level):                     # a thin day: carry the line flat
                out["o"][t] = out["h"][t] = out["l"][t] = out["c"][t] = level
            continue
        base = 100.0 if not np.isfinite(level) else level
        cl = base * (1 + gr[t]) if np.isfinite(level) else 100.0
        op, hi, lw = (base * (1 + go[t]), base * (1 + gh[t]), base * (1 + gl[t])) if np.isfinite(level) else (cl,) * 3
        out["o"][t], out["c"][t] = op, cl
        out["h"][t], out["l"][t] = max(hi, op, cl), min(lw, op, cl)
        level = cl
    out["v"] = np.where(np.isfinite(out["c"]), (dv * member).sum(axis=1), np.nan)
    out["n"] = np.where(np.isfinite(out["c"]), (member & np.isfinite(c)).sum(axis=1), np.nan)
    return out


def pct_rank(x: np.ndarray) -> np.ndarray:
    """0-100 percentile of each finite value among the finite ones (ties share the average)."""
    out = np.full(x.shape, np.nan)
    m = np.isfinite(x)
    if m.sum() == 0:
        return out
    vals = x[m]
    order = vals.argsort().argsort().astype(float)
    # average ranks for ties
    for u in np.unique(vals):
        k = vals == u
        order[k] = order[k].mean()
    out[m] = 100.0 * order / max(1, m.sum() - 1)
    return out


def rate_rank(score_w: np.ndarray, mrs_w: np.ndarray, p6_w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per week (rows) across groups / ETFs (columns): Rating = mean percentile of (weekly score, Mansfield RS,
    share of members scoring 6+); Rank 1 = best rating. Score ties are split by RS. Columns with no score -> NaN."""
    import warnings

    rating = np.full(score_w.shape, np.nan)
    rank = np.full(score_w.shape, np.nan)
    for t in range(score_w.shape[0]):
        scv = score_w[t].astype(float)
        scv[scv < 0] = np.nan
        parts = [pct_rank(scv + np.nan_to_num(mrs_w[t]) / 1000), pct_rank(mrs_w[t]), pct_rank(p6_w[t])]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            rt = np.nanmean(np.vstack(parts), axis=0)
        rt[~np.isfinite(scv)] = np.nan
        rating[t] = rt
        fin = np.isfinite(rt)
        order = np.argsort(-np.where(fin, rt, -1e9))
        rk = np.full(score_w.shape[1], np.nan)
        rk[order[:fin.sum()]] = np.arange(1, fin.sum() + 1)
        rank[t] = rk
    return rating, rank
