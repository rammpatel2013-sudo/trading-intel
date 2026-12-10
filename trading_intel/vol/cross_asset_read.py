"""Cross-asset vol board - the per-name read and the plain-English bottom line (2026-12-10). Pure (tested).

Input per name: daily bars, the IV30 / IV60 / skew history (compass_daily), today's and last week's chain curve
(vol/cross_asset.curve). Output: one dict per name with every number the page shows and the compass_daily xv_*
columns (rule 8). Descriptors only (rule 4).
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from trading_intel.vol import cross_asset as X


def _hist_before(hist: pd.DataFrame, col: str, day: date, n: int) -> list[float]:
    if hist is None or hist.empty or col not in hist:
        return []
    h = hist[(hist["date"] < day)].dropna(subset=[col]).tail(n)
    return h[col].astype(float).tolist()


def name_read(sym: str, day: date, bars: pd.DataFrame | None, hist: pd.DataFrame | None, cur: dict | None,
              week: dict | None, vol20: float | None) -> dict:
    """Everything the board shows for one name. Vols as decimals; percentiles 0-100; changes in vol points."""
    cur, week = cur or {}, week or {}
    hist = hist if hist is not None else pd.DataFrame(columns=["date", "iv30", "iv60", "skew25"])
    hist = hist.sort_values("date").reset_index(drop=True)
    today = hist[hist["date"] == day]
    iv = (cur.get("term") or {}).get(30)
    if iv is None and len(today) and pd.notna(today["iv30"].iloc[-1]):
        iv = float(today["iv30"].iloc[-1])
    prev = _hist_before(hist, "iv30", day, X.TWO_YEARS)
    r: dict = {"sym": sym, "name": X.NAME.get(sym, sym), "group": X.GROUP.get(sym, ""), "iv": iv,
               "hist_n": len(prev)}
    r["iv_1d"] = (iv - prev[-1]) * 100 if iv is not None and prev else None
    wk = (week.get("term") or {}).get(30)
    if wk is None and len(prev) >= 5:
        wk = prev[-5]
    r["iv_wk"] = wk
    r["iv_1w"] = (iv - wk) * 100 if iv is not None and wk is not None else None
    r["iv_pct"] = X.pct(prev[-X.YEAR:], iv)
    r["iv_z"] = X.zscore(prev, iv)
    yr = prev[-X.YEAR:] + ([iv] if iv is not None else [])
    r["iv_lo"], r["iv_hi"] = (min(yr), max(yr)) if len(yr) >= X.MIN_PCT_OBS else (None, None)
    rvs = X.rv_series(bars) if bars is not None else pd.Series(dtype=float)
    r["rv"] = X.rv_blend(bars) if bars is not None else None
    r["ivrv"] = (iv - r["rv"]) * 100 if iv is not None and r["rv"] is not None else None
    # IV minus RV through the past year: both on the same session
    sp = []
    if len(hist) and len(rvs):
        h = hist.dropna(subset=["iv30"])
        rv_map = rvs.to_dict()
        sp = [float(v) - rv_map[d] for d, v in zip(h["date"], h["iv30"], strict=False) if d < day and d in rv_map]
    r["spread_pct"] = X.pct(sp[-X.YEAR:], (r["ivrv"] / 100) if r["ivrv"] is not None else None)
    rv_year = [float(v) for d, v in rvs.items() if d < day][-X.YEAR:]
    r["cone"] = X.cone(rv_year)
    r["cone_pos"] = X.pct(rv_year, iv)
    t30, t182 = (cur.get("term") or {}).get(30), (cur.get("term") or {}).get(182)
    r["term"] = (t182 - t30) * 100 if t30 is not None and t182 is not None else None
    sk = cur.get("skew") or {}
    r["skew25"] = ((sk["p25"] - sk["c25"]) * 100 if sk.get("p25") is not None and sk.get("c25") is not None
                   else None)
    r["skew_ratio"] = sk["p25"] / sk["c25"] if sk.get("p25") and sk.get("c25") else None
    r["signal"], r["tone"] = X.signal(r["iv_pct"], r["spread_pct"])
    r["thin"] = vol20 is not None and vol20 < X.THIN_VOL20
    r["vol20"] = vol20
    r["bp"] = X.bp_vol(iv, sym)
    r["rv_bp"] = X.bp_vol(r["rv"], sym)
    # chart series: last year of IV and RV by session
    ivs = hist[(hist["date"] <= day)].dropna(subset=["iv30"]).tail(X.YEAR)
    r["iv_series"] = list(zip(ivs["date"], ivs["iv30"].astype(float), strict=False))
    if iv is not None and (not r["iv_series"] or r["iv_series"][-1][0] != day):
        r["iv_series"].append((day, iv))
    r["rv_series"] = [(d, float(v)) for d, v in rvs.items() if d <= day][-X.YEAR:]
    return r


def compass_cols(r: dict) -> dict:
    """The compass_daily xv_* columns for one name (rule 8: per-name daily numbers live on compass_daily)."""
    c = r.get("cone_pos")
    return {"xv_iv30": r.get("iv"), "xv_rv30": r.get("rv"), "xv_iv_pct": r.get("iv_pct"), "xv_iv_z": r.get("iv_z"),
            "xv_spread_pct": r.get("spread_pct"), "xv_cone": c, "xv_term": r.get("term"),
            "xv_signal": r.get("signal") or None}


def cross_checks(rows: dict[str, dict], vix_row: dict) -> dict[str, dict]:
    """✱ marks: our ETF 1-month IV vs the Cboe index on the same market. ok = within the allowed gap."""
    out = {}
    for sym, (col, label, lo, hi) in X.CROSS.items():
        iv = (rows.get(sym) or {}).get("iv")
        ref = vix_row.get(col)
        if iv is None or ref is None:
            continue
        diff = iv * 100 - float(ref)
        out[sym] = {"ok": lo <= diff <= hi, "label": label, "ref": float(ref), "diff": diff}
    ief = rows.get("IEF") or {}
    move = vix_row.get("move")
    if ief.get("bp") is not None and move:
        ratio = ief["bp"] / float(move)
        out["IEF"] = {"ok": 0.75 <= ratio <= 1.33, "label": "MOVE", "ref": float(move), "diff": ief["bp"] - float(move)}
    return out


def _f(x: float | None, d: int = 1) -> str:
    return "–" if x is None else f"{x:.{d}f}"


def ordinal(v: float | None) -> str:
    if v is None:
        return "–"
    n = int(round(v))
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def bottom_line(rows: dict[str, dict], g: dict) -> tuple[str, str, list[str]]:
    """(hero verdict, tone, 3-5 plain sentences). Rule-written - every number comes from ``rows`` / ``g``."""
    spy, qqq, iwm = rows.get("SPY") or {}, rows.get("QQQ") or {}, rows.get("IWM") or {}
    out: list[str] = []
    verdict, tone = "Options are priced about in line with recent moves", "g"
    gap = spy.get("ivrv")
    if gap is not None and gap <= -3:
        verdict, tone = "Stock options price less movement than stocks just showed", "a"
    elif gap is not None and gap >= 3:
        verdict, tone = "Stock options price more movement than stocks are showing", "a"
    moves = [(n, r.get("iv_1w")) for n, r in (("S&P", spy), ("Nasdaq", qqq), ("Russell", iwm))]
    if all(v is not None for _, v in moves):
        way = "rose" if sum(v for _, v in moves) > 0 else "fell"
        out.append(f"US stock option prices {way} this week: " + ", ".join(f"{n} {v:+.1f}" for n, v in moves)
                   + " vol points.")
    if spy.get("iv") is not None and spy.get("rv") is not None:
        out.append(f"S&P 1-month implied vol is {_f(spy['iv'] * 100)}% against {_f(spy['rv'] * 100)}% actually "
                   f"realized over the past month ({spy['ivrv']:+.1f} pts). The market is pricing the recent "
                   f"swings to {'calm down' if spy['ivrv'] < 0 else 'keep going'}.")
    if g.get("vix") is not None:
        p = g.get("vix_pct")
        out.append(f"VIX closed at {_f(g['vix'])}" + (f", {ordinal(p)} percentile of the past year" if p is not None else "")
                   + (f" ({g['vix_1w']:+.1f} on the week)." if g.get("vix_1w") is not None else "."))
    cheap = [r for r in rows.values() if r.get("signal") == "Cheap"]
    rich = [r for r in rows.values() if r.get("signal") == "Rich"]
    if cheap:
        out.append("Cheap on two measures: " + ", ".join(f"{r['name']} ({r['sym']})" for r in cheap) + ".")
    if rich:
        out.append("Rich on two measures: " + ", ".join(f"{r['name']} ({r['sym']})" for r in rich)
                   + (" - thin option market, weaker read" if any(r.get("thin") for r in rich) else "") + ".")
    above = [r for r in rows.values() if r.get("group") != "Cross-asset" and (r.get("ivrv") or 0) > 0]
    if above and spy.get("ivrv") is not None and spy["ivrv"] < 0:
        out.append("Equity markets priced above their realized vol: "
                   + ", ".join(f"{r['name']} ({r['sym']})" for r in above) + ".")
    return verdict, tone, out
