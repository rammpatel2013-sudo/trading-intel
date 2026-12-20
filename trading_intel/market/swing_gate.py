# ruff: noqa: E501
"""swing_gate.py - created 2026-12-10. Swing Go/No-Go: five recession checks + the S&P trend -> GO / SMALL / NO.

Mithil 12/10: "update our own data with * mark, verify with cross data check if possible and use prediction to guide
when it's safe to do swing trade. risk of recession is high now."

Rules are FROZEN from the pre-registered back-test of 2026-12-10 (laptop research/swing_gonogo_20261210/PREREG_20261210.md,
project doc claude/swing-gonogo-backtest-20261210.md). S&P 500 1988-2026, 9,736 days, point-in-time with release lags:

    check  rule (1 point each)                                          series
    C1     curve un-inverted: 10y-3m > 0 now AND < 0 at some day in 24 mo T10Y3M
    C2     Sahm rule >= 0.50                                            SAHMREALTIME
    C3     claims 4-week avg >= 1.20 x its 52-week low                  ICSA
    C4     Baa credit spread >= its 52-week low + 0.50                  BAA10Y
    C5     financial conditions tighter than average (NFCI > 0)        NFCI
    T1     S&P above its 200-day average                                SPX (equity_bars)
    D1     (display only, 2026-12-10, NOT tested, NOT scored) DIX <= 40% with the S&P within 2% of its 52-week high
    B1     (added 2026-12-19) equal-weight breadth: RSP and QQEW both above their 200-day average   RSP, QQEW

    regime: 0-1 EXPANSION · 2 LATE CYCLE · 3-5 RECESSION RISK
    GO = T1 up + EXPANSION · NO = T1 down + LATE/RECESSION · SMALL = the rest
    2026-12-19: a GO day with RSP or QQEW under its 200-day becomes SMALL (case SMALL_NARROW). Mithil 12/19 "Ok" after
    the test in project doc claude/coulling-widebar-ewbreadth-test-20261219.md (Anna Coulling's equal-weight check,
    S&P 2008-2026 on our equity_bars): GO + both above = 9.2% chance of a -10% drop within 60 sessions (2,937 days),
    GO + one or both under = 23.1% (320 days); 2008-16 29.0% vs 9.8%, 2017-26 18.3% vs 8.6%. Missing RSP / QQEW
    data never changes the verdict (the row shows NO DATA).

Cross-checks (the ✱ mark): each check is compared with a second number. ✱ = agrees, ⚠ = disagrees, none = no second
number today. ``kind`` says what the second number is: "source" = a different publisher / market price, "math" = the
publisher's own figure vs our calculation.

Pure (no DB, no vendor calls); trading_intel/market/swing_gate_data.py feeds it. Descriptor + history odds (rule 4).
Never re-tune a threshold here without a new pre-registered test.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import mean
from typing import Any

G, A, R, N = "g", "a", "r", "n"

# ---- frozen thresholds (pre-registered 2026-12-10)
CURVE_LOOKBACK_DAYS = 730
SAHM_ON = 0.50
CLAIMS_RATIO_ON = 1.20
BAA_GAP_ON = 0.50
NFCI_ON = 0.0
SMA_DAYS = 200

# ---- cross-check tolerances (set with the build, before the first live read)
CURVE_XC_TOL = 0.35  # pts between 10y-3m (T10Y3M) and 10y-3m bill (DGS10 - DTB3)
SAHM_XC_TOL = 0.15  # our Sahm from revised UNRATE vs FRED real-time Sahm
CLAIMS_XC_TOL = 0.01  # our 4-week average vs FRED IC4WSA (1%)
HY_GAP_ON = 1.00  # ICE HY spread this far above its 52-week low = the same stress as Baa +0.50
HYG_IEF_DD_ON = -3.0  # HYG/IEF this % under its 52-week high = credit stress
EW_SYMS = ("RSP", "QQEW")  # 2026-12-19: average S&P 500 stock, average Nasdaq-100 stock (equal-weight funds)

# max age of the newest observation before a row shows OLD DATA (observation date, not release date)
STALE_DAYS = {"daily": 7, "weekly": 21, "monthly": 70}

# ---- history from the back-test (S&P 500 1988-2026): P(-10% drawdown within 60 sessions), P(-7% within 20),
# median 60-session return, all in %. Frozen with the rules.
HIST = {
    "base": {"label": "All days", "p60": 12.4, "p20": 8.4, "r60": 3.0},
    "GO": {"label": "GO", "p60": 7.8, "p20": 4.8, "r60": 2.9},
    "SMALL_UP": {"label": "SMALL · trend up, economy cooling", "p60": 3.4, "p20": 4.5, "r60": 4.0},
    "SMALL_DN": {"label": "SMALL · trend down, economy fine", "p60": 15.1, "p20": 13.4, "r60": 5.5},
    # 2026-12-19, S&P 2008-2026 (RSP / QQEW history starts 2007): GO day but RSP or QQEW under its 200-day
    "SMALL_NARROW": {"label": "SMALL · S&P up, average stock lagging (2008–2026)", "p60": 23.1, "p20": 14.1, "r60": 6.0},
    "NO": {"label": "NO", "p60": 39.4, "p20": 24.3, "r60": 0.0},
}
TEST_NOTE = ("Rules fixed before the 12/10 test (S&P 500 1988–2026, release lags applied). NO caught 2000–02, 2008, "
             "2020 and 2022; the non-recession drops of 2011, 2015–16 and 2018 Q4 (−14% to −20%) came under SMALL. "
             "Equal-weight check added 12/19 (2008–2026): on GO days with RSP or QQEW under its 200-day the chance of a "
             "−10% drop within 60 sessions was 23% vs 9% with both above, so those days are SMALL.")

Series = list[tuple[str, float]]  # (iso date, value), oldest first


def _last(s: Series | None) -> tuple[str, float] | None:
    return s[-1] if s else None


def _age(d: str | None, today: date) -> int | None:
    return (today - date.fromisoformat(d)).days if d else None


def _stale(d: str | None, today: date, freq: str) -> bool:
    a = _age(d, today)
    return a is not None and a > STALE_DAYS[freq]


def _window(s: Series, end: str, days: int) -> list[float]:
    lo = (date.fromisoformat(end) - timedelta(days=days)).isoformat()
    return [v for d, v in s if lo <= d <= end]


def _md(d: str | None) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}" if d else "?"


def _xc(src: str, val: str, ok: bool | None, kind: str) -> dict:
    return {"src": src, "val": val, "ok": ok, "kind": kind}


# ------------------------------------------------------------------ the five checks + trend
def check_curve(t10: Series, dgs10: Series, dtb3: Series, today: date) -> dict:
    row = {"key": "C1", "name": "Yield curve", "rule": "10y−3m above 0 after an inversion in the last 24 months",
           "freq": "daily", "on": None, "val": "no data", "xc": [], "asof": None, "stale": False}
    last = _last(t10)
    if not last:
        return row
    d, v = last
    inv = min(_window(t10, d, CURVE_LOOKBACK_DAYS) or [v]) < 0
    row.update(on=bool(v > 0 and inv), asof=d, stale=_stale(d, today, "daily"),
               val=f"{v:+.2f} pts" + (" · was inverted in 24 mo" if inv else ""),
               plain=("Curve turned positive again after an inversion — the classic late-cycle warning (lead time is months)."
                      if v > 0 and inv else "Still inverted — early warning; stocks often rise for a while." if v <= 0
                      else "Positive, no inversion in 24 months — normal."))
    a, b = dict(dgs10), dict(dtb3)
    common = [x for x in a if x in b and x <= d]
    if common:
        k = max(common)
        alt = a[k] - b[k]
        row["xc"].append(_xc("10y − 3m bill (DGS10 − DTB3)", f"{alt:+.2f}",
                             (alt > 0) == (v > 0) and abs(alt - v) <= CURVE_XC_TOL, "source"))
    return row


def sahm_from_unrate(un: Series) -> float | None:
    """Sahm rule from the (revised) unemployment rate: 3-month average minus the low of the 3-month averages over
    the previous 12 months."""
    vals = [v for _, v in un]
    if len(vals) < 15:
        return None
    avg3 = [mean(vals[i - 2:i + 1]) for i in range(2, len(vals))]
    return avg3[-1] - min(avg3[-13:-1])


def check_sahm(sahm: Series, unrate: Series, today: date) -> dict:
    row = {"key": "C2", "name": "Jobs (Sahm rule)", "rule": f"Sahm ≥ {SAHM_ON:.2f}", "freq": "monthly",
           "on": None, "val": "no data", "xc": [], "asof": None, "stale": False}
    last = _last(sahm)
    if not last:
        return row
    d, v = last
    row.update(on=bool(v >= SAHM_ON), asof=d, stale=_stale(d, today, "monthly"), val=f"{v:+.2f}",
               plain="Unemployment rising fast — recession pattern." if v >= SAHM_ON else
               "Watch: unemployment drifting up." if v >= 0.3 else "Unemployment steady.")
    own = sahm_from_unrate([x for x in unrate if x[0] <= d])
    if own is not None:
        row["xc"].append(_xc("our Sahm from the unemployment rate", f"{own:+.2f}", abs(own - v) <= SAHM_XC_TOL, "math"))
    return row


def check_claims(icsa: Series, ic4: Series, today: date) -> dict:
    row = {"key": "C3", "name": "Jobless claims", "rule": f"4-week avg ≥ {CLAIMS_RATIO_ON:.2f}× its 52-week low",
           "freq": "weekly", "on": None, "val": "no data", "xc": [], "asof": None, "stale": False}
    vals = [v for _, v in icsa]
    if len(vals) < 56:
        return row
    avg4 = [mean(vals[i - 3:i + 1]) for i in range(3, len(vals))]
    low = min(avg4[-52:])
    ratio = avg4[-1] / low if low else None
    d = icsa[-1][0]
    if ratio is None:
        return row
    row.update(on=bool(ratio >= CLAIMS_RATIO_ON), asof=d, stale=_stale(d, today, "weekly"),
               val=f"{avg4[-1] / 1000:.0f}k · {ratio:.2f}× the 52-week low",
               plain="Layoffs climbing — recession pattern." if ratio >= CLAIMS_RATIO_ON else
               "Layoffs a little above the low." if ratio >= 1.10 else "Layoffs near their low.")
    pub = dict(ic4).get(d)
    if pub:
        row["xc"].append(_xc("FRED's own 4-week average (IC4WSA)", f"{pub / 1000:.0f}k",
                             abs(avg4[-1] / pub - 1) <= CLAIMS_XC_TOL, "math"))
    return row


def check_credit(baa: Series, hy: Series, hyg: Series, ief: Series, today: date) -> dict:
    row = {"key": "C4", "name": "Credit spreads", "rule": f"Baa spread ≥ its 52-week low + {BAA_GAP_ON:.2f}",
           "freq": "daily", "on": None, "val": "no data", "xc": [], "asof": None, "stale": False}
    last = _last(baa)
    if not last:
        return row
    d, v = last
    low = min(_window(baa, d, 365) or [v])
    gap = v - low
    on = bool(gap >= BAA_GAP_ON)
    row.update(on=on, asof=d, stale=_stale(d, today, "daily"), val=f"Baa {v:.2f}% · +{gap:.2f} over its low",
               plain="Lenders demanding more — credit stress." if on else
               "Credit calm." if gap < 0.25 else "Credit a little wider than its low.")
    if hy:
        hd, hv = hy[-1]
        hgap = hv - min(_window(hy, hd, 365) or [hv])
        row["xc"].append(_xc("ICE high-yield spread", f"{hv:.2f}% · +{hgap:.2f} over its low",
                             (hgap >= HY_GAP_ON) == on, "source"))
    a, b = dict(hyg), dict(ief)
    days = sorted(x for x in a if x in b)
    if len(days) >= 200:
        ratio = [(x, a[x] / b[x]) for x in days]
        rd = ratio[-1][0]
        hi = max(_window(ratio, rd, 365))
        dd = (ratio[-1][1] / hi - 1) * 100
        row["xc"].append(_xc("HYG / IEF price ratio", f"{dd:+.1f}% from its 52-week high",
                             (dd <= HYG_IEF_DD_ON) == on, "source"))
    return row


def check_conditions(nfci: Series, stl: Series, today: date) -> dict:
    row = {"key": "C5", "name": "Financial conditions", "rule": "Chicago Fed NFCI above 0 (tighter than average)",
           "freq": "weekly", "on": None, "val": "no data", "xc": [], "asof": None, "stale": False}
    last = _last(nfci)
    if not last:
        return row
    d, v = last
    on = bool(v > NFCI_ON)
    row.update(on=on, asof=d, stale=_stale(d, today, "weekly"), val=f"{v:+.2f}",
               plain="Money tighter than normal." if on else "Money easier than normal.")
    sl = _last(stl)
    if sl:
        row["xc"].append(_xc("St. Louis Fed stress index", f"{sl[1]:+.2f}", (sl[1] > 0) == on, "source"))
    return row


# ------------------------------------------------------------------ DIX warning (display only)
# [stated] Mithil 12/10 15:23: show it; 15:20 "no test". SqueezeMetrics' own rule (X posts 2025-12 .. 2026-12): low DIX
# (dark-pool buying share) while the S&P sits near its highs = long sales into strength. NOT tested by us, NOT in the
# score, never changes GO / SMALL / NO.
DIX_WARN = 0.40        # DIX at or under 40%
DIX_NEAR_HIGH = 2.0    # S&P within 2% of its 52-week (252-session) closing high
DIX_PCT_DAYS = 252


def check_dix(dix: Series, spx: Series, today: date) -> dict:
    row = {"key": "D1", "name": "Dark-pool buying (DIX)", "freq": "daily", "on": None, "val": "no data",
           "asof": None, "stale": False, "tested": False, "pct": None, "off_high": None,
           "rule": "DIX at or under 40% while the S&P is within 2% of its 52-week high (SqueezeMetrics' warning)"}
    last = _last(dix)
    if not last:
        return row
    d, v = last
    hist = [x for _, x in dix[-DIX_PCT_DAYS:]]
    pct = 100.0 * sum(1 for x in hist if x <= v) / len(hist) if hist else None
    closes = [c for _, c in spx[-DIX_PCT_DAYS:]]
    off = (closes[-1] / max(closes) - 1) * 100 if closes else None
    near = off is not None and off >= -DIX_NEAR_HIGH
    on = bool(v <= DIX_WARN and near) if off is not None else None
    row.update(on=on, asof=d, stale=_stale(d, today, "daily"), pct=pct, off_high=off,
               val=f"{v * 100:.1f}%" + (f" ({pct:.0f}th %ile of a year)" if pct is not None else "")
               + (f" · S&P {abs(off):.1f}% under its 52-week high" if off is not None and off < -0.05
                  else " · S&P at its 52-week high" if off is not None else ""))
    if on:
        row["plain"] = "Warning: dark pools are selling into the high. Not tested by us; not in the score."
    elif v <= DIX_WARN:
        row["plain"] = "DIX low, but the S&P is not near its high - no warning."
    else:
        row["plain"] = "No warning: dark-pool buying normal."
    return row


def _sma(closes: Series, n: int) -> float | None:
    v = [c for _, c in closes]
    return mean(v[-n:]) if len(v) >= n else None


def check_trend(spx: Series, spy: Series, today: date) -> dict:
    row = {"key": "T1", "name": "S&P trend", "rule": "S&P above its 200-day average", "freq": "daily",
           "on": None, "val": "no data", "xc": [], "asof": None, "stale": False, "sma": None}
    sma = _sma(spx, SMA_DAYS)
    if sma is None:
        return row
    d, c = spx[-1]
    up = bool(c > sma)
    row.update(on=up, asof=d, stale=_stale(d, today, "daily"), sma=sma,
               val=f"{c:,.0f} vs {sma:,.0f} ({(c / sma - 1) * 100:+.1f}%)",
               plain="Uptrend." if up else "Below the 200-day — trend broken.")
    ys = _sma(spy, SMA_DAYS)
    if ys is not None:
        sc = spy[-1][1]
        row["xc"].append(_xc("SPY vs its own 200-day", f"{(sc / ys - 1) * 100:+.1f}%", (sc > ys) == up, "source"))
    return row


def _ew_part(sym: str, closes: Series) -> dict | None:
    sma = _sma(closes, SMA_DAYS)
    if sma is None:
        return None
    c = closes[-1][1]
    prev = _sma(closes[:-1], SMA_DAYS)
    return {"sym": sym, "close": c, "sma": sma, "pct": (c / sma - 1) * 100, "above": bool(c > sma),
            "was_above": None if prev is None else bool(closes[-2][1] > prev), "asof": closes[-1][0]}


def check_breadth(rsp: Series, qqew: Series, today: date) -> dict:
    """2026-12-19 equal-weight breadth: is the AVERAGE stock above its 200-day too, or only the big caps?
    on True = both RSP and QQEW above (broad), False = one or both under (narrow), None = missing data.
    ``flipped`` = the broad / narrow state changed on the last session (the Telegram alert)."""
    row = {"key": "B1", "name": "Equal-weight breadth", "freq": "daily", "on": None, "val": "no data", "xc": [],
           "asof": None, "stale": False, "parts": [], "lagging": [], "was": None, "flipped": False,
           "rule": "RSP (average S&P stock) and QQEW (average Nasdaq-100 stock) both above their 200-day average"}
    parts = [_ew_part(s, c) for s, c in zip(EW_SYMS, (rsp, qqew))]
    if any(p is None for p in parts):
        return row
    on = all(p["above"] for p in parts)
    was = None if any(p["was_above"] is None for p in parts) else all(p["was_above"] for p in parts)
    d = min(p["asof"] for p in parts)
    lag = [p["sym"] for p in parts if not p["above"]]
    row.update(on=on, asof=d, stale=_stale(d, today, "daily"), parts=parts, lagging=lag, was=was,
               flipped=bool(was is not None and was != on),
               val=" · ".join(f"{p['sym']} {p['close']:,.2f} vs {p['sma']:,.2f} ({p['pct']:+.1f}%)" for p in parts),
               plain=("Broad: the average stock is above its 200-day in both the S&P and the Nasdaq-100." if on else
                      f"Narrow: {' and '.join(lag)} under its 200-day - the average stock is lagging, so a big drop "
                      "has been 2-3 times more likely (2008-2026)."))
    return row


def breadth_alert(br: dict) -> str | None:
    """One plain Telegram line when the broad / narrow state flips; None otherwise."""
    if not br or not br.get("flipped") or br.get("stale"):
        return None
    lv = ", ".join(f"{p['sym']} {p['close']:,.2f} (200-day {p['sma']:,.2f})" for p in br["parts"])
    if br["on"]:
        return (f"<b>Breadth turned BROAD</b> ({_md(br['asof'])}): RSP and QQEW are both back above their 200-day. "
                f"The average stock is joining in again. {lv}")
    return (f"<b>Breadth turned NARROW</b> ({_md(br['asof'])}): {' and '.join(br['lagging'])} fell under its 200-day. "
            f"Fewer stocks are carrying the market; on GO days this has meant a 23% chance of a −10% drop within 60 "
            f"sessions vs 9% (2008–2026), so Swing Go/No-Go says SMALL instead of GO. {lv}")


# ------------------------------------------------------------------ verdict
def verdict(score: int, trend_up: bool | None, broad: bool | None = None) -> tuple[str, str]:
    """Frozen rule -> (verdict, history key). ``broad`` = equal-weight breadth (2026-12-19): False turns GO into SMALL;
    None (no data) leaves the 12/10 rule as it was."""
    if trend_up is None:
        return "NO DATA", "base"
    if trend_up and score <= 1:
        return ("SMALL", "SMALL_NARROW") if broad is False else ("GO", "GO")
    if not trend_up and score >= 2:
        return "NO", "NO"
    return "SMALL", ("SMALL_UP" if trend_up else "SMALL_DN")


def regime_of(score: int) -> str:
    return "EXPANSION" if score <= 1 else "LATE CYCLE" if score == 2 else "RECESSION RISK"


def build(inp: dict, today: date | None = None) -> dict[str, Any]:
    """inp = {"series": {series_id: [(iso, v)]}, "spx", "spy", "hy", "hyg", "ief": [(iso, v)]} -> card payload."""
    from trading_intel.timeutils import eastern_today

    today = today or eastern_today()
    s = inp.get("series") or {}
    g = lambda k: s.get(k) or []  # noqa: E731
    rows = [
        check_curve(g("T10Y3M"), g("DGS10"), g("DTB3"), today),
        check_sahm(g("SAHMREALTIME"), g("UNRATE"), today),
        check_claims(g("ICSA"), g("IC4WSA"), today),
        check_credit(g("BAA10Y"), inp.get("hy") or [], inp.get("hyg") or [], inp.get("ief") or [], today),
        check_conditions(g("NFCI"), g("STLFSI4"), today),
    ]
    trend = check_trend(inp.get("spx") or [], inp.get("spy") or [], today)
    dix_row = check_dix(inp.get("dix") or [], inp.get("spx") or [], today)   # display only, not in the score
    br = check_breadth(inp.get("rsp") or [], inp.get("qqew") or [], today)   # 2026-12-19, can turn GO into SMALL
    known = [r for r in rows if r["on"] is not None]
    score = sum(1 for r in rows if r["on"])
    v, hk = verdict(score, trend["on"], None if br["stale"] else br["on"])
    c = {"GO": G, "SMALL": A, "NO": R}.get(v, N)
    regime = regime_of(score)
    head = {"GO": "Swing trades OK — normal size",
            "NO": "No new swings — trend broken and economy weakening",
            "NO DATA": "Not enough data today"}.get(v) or (
        "Small size — trend broken, economy still fine" if hk == "SMALL_DN" else
        "Small size — S&P up but the average stock is lagging" if hk == "SMALL_NARROW" else
        "Small size — trend up, economy cooling")
    sma = trend.get("sma")
    flips = []
    lv = lambda ps: " and ".join(f"{p['sym']} {p['sma']:,.2f}" for p in ps)  # noqa: E731
    if hk == "SMALL_NARROW":
        flips.append(f"→ GO when {' and '.join(br['lagging'])} close back above the 200-day "
                     f"({lv([p for p in br['parts'] if not p['above']])})")
        flips.append(f"→ NO only if the S&P closes under {sma:,.0f} (200-day) and 2+ recession checks fire")
    elif v != "NO DATA":
        if not trend["on"]:
            flips.append(f"→ {'GO' if score <= 1 else 'SMALL'} on an S&P close above {sma:,.0f} (200-day)")
        else:
            flips.append(f"→ {'SMALL' if score <= 1 else 'NO'} on an S&P close under {sma:,.0f} (200-day)")
        if score <= 1:
            flips.append(f"→ {'NO' if not trend['on'] else 'SMALL'} if {2 - score} more recession check{'s' if 2 - score > 1 else ''} fire{'' if 2 - score > 1 else 's'}")
        else:
            flips.append(f"→ {'GO' if trend['on'] else 'SMALL'} if recession checks fall to 1 or fewer")
        if v == "GO" and br["parts"]:
            flips.append(f"→ SMALL if RSP or QQEW closes under its 200-day ({lv(br['parts'])})")
    h = HIST[hk]
    b = HIST["base"]
    sub = (f"Recession checks {score} of 5 ({regime.lower()})"
           + (f", {5 - len(known)} without data" if len(known) < 5 else "")
           + f" · S&P {'above' if trend['on'] else 'below' if trend['on'] is False else '?'} its 200-day"
           + (f" · average stock {'above' if br['on'] else 'lagging'} (RSP + QQEW)" if br["on"] is not None else "")
           + ".")
    odds = (f"History in this state{' (2008–2026)' if hk == 'SMALL_NARROW' else ''}: {h['p60']:.0f}% chance of a −10% drop within 60 sessions (all days {b['p60']:.0f}%), "
            f"median 60-session return {h['r60']:+.1f}%.") if v != "NO DATA" else ""
    allx = [x for r in [*rows, trend] for x in r["xc"]]
    stale = [r["name"] for r in [*rows, trend, br] if r["stale"]]
    bars = [{"label": HIST[k]["label"], "p60": HIST[k]["p60"], "p20": HIST[k]["p20"], "r60": HIST[k]["r60"],
             "now": k == hk} for k in ("GO", "SMALL_NARROW", "SMALL_UP", "SMALL_DN", "NO", "base")]
    return {"verdict": v, "c": c, "head": head, "sub": sub, "odds_line": odds, "flips": flips,
            "regime": regime, "score": score, "known": len(known), "trend": trend["on"], "case": hk,
            "rows": rows, "trend_row": trend, "dix_row": dix_row, "breadth_row": br,
            "breadth_alert": breadth_alert(br), "bars": bars, "stale": stale,
            "xc": {"ok": sum(x["ok"] is True for x in allx), "bad": sum(x["ok"] is False for x in allx),
                   "rows_without": [r["name"] for r in [*rows, trend] if not r["xc"]]},
            "test_note": TEST_NOTE}
