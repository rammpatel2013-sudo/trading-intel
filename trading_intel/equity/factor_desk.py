"""Factor desk (2026-12-14, Mithil: "build macro board and leadership board" from two Factor Desk design screenshots).

Two boards, both from end-of-day fund / stock closes we already store (equity_bars). Pure numpy here; the job
(scheduler/jobs/factor_desk.py) loads the bars and writes the page files. Descriptor only (rule 4).

LEADERSHIP - 12 ratios "A / B" (who is winning): ratio = close A / close B.
  1M / 3M / 6M change of the ratio; 20-day momentum = ratio vs 20 sessions ago (%).
  Rotation map (relative-rotation style): x = 100 * ratio / its 21-session average, smoothed with a 5-session EMA
  (above 100 = A leading), y = 100 + 2 x (x now - x five sessions earlier) (above 100 = getting stronger). Quadrants: Leading (x>100, y>100),
  Weakening (x>100, y<100), Lagging (x<100, y<100), Improving (x<100, y>100). Trail = the last 6 weekly points (the page draws the last 4).

MACRO - how much one name moves with each of 12 outside drivers, as fund-based daily returns ("driver up"):
  rates = -IEF · real yields = -TIP · inflation = TIP - IEF · dollar = UUP · oil = USO · credit = IEF - HYG
  (spreads widening) · bank funding = KRE - SPY · growth = CPER - GLD (copper over gold) · recession = XLP - XLY
  (staples over discretionary) · equity beta = SPY · downside beta = SPY on down days only · duration = TLT.
  Sensitivity = 63-session rolling beta: the name's % move for a 1% move of the driver. Range percentile = where
  today's beta sits in its last 126 sessions. 20D change = beta now minus 20 sessions ago.
  Funds stand in for yields / spreads / copper because we hold them daily and on time (FRED lags 1-3 days).
"""

from __future__ import annotations

from typing import Any

import numpy as np

PAIRS: tuple[tuple[str, str, str], ...] = (
    ("RSP", "SPY", "Equal weight"), ("XLG", "RSP", "Mega caps"), ("IWM", "SPY", "Small caps"),
    ("MDY", "SPY", "Mid caps"), ("SPYG", "SPYV", "Growth vs value"), ("SPHB", "SPLV", "Beta vs low vol"),
    ("SPMO", "SPHQ", "Momentum vs quality"), ("XLY", "XLP", "Consumer demand"), ("SMH", "XLK", "Semiconductors"),
    ("XLF", "XLU", "Financials"), ("HYG", "IEF", "Credit appetite"), ("CPER", "GLD", "Copper vs gold"),
)
DRIVERS: tuple[tuple[str, str, str, tuple[tuple[str, float], ...]], ...] = (
    ("10Y", "Interest rates", "rates up = bond fund IEF down", (("IEF", -1.0),)),
    ("REAL", "Real yields", "inflation-protected bond fund TIP down", (("TIP", -1.0),)),
    ("BEI", "Inflation", "TIP beating IEF = inflation expected up", (("TIP", 1.0), ("IEF", -1.0))),
    ("DXY", "US dollar", "dollar fund UUP", (("UUP", 1.0),)),
    ("WTI", "Crude oil", "oil fund USO", (("USO", 1.0),)),
    ("HY", "Credit spreads", "Treasuries beating junk bonds = spreads widening", (("IEF", 1.0), ("HYG", -1.0))),
    ("LIQ", "Bank funding", "regional banks KRE vs SPY", (("KRE", 1.0), ("SPY", -1.0))),
    ("GROW", "Growth", "copper CPER beating gold GLD", (("CPER", 1.0), ("GLD", -1.0))),
    ("REC", "Recession risk", "staples XLP beating discretionary XLY", (("XLP", 1.0), ("XLY", -1.0))),
    ("SPY", "Equity beta", "S&P 500 (SPY)", (("SPY", 1.0),)),
    ("DOWN", "Downside beta", "S&P 500 on its down days only", (("SPY", 1.0),)),
    ("TLT", "Bond duration", "long Treasury fund TLT", (("TLT", 1.0),)),
)
DRIVER_FUNDS = sorted({s for *_, legs in DRIVERS for s, _ in legs})
PAIR_FUNDS = sorted({x for a, b, _ in PAIRS for x in (a, b)})
WIN = 63
RANGE = 126
CHG = 20


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def _arr(a: np.ndarray, nd: int = 4) -> list:
    return [_r(v, nd) for v in a]


