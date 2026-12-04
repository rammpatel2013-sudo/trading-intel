"""Weekly RSI + MACD divergence scan (2026-12-03, Mithil: "weekly rsi and MACD divergence scan for equity stock, need to
be liquid n under $50"). Pure numpy, no DB, no vendor - the job (jobs/divergence_scan.py) feeds it daily bars from
equity_bars and writes the cockpit Divergence tab's divergence.json.

Rules (plain words):
- Weekly bars (Mon-Fri; the current week counts as "week so far"). RSI(14, Wilder) and MACD(12/26/9) on weekly closes.
- A swing low / high = a week whose low (high) beats the 2 weeks before it and is not beaten by the 1-2 weeks after it.
- Bullish: the newest swing low (in the last 4 finished weeks) is LOWER than an earlier swing low 4-40 weeks before
  it, but RSI there is HIGHER -> selling pressure is fading. Bearish = the mirror at swing highs. RSI / MACD are read
  at their own low (high) within 1 week either side of each price swing, not only on the swing week itself, and RSI
  must differ by at least RSI_GAP points.
- Grade A: RSI + MACD line + MACD histogram all disagree with price. Grade B: RSI + one of the two MACD measures.
- Trigger: bullish = a weekly close above the high of the newest swing-low week; bearish = a close below the low of
  the newest swing-high week. "confirmed" = already happened; "waiting" = not yet; "late" = price already moved
  more than LATE_PCT away from the swing point (the easy part is gone).
- Skipped: price flat for 26 weeks (range < FLAT_PCT, usually a pending buyout), funds / ETNs (no sector).
Nothing here is a tested edge - it is a setup list (see claude/what-we-know-ledger.md before trading it).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np

RSI_N = 14
LEFT, RIGHT = 2, 2  # swing week must beat LEFT weeks before; RIGHT weeks after (>= 1 needed)
RECENT = 5  # newest swing point within the last RECENT-1 finished weeks
GAP_MIN, GAP_MAX = 4, 40  # weeks between the two swing points
LOOKBACK = 45  # swing points searched in the last LOOKBACK weeks
RSI_GAP = 2.0  # RSI must disagree by at least this many points (37.3 -> 37.6 is noise, not a divergence)
WIN = 1  # momentum is read at its own peak / trough within +-WIN weeks of each price swing (2026-12-04 PFE fix:
#          a one-week price spike that closes lower must not count as "RSI lower" when RSI peaked the week before)
MIN_WEEKS = 70  # MACD needs ~35 weeks to settle + the lookback
LATE_PCT = 25.0
FLAT_PCT = 8.0
CHART_WEEKS = 52

# liquidity filter (the job applies it in SQL; kept here so the page / MCP can print it)
PRICE_MIN, PRICE_MAX = 5.0, 50.0
VOL_MIN = 1_000_000
DVOL_MIN = 20_000_000


def week_end(d: date) -> date:
    """The Friday of d's week (Mon-Fri trading weeks; a Saturday/Sunday bar would map to the next Friday)."""
    return d + timedelta(days=(4 - d.weekday()) % 7)


def weekly(dates: list[date], high: np.ndarray, low: np.ndarray, close: np.ndarray
           ) -> tuple[list[date], np.ndarray, np.ndarray, np.ndarray]:
    """Daily -> weekly (week high = max, low = min, close = last). NaN closes are dropped first."""
    ok = np.isfinite(close)
    wk: list[date] = []
    wh: list[float] = []
    wl: list[float] = []
    wc: list[float] = []
    for d, h, lo, c, good in zip(dates, high, low, close, ok, strict=True):
        if not good:
            continue
        h = c if not np.isfinite(h) else h
        lo = c if not np.isfinite(lo) else lo
        k = week_end(d)
        if wk and wk[-1] == k:
            wh[-1] = max(wh[-1], h)
            wl[-1] = min(wl[-1], lo)
            wc[-1] = c
        else:
            wk.append(k)
            wh.append(h)
            wl.append(lo)
            wc.append(c)
    return wk, np.array(wh, float), np.array(wl, float), np.array(wc, float)


