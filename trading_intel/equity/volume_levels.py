"""Volume levels + breadth stretch (2026-11-22, VolumeLeaders / StockCharts A-D ideas on OUR daily bars). Pure numpy.

Descriptor only (rule 4). No new data: everything comes from equity_bars (daily OHLCV, S&P 1500 + the ETFs we keep).
Stored in ONE place: the per-name numbers are compass_daily columns (vp_* / dv_*, written by the Compass build via
compass/enrich.py); the market-level breadth block is part of stagetab.json (stage_breadth job). No table of its own.

Volume levels, per symbol
    profile   each day's volume spread evenly over its high-low range into price bins (window: 63 sessions = 3 months,
              252 = 1 year). POC = the busiest bin. Value area = the busiest bins around the POC holding 70% of volume
              (VAL-VAH). Nodes = up to 4 other local peaks holding >= NODE_SHARE of the volume = price shelves.
    dv rank   today's dollar volume (close x volume) ranked against every day the symbol has in our table
              (1 = biggest) over the bars the caller passes (Compass: ~13 months), not all-time.
              Last comp = the last earlier day with dollar volume at least as big.
    Daily bars cannot see blocks, sweeps or dark prints, and say nothing about buyer vs seller: a big-volume day
    marks a price where a lot changed hands - a zone to watch, not a direction.

Breadth stretch (S&P 1500 members)
    A-D line  running sum of (stocks up - stocks down) each day, members only; weekly = the last session of each week.
    Bands     20-week average +- 2 standard deviations. A weekly close BELOW the lower band = breadth washed out
              (the StockCharts NYSE A-D rule calls it a buy signal); ABOVE the upper band = stretched up (weaker read).
    Divergence  index (SPY) at a 26-week closing high while the A-D line is not (thin rally), or the A-D line at a
              26-week high while SPY is not (broad strength under the surface).
    Track     every past lower / upper band close with SPY 4 / 8 / 13 weeks later (few cases: history starts 2023).
"""

from __future__ import annotations

from datetime import date

import numpy as np

BINS, VA_SHARE, NODE_SHARE, MAX_NODES = 60, 0.70, 0.04, 4
BB_W, BB_K, HI_W = 20, 2.0, 26
FWD_WEEKS = (4, 8, 13)


def profile(high: np.ndarray, low: np.ndarray, close: np.ndarray, vol: np.ndarray, bins: int = BINS) -> dict | None:
    """Volume-at-price from daily bars (1-D arrays for one symbol, oldest first)."""
    ok = np.isfinite(high) & np.isfinite(low) & np.isfinite(vol) & (vol > 0)
    if ok.sum() < 10:
        return None
    h, lo, v = high[ok], low[ok], vol[ok].astype(float)
    pmin, pmax = float(np.min(lo)), float(np.max(h))
    if not pmax > pmin:
        return None
    edges = np.linspace(pmin, pmax, bins + 1)
    w = edges[1] - edges[0]
    hist = np.zeros(bins)
    for hi_, lo_, vv in zip(h, lo, v, strict=True):
        if hi_ <= lo_:
            hist[min(bins - 1, int((lo_ - pmin) / w))] += vv
            continue
        a, b = (lo_ - pmin) / w, (hi_ - pmin) / w          # fractional bin positions
        i0, i1 = int(a), min(bins - 1, int(b))
        for i in range(i0, i1 + 1):
            ov = min(b, i + 1) - max(a, i)
            if ov > 0:
                hist[i] += vv * ov / (b - a)
    tot = hist.sum()
    poc = int(np.argmax(hist))
    lo_i = hi_i = poc
    acc = hist[poc]
    while acc < VA_SHARE * tot and (lo_i > 0 or hi_i < bins - 1):
        down = hist[lo_i - 1] if lo_i > 0 else -1
        up = hist[hi_i + 1] if hi_i < bins - 1 else -1
        if up >= down:
            hi_i += 1
            acc += hist[hi_i]
        else:
            lo_i -= 1
            acc += hist[lo_i]
    mid = (edges[:-1] + edges[1:]) / 2
    peaks = [i for i in range(bins) if i != poc and hist[i] >= NODE_SHARE * tot
             and hist[i] >= (hist[i - 1] if i > 0 else 0) and hist[i] >= (hist[i + 1] if i < bins - 1 else 0)
             and abs(i - poc) > 1]
    peaks = sorted(peaks, key=lambda i: -hist[i])[:MAX_NODES]
    return {"poc": round(float(mid[poc]), 2), "val": round(float(edges[lo_i]), 2),
            "vah": round(float(edges[hi_i + 1]), 2),
            "nodes": [{"px": round(float(mid[i]), 2), "share": round(float(hist[i] / tot), 3)} for i in sorted(peaks)],
            "bars": [round(float(x / tot), 4) for x in hist], "lo": round(pmin, 2), "hi": round(pmax, 2)}