def align(closes: dict[str, dict[str, float]], syms: list[str]) -> tuple[list[str], np.ndarray]:
    """closes = {sym: {iso_day: close}} -> (days, matrix days x syms); days = every day SPY (or the first sym) has."""
    base = closes.get("SPY") or closes.get(syms[0]) or {}
    days = sorted(base)
    m = np.full((len(days), len(syms)), np.nan)
    for j, s in enumerate(syms):
        c = closes.get(s) or {}
        m[:, j] = [c.get(d, np.nan) for d in days]
    return days, m


# ------------------------------------------------------------------ leadership
def leadership(closes: dict[str, dict[str, float]], keep: int = 130,
               pairs: tuple[tuple[str, str, str], ...] = PAIRS) -> dict[str, Any]:
    funds = sorted({x for a, b, _ in pairs for x in (a, b)})
    days, M = align(closes, funds)
    ix = {s: j for j, s in enumerate(funds)}
    out = []
    for a, b, name in pairs:
        ra = M[:, ix[a]] / M[:, ix[b]]
        ok = np.isfinite(ra)
        if ok.sum() < 30:
            out.append({"a": a, "b": b, "name": name, "found": False})
            continue
        r = ra.copy()
        last = int(np.where(ok)[0][-1])

        def chg(n: int, r: np.ndarray = r, last: int = last) -> float | None:
            j = last - n
            return _r(100.0 * (r[last] / r[j] - 1.0), 2) if j >= 0 and np.isfinite(r[j]) else None

        sma = np.full_like(r, np.nan)
        for t in range(20, len(r)):
            w = r[t - 20: t + 1]
            if np.isfinite(w).all():
                sma[t] = w.mean()
        x0 = 100.0 * r / sma
        x = np.full_like(r, np.nan)   # smoothed (5-session EMA) so the map shows the drift, not day-to-day noise
        e = np.nan
        for t in range(len(x0)):
            if np.isfinite(x0[t]):
                e = x0[t] if not np.isfinite(e) else e + (2 / 6) * (x0[t] - e)
                x[t] = e
        y = np.full_like(r, np.nan)
        y[5:] = 100.0 + 2.0 * (x[5:] - x[:-5])   # change of the strength over 5 sessions (x2 so both axes read alike), 100 = flat
        trail = [[_r(x[t], 2), _r(y[t], 2), days[t]] for t in range(last - 25, last + 1, 5) if t >= 0]
        out.append({"a": a, "b": b, "name": name, "found": True, "last": _r(r[last], 5), "asof": days[last],
                    "c1m": chg(21), "c3m": chg(63), "c6m": chg(126), "m20": chg(20),
                    "first": days[int(np.where(ok)[0][0])], "trail": trail,
                    "ratio": _arr(r[-keep:], 5)})
    return {"days": days[-keep:], "pairs": out,
            "rule": "ratio = A / B; momentum = change vs 20 sessions ago; map x = ratio vs its 21-day average, "
                    "y = x vs 5 sessions earlier"}


# ------------------------------------------------------------------ macro
def driver_returns(closes: dict[str, dict[str, float]]) -> tuple[list[str], np.ndarray]:
    """Daily 'driver up' returns, days x 12 (fractions)."""
    days, M = align(closes, DRIVER_FUNDS)
    R = np.full_like(M, np.nan)
    R[1:] = M[1:] / M[:-1] - 1.0
    ix = {s: j for j, s in enumerate(DRIVER_FUNDS)}
    D = np.zeros((len(days), len(DRIVERS)))
    for k, (*_, legs) in enumerate(DRIVERS):
        for s, w in legs:
            D[:, k] += w * R[:, ix[s]]
    return days, D


