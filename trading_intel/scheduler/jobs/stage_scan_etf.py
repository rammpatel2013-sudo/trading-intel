"""Stage scan ETFs tab (2026-12-03) - the ETF half of scheduler/jobs/stage_scan.py (split out to keep that file short).

Every ETF in equity/stage_etfs.py is scored like a group, on its own bars: weekly + daily 0-10 score, stage, Mansfield
RS, stage-change price. Its holdings (latest weekly etf_holdings snapshot) give the breadth: share of the stocks it
holds that score 6+ (by count and by fund weight), share above the 30-week line, and "covered" = how much of the fund
(by weight) is stocks our scan scores tonight (foreign listings, cash, futures and illiquid names are not). Breadth
history applies today's holdings to past weeks. Rank / Rating as for groups, among the unlevered ETFs only (a 3x fund's
RS is inflated by the leverage); leveraged funds show their underlying fund's breadth.

Outputs (returned to stage_scan.run, which writes them): rows for stages.json "etfs" + "etf_cats" + "etf_hold",
stages_e.json (ETF price series + breadth history), stages/etf-<fund>.json (charts of the fund's biggest holdings),
compass_daily sa_* rows for the ETFs. Descriptive only (rule 4).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
from sqlalchemy.orm import Session

from trading_intel.equity import sata as S
from trading_intel.equity import stage_etfs as SE
from trading_intel.scheduler.jobs import stage_scan as SC

HOLD_CHARTS = 60          # charts per fund file (biggest weights first); the table lists every scored holding


def file_id(fund: str) -> str:
    return "etf-" + SC.slug(fund)


def build(session: Session, day: date, x: dict[str, Any], *, history: bool = False) -> dict:  # noqa: C901, PLR0915
    """x: the stock scan's arrays from stage_scan.run (dates, wd, ends, bench, wbench, syms, a, valid, good6,
    above30, ok_now, o/h/l/c/v, first_w)."""
    dates, wd, ends, first_w = x["dates"], x["wd"], x["ends"], x["first_w"]
    E = SE.etfs()
    col = {s: j for j, s in enumerate(x["syms"])}
    E = [e for e in E if e["sym"] not in col]                    # never shadow a stock row
    syms = [e["sym"] for e in E]
    p = SC.panel(session, syms, dates)
    a = SC.analyse(dates, p["o"], p["h"], p["l"], p["c"], p["v"], x["bench"], x["wbench"])
    nw = len(wd)

    # ---- holdings breadth per fund
    hold = SE.holdings(session, day)
    valid, good6, above30, ok_now = x["valid"], x["good6"], x["above30"], x["ok_now"]
    fb: dict[str, dict] = {}
    for f in dict.fromkeys(e["under"] for e in E):
        h = hold.get(f) or {}
        tot = sum(w for w in h.values() if w > 0)
        m = sorted(((s, w) for s, w in h.items() if w > 0 and s in col), key=lambda t: -t[1])
        cols = np.array([col[s] for s, _ in m], dtype=int)
        wts = np.array([w for _, w in m], dtype=float)
        if len(cols) == 0 or tot <= 0:
            fb[f] = {"p6": np.full(nw, np.nan), "p6w": np.full(nw, np.nan), "p30": np.full(nw, np.nan),
                     "n": 0, "cover": 0.0 if h else None, "hold": [], "cols": []}
            continue
        vv, g6, a3 = valid[:, cols], good6[:, cols], above30[:, cols]
        n = vv.sum(axis=1).astype(float)
        wv = (vv * wts).sum(axis=1)
        with np.errstate(all="ignore"):
            p6 = np.where(n > 0, 100 * g6.sum(axis=1) / n, np.nan)
            p30 = np.where(n > 0, 100 * a3.sum(axis=1) / n, np.nan)
            p6w = np.where(wv > 0, 100 * (g6 * wts).sum(axis=1) / wv, np.nan)
        now = [(s, w, j) for (s, w), j in zip(m, cols) if ok_now[j]]
        fb[f] = {"p6": p6, "p6w": p6w, "p30": p30, "n": len(now),
                 "cover": 100 * sum(w for _, w, _ in now) / tot,
                 "hold": [[s, round(w, 2)] for s, w, _ in now], "cols": [int(j) for _, _, j in now[:HOLD_CHARTS]]}

    # ---- rating / rank among unlevered ETFs
    plain = [k for k, e in enumerate(E) if e["lev"] == 1]
    rating = np.full((nw, len(E)), np.nan)
    rank = np.full((nw, len(E)), np.nan)
    if plain:
        p6m = np.column_stack([fb[E[k]["under"]]["p6"] for k in plain])
        rt, rk = S.rate_rank(a["sw"]["score"][:, plain], a["sw"]["mrs"][:, plain], p6m)
        rating[:, plain], rank[:, plain] = rt, rk
    n_ranked = int(np.isfinite(rank[-1]).sum())

    # ---- rows + series
    c = p["c"]
    dvv = np.where(np.isfinite(c[-20:]) & np.isfinite(p["v"][-20:]), c[-20:] * p["v"][-20:], np.nan)
    with np.errstate(all="ignore"):
        dv20 = np.array([np.nanmean(x) if np.isfinite(x).any() else np.nan for x in dvv.T])
    rows, series = [], {}
    sw, st = a["sw"], a["st"]
    for k, e in enumerate(E):
        if not np.isfinite(c[-1, k]):
            continue
        b = fb[e["under"]]
        r = SC._row_now(a, k, c)  # noqa: SLF001
        r.update({"sym": e["sym"], "name": e["name"], "cat": e["cat"], "lev": e["lev"], "under": e["under"],
                  "pct6": SC._r(b["p6"][-1], 1), "pct6w": SC._r(b["p6w"][-1], 1),  # noqa: SLF001
                  "pct30": SC._r(b["p30"][-1], 1), "nh": b["n"],  # noqa: SLF001
                  "cover": SC._r(b["cover"], 1) if b["cover"] is not None else None,  # noqa: SLF001
                  "file": file_id(e["under"]) if b["cols"] else None,
                  "rating": SC._r(rating[-1, k], 1), "rank": SC._i(rank[-1, k]),  # noqa: SLF001
                  "of": n_ranked if e["lev"] == 1 else None,
                  "rank_chg": SC._i(rank[-2, k] - rank[-1, k]) if nw > 1 else None,  # noqa: SLF001
                  "dv": SC._r(dv20[k], 0)})  # noqa: SLF001
        r["hist"] = [{"wk": wd[t].isoformat(), "mrs": SC._r(sw["mrs"][t, k], 2),  # noqa: SLF001
                      "sw": int(sw["score"][t, k]) if sw["score"][t, k] >= 0 else None,
                      "stage": st["label"][t, k] or None, "rank": SC._i(rank[t, k])}  # noqa: SLF001
                     for t in range(nw - 1, max(-1, nw - 6), -1)]
        rows.append(r)
        s = SC._series(a, k, dates, p["o"], p["h"], p["l"], c, p["v"])  # noqa: SLF001
        s["b"] = {"p6": SC._arr(b["p6"][first_w:], 1), "p6w": SC._arr(b["p6w"][first_w:], 1),  # noqa: SLF001
                  "p30": SC._arr(b["p30"][first_w:], 1),  # noqa: SLF001
                  "rank": [SC._i(v) for v in rank[max(0, nw - SC.W_SHOW):, k]]}  # noqa: SLF001
        series[e["sym"]] = s
    shown = {r["sym"] for r in rows}
    cats = [{"name": cat, "syms": [s for s, _ in items if s in shown]} for cat, items in SE.CATS]

    # ---- member chart files (one per fund that gives breadth)
    files = {}
    for f, b in fb.items():
        if b["cols"]:
            files[file_id(f)] = {"fund": f, "w": dict(b["hold"][:HOLD_CHARTS]),
                                 "stocks": {x["syms"][j]: SC._series(x["a"], j, dates, x["o"], x["h"],  # noqa: SLF001
                                                                     x["l"], x["c"], x["v"]) for j in b["cols"]}}

    # ---- compass_daily sa_* for the ETFs (today; --history: every past week's last session)
    want = [len(dates) - 1]
    if history:
        want = sorted(set(want) | set(ends[:-1]))
    wk_of = {i: k for k, i in enumerate(ends)}
    db_rows = []
    for t in want:
        wt = wk_of.get(t, len(ends) - 1)
        for k in np.where((sw["score"][wt] >= 0) & np.isfinite(c[t]))[0]:
            db_rows.append({"symbol": E[k]["sym"], "date": dates[t], "sa_w": int(sw["score"][wt, k]),
                            "sa_d": int(a["sd"]["score"][t, k]) if a["sd"]["score"][t, k] >= 0 else None,
                            "sa_stage": st["label"][wt, k] or None, "sa_mrs": SC._r(sw["mrs"][wt, k], 2),  # noqa: SLF001
                            "sa_next": SC._r(st["next"][wt, k])})  # noqa: SLF001
    hold_out = {f: b["hold"] for f, b in fb.items() if b["hold"]}
    return {"rows": rows, "cats": cats, "hold": hold_out, "series": series, "files": files, "db_rows": db_rows,
            "no_holdings": sorted(f for f, b in fb.items() if b["cover"] is None)}