def dv_rank(dates: list[date], close: np.ndarray, vol: np.ndarray) -> dict | None:
    """Rank of the last day's dollar volume among all days (1 = biggest) + the last comparable day."""
    dv = close * vol
    ok = np.isfinite(dv) & (dv > 0)
    if ok.sum() < 20 or not ok[-1]:
        return None
    today = dv[-1]
    hist = dv[ok]
    rank = int((hist > today).sum()) + 1
    prior = np.where(ok[:-1] & (dv[:-1] >= today))[0]
    return {"dv": float(today), "rank": rank, "n": int(ok.sum()), "pct": round(1 - (rank - 1) / ok.sum(), 4),
            "x_avg20": round(float(today / np.nanmean(dv[-21:-1])), 2) if ok[-21:-1].sum() >= 10 else None,
            "last_comp": dates[int(prior[-1])].isoformat() if len(prior) else None}


def levels_for(dates: list[date], high: np.ndarray, low: np.ndarray, close: np.ndarray, vol: np.ndarray) -> dict:
    """Both windows + the dollar-volume rank for one symbol (1-D arrays, oldest first)."""
    last = close[np.isfinite(close)]
    out: dict = {"close": None if not len(last) else round(float(last[-1]), 2)}
    for lab, n in (("m3", 63), ("y1", 252)):
        out[lab] = profile(high[-n:], low[-n:], close[-n:], vol[-n:])
    out["dv"] = dv_rank(dates, close, vol)
    p = out.get("m3")
    if p and out["close"] is not None:
        c = out["close"]
        out["vs_poc"] = round(c / p["poc"] - 1, 4)
        out["where"] = "above value" if c > p["vah"] else "below value" if c < p["val"] else "in value"
    return out


def ad_line(close: np.ndarray, member: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(cumulative A-D, advancers, decliners) per day, members only (date x symbol close)."""
    up = np.zeros(close.shape[0])
    dn = np.zeros(close.shape[0])
    with np.errstate(invalid="ignore"):
        ch = close[1:] - close[:-1]
    m = member[1:] & member[:-1] & np.isfinite(ch)
    up[1:] = ((ch > 0) & m).sum(axis=1)
    dn[1:] = ((ch < 0) & m).sum(axis=1)
    return np.cumsum(up - dn), up, dn


def _week_ends(dates: list[date]) -> list[int]:
    wk = [d.isocalendar()[:2] for d in dates]
    return [i for i in range(len(dates)) if i == len(dates) - 1 or wk[i + 1] != wk[i]]


def breadth_stretch(dates: list[date], close: np.ndarray, member: np.ndarray, spy: np.ndarray | None) -> dict:
    """Weekly A-D line with 20-week bands, today's read, divergence and the past band closes with SPY after."""
    ad, up, dn = ad_line(close, member)
    ends = _week_ends(dates)
    w = ad[ends]
    n = len(w)
    mid = np.full(n, np.nan)
    sd = np.full(n, np.nan)
    for i in range(BB_W - 1, n):
        seg = w[i - BB_W + 1:i + 1]
        mid[i], sd[i] = seg.mean(), seg.std()
    lo_b, hi_b = mid - BB_K * sd, mid + BB_K * sd
    spw = spy[ends] if spy is not None else np.full(n, np.nan)
    events = []
    for i in range(BB_W, n):
        kind = "below" if w[i] < lo_b[i] else "above" if w[i] > hi_b[i] else None
        if kind is None or (events and events[-1]["i"] == i - 1 and events[-1]["kind"] == kind):
            if kind is not None:
                events[-1]["i"] = i                          # same run: keep only its first week, track its end
                events[-1]["weeks"] += 1
            continue
        e = {"i": i, "kind": kind, "date": dates[ends[i]].isoformat(), "weeks": 1, "spy": None, "fwd": {}}
        if np.isfinite(spw[i]):
            e["spy"] = round(float(spw[i]), 2)
            for k in FWD_WEEKS:
                if i + k < n and np.isfinite(spw[i + k]):
                    e["fwd"][str(k)] = round(float(spw[i + k] / spw[i] - 1), 4)
        events.append(e)
    t = n - 1
    read = None
    if t >= BB_W - 1 and np.isfinite(lo_b[t]):
        read = "washed out (below lower band)" if w[t] < lo_b[t] else \
            "stretched up (above upper band)" if w[t] > hi_b[t] else "inside the bands"
    div = None
    if t >= HI_W and spy is not None:
        ad_hi = w[t] >= np.nanmax(w[t - HI_W + 1:t + 1])
        sp_hi = np.isfinite(spw[t]) and spw[t] >= np.nanmax(spw[t - HI_W + 1:t + 1])
        div = "index high, A-D not (thin)" if sp_hi and not ad_hi else \
            "A-D high, index not (broad)" if ad_hi and not sp_hi else None
    keep = min(n, 156)
    r = lambda a: [None if not np.isfinite(x) else round(float(x), 1) for x in a[-keep:]]  # noqa: E731
    return {"asof": dates[-1].isoformat(), "read": read, "divergence": div,
            "ad": round(float(w[t]), 1) if n else None,
            "lower": None if not n or not np.isfinite(lo_b[t]) else round(float(lo_b[t]), 1),
            "upper": None if not n or not np.isfinite(hi_b[t]) else round(float(hi_b[t]), 1),
            "today": {"up": int(up[-1]), "down": int(dn[-1])},
            "weeks": {"dates": [dates[i].isoformat() for i in ends][-keep:], "ad": r(w), "mid": r(mid),
                      "lo": r(lo_b), "hi": r(hi_b), "spy": r(spw)},
            "events": [{k: v for k, v in e.items() if k != "i"} for e in events],
            "start": dates[0].isoformat()}