def rolling_beta(y: np.ndarray, x: np.ndarray, win: int = WIN, mask: np.ndarray | None = None) -> np.ndarray:
    """beta_t = cov(y, x) / var(x) over the last ``win`` sessions (rows where mask is False are left out)."""
    n = len(y)
    out = np.full(n, np.nan)
    for t in range(win, n):
        a, b = y[t - win + 1: t + 1], x[t - win + 1: t + 1]
        ok = np.isfinite(a) & np.isfinite(b)
        if mask is not None:
            ok &= mask[t - win + 1: t + 1]
        if ok.sum() < (win // 3 if mask is not None else win * 0.8):
            continue
        aa, bb = a[ok], b[ok]
        v = bb.var()
        if v > 0:
            out[t] = ((aa - aa.mean()) * (bb - bb.mean())).mean() / v
    return out


def macro_one(name_closes: dict[str, float], days: list[str], D: np.ndarray, keep: int = 130) -> dict[str, Any] | None:
    c = np.array([name_closes.get(d, np.nan) for d in days], float)
    if np.isfinite(c).sum() < WIN + 30:
        return None
    r = np.full_like(c, np.nan)
    r[1:] = c[1:] / c[:-1] - 1.0
    rows = []
    for k, (key, title, about, _) in enumerate(DRIVERS):
        mask = D[:, k] < 0 if key == "DOWN" else None
        b = rolling_beta(r, D[:, k], mask=mask)
        ok = np.where(np.isfinite(b))[0]
        if not len(ok):
            continue
        last = int(ok[-1])
        win = b[max(0, last - RANGE + 1): last + 1]
        win = win[np.isfinite(win)]
        pct = 100.0 * float((win <= b[last]).mean()) if len(win) >= 40 else None
        prev = b[last - CHG] if last - CHG >= 0 else np.nan
        rows.append({"k": key, "title": title, "about": about, "last": _r(b[last], 3), "pct": _r(pct, 0),
                     "chg20": _r(b[last] - prev, 3), "beta": _arr(b[-keep:], 3)})
    return {"asof": days[-1], "days": days[-keep:], "drivers": rows}


# ------------------------------------------------------------------ factors (2026-12-14 16:02, Mithil: "one view, pull everything here")
# Style factors = each factor fund vs SPY, same cards as Leadership (ratio up = that style beating the market).
FACTOR_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("SPYV", "SPY", "Value"), ("SPYG", "SPY", "Growth"), ("SPMO", "SPY", "Momentum"), ("SPHQ", "SPY", "Quality"),
    ("SPLV", "SPY", "Low volatility"), ("SPHB", "SPY", "High beta"), ("IWM", "SPY", "Small size"),
    ("RSP", "SPY", "Equal weight"),
)
FACTOR_FUNDS = sorted({x for a, b, _ in FACTOR_PAIRS for x in (a, b)})


def factors(closes: dict[str, dict[str, float]], keep: int = 130) -> dict[str, Any]:
    return leadership(closes, keep=keep, pairs=FACTOR_PAIRS)


# ------------------------------------------------------------------ crowding
# How crowded each fund is, from three things we hold daily, each as a percentile vs its own last year (0-100):
#   run     = 63-session return vs SPY        (a long winning streak draws late money)
#   stretch = % above its 50-day average      (price far from its average)
#   calls   = calls rich: 30-day 25-delta skew low vs its year (compass_daily.skew25; options buyers chasing upside)
# score = the average of what is available; 80+ = crowded, 20 or less = washed out (nobody left to sell).
CROWD_FUNDS: tuple[tuple[str, str], ...] = (
    ("XLK", "Tech"), ("XLF", "Financials"), ("XLE", "Energy"), ("XLV", "Health care"), ("XLI", "Industrials"),
    ("XLY", "Discretionary"), ("XLP", "Staples"), ("XLU", "Utilities"), ("XLB", "Materials"), ("XLRE", "Real estate"),
    ("XLC", "Communication"), ("SMH", "Semiconductors"), ("QQQ", "Nasdaq 100"), ("IWM", "Small caps"),
    ("RSP", "Equal weight"), ("SPHB", "High beta"), ("SPLV", "Low vol"), ("SPMO", "Momentum"), ("SPHQ", "Quality"),
    ("SPYG", "Growth"), ("SPYV", "Value"), ("GLD", "Gold"), ("TLT", "Long bonds"), ("IBIT", "Bitcoin"),
)
CROWDED, WASHED = 80.0, 20.0


def _pct_last(a: np.ndarray, n: int = 252) -> float | None:
    w = a[-n:]
    w = w[np.isfinite(w)]
    if len(w) < 60 or not np.isfinite(a[-1]):
        return None
    return 100.0 * float((w <= a[-1]).mean())


