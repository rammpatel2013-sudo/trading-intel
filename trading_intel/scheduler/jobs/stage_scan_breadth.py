"""Stage scan breadth extras (2026-12-03) - the stageanalysis.net market-breadth views on our own scan, for the Stages
page Market breadth and Heatmap tabs (Mithil 12/03 screenshots: SATA BPI, % above 20/50/150/200-day, sector weekly /
daily split, sub-industries 6+ histogram, GICS rating heatmap).

All from the arrays stage_scan.run already holds - no new data, no DB writes. Descriptive only (rule 4).
  bpi     weekly share of liquid stocks scoring 5+ (stageanalysis's "SATA Bullish Percent Index") next to our 6+ line
  ma      daily share of liquid stocks above their 20 / 50 / 150 / 200-day average (whole NYSE + Nasdaq scan)
  splits  per sector: stocks whose weekly score moved up into 6+ / fell out of 6+ this week, same for the daily score
          versus the prior session
  heat    weekly Rating (0-100, mean percentile of score, RS and share 6+) per sector and per group, last 52 weeks
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from trading_intel.equity import sata as S

MA_DAYS = (20, 50, 150, 200)
HEAT_WEEKS = 52


def _pct(ok: np.ndarray, hit: np.ndarray) -> np.ndarray:
    n = ok.sum(axis=1).astype(float)
    with np.errstate(all="ignore"):
        return np.where(n > 0, 100 * (ok & hit).sum(axis=1) / n, np.nan)


def build(x: dict[str, Any]) -> dict:  # noqa: PLR0915
    """x: stage_scan.run's arrays (dates, wd, ends, first_w, c, h, lo, o, v, liq, a, sec, names, members,
    rating_w, gid_of, bench, wbench)."""
    from trading_intel.scheduler.jobs import stage_scan as SC

    dates, wd, first_w, c, liq, a = x["dates"], x["wd"], x["first_w"], x["c"], x["liq"], x["a"]
    ends = x["ends"]
    sw, sd = a["sw"]["score"], a["sd"]["score"]
    lw = liq[ends]
    out: dict[str, Any] = {}

    # ---- BPI: weekly share scoring 5+ (and 6+ for the same base)
    ok_w = lw & (sw >= 0)
    out["bpi"] = {"weeks": [d.isoformat() for d in wd[first_w:]], "p5": SC._arr(_pct(ok_w, sw >= 5)[first_w:], 1),  # noqa: SLF001
                  "p6": SC._arr(_pct(ok_w, sw >= 6)[first_w:], 1)}  # noqa: SLF001

    # ---- daily % above the 20 / 50 / 150 / 200-day averages
    cdf = pd.DataFrame(c)
    ser, cnt = {}, None
    for n in MA_DAYS:
        ma = cdf.rolling(n, min_periods=n).mean().to_numpy()
        ok = liq & np.isfinite(ma) & np.isfinite(c)
        with np.errstate(invalid="ignore"):
            ser[n] = _pct(ok, c > ma)
        if n == MA_DAYS[-1]:
            cnt = ok.sum(axis=1)
    start = int(np.argmax(cnt >= 0.5 * cnt.max())) if cnt is not None and cnt.max() > 0 else 0
    out["ma"] = {"dates": [d.isoformat() for d in dates[start:]],
                 **{f"p{n}": SC._arr(ser[n][start:], 1) for n in MA_DAYS},  # noqa: SLF001
                 "n": int(cnt[-1]) if cnt is not None else 0}

    # ---- sector splits: weekly score into / out of 6+ this week; daily score vs the prior session
    sec = x["sec"]
    split = []
    if len(wd) > 1 and len(dates) > 1:
        wv = ok_w[-1] & ok_w[-2]
        wup, wdn = wv & (sw[-2] < 6) & (sw[-1] >= 6), wv & (sw[-2] >= 6) & (sw[-1] < 6)
        dv = liq[-1] & liq[-2] & (sd[-1] >= 0) & (sd[-2] >= 0)
        dup, ddn = dv & (sd[-2] < 6) & (sd[-1] >= 6), dv & (sd[-2] >= 6) & (sd[-1] < 6)
        for s in sorted(set(sec) - {""}):
            m = sec == s
            if int((ok_w[-1] & m).sum()) < 10:
                continue
            split.append({"name": s, "w_up": int((wup & m).sum()), "w_dn": int((wdn & m).sum()),
                          "d_up": int((dup & m).sum()), "d_dn": int((ddn & m).sum())})
    out["splits"] = {"week": wd[-1].isoformat() if wd else None, "day": dates[-1].isoformat(), "rows": split}

    # ---- heatmap: weekly rating per sector (sector price line from its liquid stocks) and per group
    w0 = max(0, len(wd) - HEAT_WEEKS)
    heat: dict[str, Any] = {"weeks": [d.isoformat() for d in wd[w0:]], "sectors": [], "groups": []}
    snames = [s for s in sorted(set(sec) - {""}) if int((liq[-1] & (sec == s)).sum()) >= 10]
    if snames:
        o, h, lo, v = x["o"], x["h"], x["lo"], x["v"]
        sl = {k: np.full((len(dates), len(snames)), np.nan) for k in ("o", "h", "l", "c", "v")}
        p6 = np.full((len(wd), len(snames)), np.nan)
        for k, s in enumerate(snames):
            cols = np.where(sec == s)[0]
            gl = S.group_line(o[:, cols], h[:, cols], lo[:, cols], c[:, cols], v[:, cols], liq[:, cols], 4)
            for f in sl:
                sl[f][:, k] = gl[f]
            p6[:, k] = _pct(ok_w[:, cols], sw[:, cols] >= 6)
        san = SC.analyse(dates, sl["o"], sl["h"], sl["l"], sl["c"], sl["v"], x["bench"], x["wbench"])
        rt, rk = S.rate_rank(san["sw"]["score"], san["sw"]["mrs"], p6)
        for k, s in enumerate(snames):
            heat["sectors"].append({"name": s, "r": [SC._i(z) for z in rt[w0:, k]],  # noqa: SLF001
                                    "sw": SC._i(san["sw"]["score"][-1, k]) if san["sw"]["score"][-1, k] >= 0 else None,  # noqa: SLF001
                                    "stage": san["st"]["label"][-1, k] or None})
        heat["sectors"].sort(key=lambda r: -(r["r"][-1] if r["r"] and r["r"][-1] is not None else -1))
    rw = x.get("rating_w")
    if rw is not None:
        for k, g in enumerate(x["names"]):
            heat["groups"].append({"name": g, "id": x["gid_of"].get(g), "r": [SC._i(z) for z in rw[w0:, k]]})  # noqa: SLF001
        heat["groups"].sort(key=lambda r: -(r["r"][-1] if r["r"] and r["r"][-1] is not None else -1))
    out["heat"] = heat
    return out