def rsi(close: np.ndarray, n: int = RSI_N) -> np.ndarray:
    """Wilder RSI (alpha 1/n EMA of gains / losses, seeded at the first change like pandas ewm(adjust=False))."""
    out = np.full(len(close), np.nan)
    if len(close) < 2:
        return out
    d = np.diff(close)
    g, lo = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    a = 1.0 / n
    ag, al = g[0], lo[0]
    for i in range(len(d)):
        if i:
            ag = ag + a * (g[i] - ag)
            al = al + a * (lo[i] - al)
        out[i + 1] = 100.0 if al == 0 and ag > 0 else 50.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def ema(x: np.ndarray, span: int) -> np.ndarray:
    a = 2.0 / (span + 1)
    out = np.empty(len(x))
    m = x[0]
    for i, v in enumerate(x):
        m = v if i == 0 else m + a * (v - m)
        out[i] = m
    return out


def macd(close: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """MACD line (12/26 EMA gap) and histogram (line minus its 9 EMA)."""
    line = ema(close, 12) - ema(close, 26)
    return line, line - ema(line, 9)


def _is_pivot(arr: np.ndarray, i: int, low: bool) -> bool:
    left, right = arr[max(0, i - LEFT):i], arr[i + 1:i + 1 + RIGHT]
    if len(left) < LEFT or len(right) < 1:
        return False
    if low:
        return bool(arr[i] < left.min() and arr[i] <= right.min())
    return bool(arr[i] > left.max() and arr[i] >= right.max())


def _ext(x: np.ndarray, i: int, low: bool) -> tuple[float, int]:
    """Lowest (bull) / highest (bear) value of an indicator within +-WIN weeks of week i, and its week index."""
    lo_i, hi_i = max(0, i - WIN), min(len(x), i + WIN + 1)
    seg = x[lo_i:hi_i]
    ok = np.isfinite(seg)
    if not ok.any():
        return float("nan"), i
    k = int(np.nanargmin(seg) if low else np.nanargmax(seg))
    return float(seg[k]), lo_i + k


def find(wh: np.ndarray, wl: np.ndarray, wc: np.ndarray) -> list[dict[str, Any]]:
    """Divergences on one stock's weekly bars (0, 1 or 2 hits: bull and/or bear). Indices refer to the week arrays."""
    n = len(wc)
    if n < MIN_WEEKS:
        return []
    r = rsi(wc)
    m, h = macd(wc)
    hits = []
    for side, arr in (("bull", wl), ("bear", wh)):
        low = side == "bull"
        piv = [i for i in range(max(40, n - LOOKBACK), n - 1) if _is_pivot(arr, i, low)]
        rec = [i for i in piv if i >= n - RECENT]
        if not rec:
            continue
        i2 = rec[-1]
        prior = [i for i in piv if GAP_MIN <= i2 - i <= GAP_MAX]
        if not prior:
            continue
        i1 = min(prior, key=lambda i: arr[i]) if low else max(prior, key=lambda i: arr[i])
        sgn = 1 if low else -1  # bull: indicator higher at the lower price low
        if not (arr[i2] < arr[i1] if low else arr[i2] > arr[i1]):
            continue
        (r1, k1), (r2, k2) = _ext(r, i1, low), _ext(r, i2, low)
        m1, m2 = _ext(m, i1, low)[0], _ext(m, i2, low)[0]
        h1, h2 = _ext(h, i1, low)[0], _ext(h, i2, low)[0]
        rd = sgn * (r2 - r1) >= RSI_GAP
        md = sgn * (m2 - m1) > 0
        hd = sgn * (h2 - h1) > 0
        if not (rd and (md or hd)):
            continue
        trig = float(wh[i2] if low else wl[i2])
        last = float(wc[-1])
        moved = 100.0 * (last / float(arr[i2]) - 1.0)
        confirmed = last > trig if low else last < trig
        late = moved > LATE_PCT if low else moved < -LATE_PCT
        hits.append({
            "side": side, "i1": i1, "i2": i2, "grade": "A" if (md and hd) else "B",
            "line": bool(md), "hist": bool(hd),
            "status": "late" if late else "confirmed" if confirmed else "waiting",
            "px1": float(arr[i1]), "px2": float(arr[i2]), "rsi1": r1, "rsi2": r2, "k1": k1, "k2": k2,
            "rsi_now": float(r[-1]), "macd1": m1, "macd2": m2, "hist1": h1, "hist2": h2, "trigger": trig,
            "to_trigger": 100.0 * (trig / last - 1.0), "moved": moved, "weeks_apart": i2 - i1,
            "weeks_ago": n - 1 - i2,
            "extreme": bool(r[i1] <= 35) if low else bool(r[i1] >= 65),
            "_r": r, "_m": m, "_h": h})
    return hits


def flat(wc: np.ndarray, weeks: int = 26) -> bool:
    """Price pinned (pending buyout etc.): 26-week high/low range under FLAT_PCT."""
    x = wc[-weeks:]
    return bool(len(x) >= weeks and x.min() > 0 and 100.0 * (x.max() / x.min() - 1.0) < FLAT_PCT)


def _r(x: float, nd: int = 2) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def _arr(a: np.ndarray, nd: int = 2) -> list:
    return [_r(v, nd) for v in a]


STATUS_ORDER = {"confirmed": 0, "waiting": 1, "late": 2}


def scan(universe: list[dict[str, Any]], bars: dict[str, tuple[list[date], np.ndarray, np.ndarray, np.ndarray]],
         asof: date) -> dict[str, Any]:
    """universe rows: sym, name, sector, industry, last, avgvol, dvol. bars[sym] = (dates, high, low, close) daily.
    Returns the divergence.json object."""
    rows: list[dict[str, Any]] = []
    skipped = {"no_sector": 0, "flat": 0, "short": 0}
    for u in universe:
        sym = u["sym"]
        if not u.get("sector"):
            skipped["no_sector"] += 1
            continue
        b = bars.get(sym)
        if not b:
            skipped["short"] += 1
            continue
        wk, wh, wl, wc = weekly(*b)
        if len(wc) < MIN_WEEKS:
            skipped["short"] += 1
            continue
        if flat(wc):
            skipped["flat"] += 1
            continue
        for hit in find(wh, wl, wc):
            n = len(wc)
            s0 = max(0, n - CHART_WEEKS)
            r, m, h = hit.pop("_r"), hit.pop("_m"), hit.pop("_h")
            row = {"sym": sym, "name": u.get("name"), "sector": u.get("sector"), "industry": u.get("industry"),
                   "last": _r(wc[-1]), "dvol": _r((u.get("dvol") or 0) / 1e6, 1), "d1": wk[hit["i1"]].isoformat(),
                   "d2": wk[hit["i2"]].isoformat(), "c1": hit["i1"] - s0, "c2": hit["i2"] - s0,
                   "r1": hit["k1"] - s0, "r2": hit["k2"] - s0}
            for k, v in hit.items():
                if k in ("i1", "i2", "k1", "k2"):
                    continue
                row[k] = _r(v, 3 if k.startswith(("macd", "hist")) else 2) if isinstance(v, float) else v
            row["chart"] = {"w": [d.isoformat() for d in wk[s0:]], "c": _arr(wc[s0:]), "h": _arr(wh[s0:]),
                            "l": _arr(wl[s0:]), "rsi": _arr(r[s0:], 1), "macd": _arr(m[s0:], 3),
                            "hist": _arr(h[s0:], 3)}
            rows.append(row)
    rows.sort(key=lambda x: (x["side"], STATUS_ORDER[x["status"]], x["grade"], -(x["dvol"] or 0)))
    count = {f"{s}_{k}": sum(1 for x in rows if x["side"] == s and x["status"] == k)
             for s in ("bull", "bear") for k in STATUS_ORDER}
    last_week = week_end(asof)
    return {"asof": asof.isoformat(), "week": last_week.isoformat(), "week_partial": asof.weekday() < 4,
            "universe": len(universe), "hits": len(rows), "count": count, "skipped": skipped,
            "filter": {"price_min": PRICE_MIN, "price_max": PRICE_MAX, "avg_volume_min": VOL_MIN,
                       "avg_dollar_volume_min": DVOL_MIN},
            "rules": {"rsi": RSI_N, "macd": "12/26/9", "swing": f"{LEFT} weeks before, {RIGHT} after",
                      "newest_within_weeks": RECENT - 1, "gap_weeks": [GAP_MIN, GAP_MAX], "late_pct": LATE_PCT,
                      "flat_pct": FLAT_PCT},
            "rows": rows}