def crowding(closes: dict[str, dict[str, float]], skew: dict[str, dict[str, float]]) -> dict[str, Any]:
    syms = [s for s, _ in CROWD_FUNDS]
    days, M = align(closes, ["SPY", *syms])
    spy = M[:, 0]
    rows = []
    for j, (s, name) in enumerate(CROWD_FUNDS, start=1):
        c = M[:, j]
        if np.isfinite(c).sum() < 120:
            rows.append({"s": s, "name": name, "found": False})
            continue
        rel = np.full_like(c, np.nan)
        rel[63:] = 100.0 * ((c[63:] / c[:-63]) / (spy[63:] / spy[:-63]) - 1.0)
        sma = np.full_like(c, np.nan)
        for t in range(49, len(c)):
            w = c[t - 49: t + 1]
            if np.isfinite(w).all():
                sma[t] = w.mean()
        st = 100.0 * (c / sma - 1.0)
        sk_map = skew.get(s) or {}
        sk = np.array([sk_map.get(d, np.nan) for d in days], float)
        if np.isfinite(sk).sum() >= 60:   # carry the last skew over days without a reading, the rank needs today's value
            last = np.nan
            for t in range(len(sk)):
                last = sk[t] if np.isfinite(sk[t]) else last
                sk[t] = last
        parts = {"run": _pct_last(rel), "stretch": _pct_last(st),
                 "calls": None if np.isfinite(sk).sum() < 60 else _pct_last(-sk)}
        have = [v for v in parts.values() if v is not None]
        score = sum(have) / len(have) if have else None
        tag = None if score is None else "crowded" if score >= CROWDED else "washed out" if score <= WASHED else "normal"
        hist = [None] * len(c)   # the score through time (run + stretch only, the skew history is short)
        for t in range(252, len(c)):
            a, b = rel[: t + 1], st[: t + 1]
            pa, pb = _pct_last(a), _pct_last(b)
            if pa is not None and pb is not None:
                hist[t] = round((pa + pb) / 2, 1)
        rows.append({"s": s, "name": name, "found": True, "score": _r(score, 0), "tag": tag,
                     "parts": {k: _r(v, 0) for k, v in parts.items()}, "rel63": _r(rel[-1], 2),
                     "above50": _r(st[-1], 2), "hist": hist[-130:]})
    return {"asof": days[-1] if days else None, "days": days[-130:], "rows": rows, "crowded": CROWDED, "washed": WASHED,
            "rule": "score = average of three ranks vs the fund's own last year: 63-day return vs SPY, distance above "
                    "its 50-day average, and calls rich (low 25-delta skew); 80+ crowded, 20 or less washed out"}


# ------------------------------------------------------------------ fundamentals
# Per sector, the median company (stocks trading $20M+ a day, from the quarters already reported - available_date):
#   rev_yoy = latest quarter revenue vs the same quarter a year before (%)
#   margin  = operating margin now (%), margin_chg = vs a year before (points)
#   eps_yoy = trailing-4-quarter EPS vs the 4 quarters before (%), up_share = % of companies with that growth > 0
#   pe      = price / trailing EPS (companies with positive EPS only)
def _q_growth(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or not b or b < 0:
        return None
    return 100.0 * (a / b - 1.0)


def company_fund(q: list[dict], price: float | None) -> dict[str, Any] | None:
    """q = this company's quarters (dicts with period_end, revenue, operating_income, eps_diluted), oldest first."""
    if len(q) < 5:
        return None
    last, ya = q[-1], q[-5]
    out: dict[str, Any] = {"rev_yoy": _q_growth(last.get("revenue"), ya.get("revenue"))}
    m = lambda r: (100.0 * r["operating_income"] / r["revenue"]) if r.get("revenue") and r.get("operating_income") is not None else None  # noqa: E731
    out["margin"], m0 = m(last), m(ya)
    out["margin_chg"] = None if out["margin"] is None or m0 is None else out["margin"] - m0
    e = [r.get("eps_diluted") for r in q]
    ttm = sum(e[-4:]) if len(e) >= 4 and all(x is not None for x in e[-4:]) else None
    prev = sum(e[-8:-4]) if len(e) >= 8 and all(x is not None for x in e[-8:-4]) else None
    out["eps_yoy"] = None if ttm is None or prev is None or prev <= 0 else 100.0 * (ttm / prev - 1.0)
    out["pe"] = price / ttm if price and ttm and ttm > 0 else None
    return out


def fundamentals(companies: dict[str, dict[str, Any]], sector_of: dict[str, str]) -> dict[str, Any]:
    by: dict[str, list[dict]] = {}
    for s, c in companies.items():
        sec = sector_of.get(s)
        if sec and c:
            by.setdefault(sec, []).append(c)
    med = lambda v: _r(float(np.median(v)), 1) if v else None  # noqa: E731
    rows = []
    for sec, cs in sorted(by.items()):
        g = lambda k, cs=cs: [c[k] for c in cs if c.get(k) is not None and np.isfinite(c[k])]  # noqa: E731
        eps = g("eps_yoy")
        rows.append({"sector": sec, "n": len(cs), "rev_yoy": med(g("rev_yoy")), "margin": med(g("margin")),
                     "margin_chg": med(g("margin_chg")), "eps_yoy": med(eps),
                     "up_share": _r(100.0 * sum(1 for x in eps if x > 0) / len(eps), 0) if eps else None,
                     "pe": med([x for x in g("pe") if x < 300])})
    return {"rows": rows, "rule": "median company per sector, stocks trading $20M+ a day, quarters already reported"}
