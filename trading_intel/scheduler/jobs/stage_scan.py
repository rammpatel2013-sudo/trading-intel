"""Stage scan job (2026-12-02) - the stageanalysis.net-style scan on our own data: every NYSE + Nasdaq stock and
every industry group gets a 0-10 stage score (weekly + daily), a Weinstein stage label, Mansfield RS and a
stage-change price; groups get a dollar-volume-weighted price line, a rank and breadth history. Maths:
``equity/sata.py``. Page: scripts/cvxmap/stages.html -> http://192.168.1.211:8899/stages.html (cockpit tab Stages).

1. equity_profiles: names / sector / industry for every NYSE + Nasdaq common stock from FMP ``company-screener``
   (2 CVForge calls; new names inserted, empty fields filled, nothing overwritten). Skipped if the call fails.
2. bars since 2023-01-01 from equity_bars (exchange_breadth stores the ~5,300 names; the one-time
   ``exchange_breadth --since 2023-01-01`` back-fill gives the 3-year history) - DB only after step 1.
3. compass_daily sa_w / sa_d / sa_stage / sa_mrs / sa_next for today (rule 8: the one per-name daily row; this
   job writes only those columns). ``--history`` also writes every past week's last session (final values).
4. scripts/cvxmap/data/stages.json (groups + stocks tables, market + sector breadth), stages_g.json (group price
   lines), stages/<group>.json (member charts), stages.html.
5. ETFs tab (2026-12-03): before step 2 the ETF list's bars (3 years, then a week's overlap) and weekly holdings are
   pulled (equity/stage_etfs.py, ~85 + ~65 CVForge calls); after step 3 each ETF is scored on its own bars with its
   holdings' breadth (stage_scan_etf.py) -> stages.json "etfs", stages_e.json, stages/etf-<fund>.json, sa_* rows.

DSM: chain on the 18:xx "breadth" task after exchange_breadth + tech_study:  ... ; bash .../run_job.sh stage_scan
Manual: python -m trading_intel.scheduler.jobs.stage_scan [--day YYYY-MM-DD] [--history] [--no-profiles] [--no-etfs]
Descriptive only (rule 4) - nothing here writes ``signals``.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.equity import sata as S
from trading_intel.equity import store
from trading_intel.timeutils import eastern_now, eastern_today, is_trading_session

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "stages.html"
HISTORY_START = date(2023, 1, 1)
BENCH = "SPY"
MIN_GROUP = 4                       # liquid members a group needs on the last day
W_SHOW, D_SHOW = 156, 130           # weeks / sessions of chart data sent to the page
W_PAD, D_PAD = 40, 200              # extra closes so the page can draw the 10/30/40-week and 21/50/200-day lines
VMA_W, VMA_D = 10, 50               # volume average lines on the volume bars (2026-12-03): 10-week, 50-day
CHUNK = 600
STAGE_TXT = {1: "Stage 1 (basing)", 2: "Stage 2 (uptrend)", 3: "Stage 3 (topping)", 4: "Stage 4 (downtrend)",
             13: "Base (1 or 3)", 0: "n/a"}


# ---------------------------------------------------------------- small helpers
def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "group"


def _r(x: Any, nd: int | None = None) -> float | None:  # noqa: ANN401
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(v):
        return None
    if nd is None:                                   # prices: 4 significant-ish digits
        a = abs(v)
        nd = 2 if a >= 10 else 3 if a >= 1 else 4
    return round(v, nd)


def _i(x: Any) -> int | None:  # noqa: ANN401
    v = _r(x, 0)
    return None if v is None else int(v)


def _arr(a: np.ndarray, nd: int | None = None) -> list:
    return [_r(x, nd) for x in a]


def _iarr(a: np.ndarray) -> list:
    return [None if (x is None or not np.isfinite(x) or x < 0) else int(x) for x in np.asarray(a, dtype=float)]


# ---------------------------------------------------------------- step 1: profiles from the screener
def fill_profiles(session: Session, client: Any, day: date) -> dict:  # noqa: ANN401
    from trading_intel.memory.models_equity import EquityProfile

    rows: list[dict] = []
    for ex in ("NYSE", "NASDAQ"):
        got = client.fmp("company-screener", {"exchange": ex, "isEtf": "false", "isFund": "false",
                                              "isActivelyTrading": "true", "limit": 10000})
        for r in got if isinstance(got, list) else []:
            sym = str(r.get("symbol") or "")
            if not sym or "^" in sym or (r.get("exchangeShortName") or ex).upper() != ex:
                continue
            rows.append({"symbol": sym, "name": (r.get("companyName") or None),
                         "sector": (r.get("sector") or None), "industry": (r.get("industry") or None),
                         "exchange": ex})
    if len(rows) < 1000:
        return {"error": "screener_thin", "n": len(rows)}
    have = {p.symbol: p for p in session.execute(select(EquityProfile)).scalars()}
    new, filled = [], 0
    for r in rows:
        p = have.get(r["symbol"])
        if p is None:
            new.append({**r, "is_etf": False, "updated": day})
            continue
        for k in ("name", "sector", "industry", "exchange"):      # fill blanks only - never overwrite
            if getattr(p, k) in (None, "") and r.get(k):
                setattr(p, k, (r[k] or "")[:EquityProfile.__table__.c[k].type.length])
                filled += 1
    for r in new:
        for k in ("name", "sector", "industry", "exchange"):
            if r.get(k):
                r[k] = r[k][:EquityProfile.__table__.c[k].type.length]
    n = store.upsert(session, EquityProfile, new, ["symbol"], commit=False) if new else 0
    session.commit()
    return {"screener": len(rows), "inserted": n, "filled": filled}


def panel(session: Session, syms: list[str], dates: list[date]) -> dict[str, np.ndarray]:
    """o/h/l/c/v arrays (sessions x syms) from equity_bars on the given session dates; bad closes -> NaN."""
    from trading_intel.memory.models_equity import EquityBar

    pos = {d: i for i, d in enumerate(dates)}
    col = {s: j for j, s in enumerate(syms)}
    shp = (len(dates), len(syms))
    arr = {k: np.full(shp, np.nan) for k in ("o", "h", "l", "c", "v")}
    for i in range(0, len(syms), CHUNK):
        part = syms[i:i + CHUNK]
        res = session.execute(select(EquityBar.symbol, EquityBar.date, EquityBar.open, EquityBar.high,
                                     EquityBar.low, EquityBar.close, EquityBar.volume)
                              .where(EquityBar.symbol.in_(part), EquityBar.date >= dates[0],
                                     EquityBar.date <= dates[-1])).all()
        if not res:
            continue
        df = pd.DataFrame(res, columns=["s", "d", "o", "h", "l", "c", "v"])
        ti = df["d"].map(pos)
        df = df[ti.notna()]
        ti = ti[ti.notna()].astype(int).to_numpy()
        ci = df["s"].map(col).to_numpy()
        for k in ("o", "h", "l", "c", "v"):
            arr[k][ti, ci] = pd.to_numeric(df[k], errors="coerce").to_numpy(dtype=float)
    with np.errstate(invalid="ignore"):
        bad = ~(arr["c"] > 0)
    for k in arr:
        arr[k][bad] = np.nan
    return arr


# ---------------------------------------------------------------- step 2: the panel
def load(session: Session, day: date) -> dict | None:
    from trading_intel.memory.models_equity import EquityBar, EquityProfile

    profs = {p.symbol: p for p in session.execute(select(EquityProfile)).scalars()
             if p.industry and not p.is_etf}
    spy = session.execute(select(EquityBar.date, EquityBar.close).where(
        EquityBar.symbol == BENCH, EquityBar.date >= HISTORY_START, EquityBar.date <= day)
        .order_by(EquityBar.date)).all()
    if len(spy) < 300:
        return None
    # 2026-12-03: the last date must be one most stocks have - a lone SPY bar (intraday pull, early ETF row) would
    # make every stock look stale. Trailing dates with < half the best day's bar count are dropped.
    cnt = dict(session.execute(select(EquityBar.date, func.count()).where(EquityBar.date >= spy[-6][0],
                                                                         EquityBar.date <= day)
                               .group_by(EquityBar.date)).all())
    top = max(cnt.values()) if cnt else 0
    while len(spy) > 300 and cnt.get(spy[-1][0], 0) < 0.5 * top:
        spy = spy[:-1]
    dates = [d for d, _ in spy]
    with_bar = {s for (s,) in session.execute(select(EquityBar.symbol).where(EquityBar.date == dates[-1])
                                              .distinct()).all()}
    syms = sorted(s for s in profs if s in with_bar and s != BENCH)
    if not syms:
        return None
    arr = panel(session, syms, dates)
    return {"dates": dates, "syms": syms, "bench": np.array([c for _, c in spy], dtype=float),
            "name": [profs[s].name for s in syms], "sector": [profs[s].sector for s in syms],
            "industry": [profs[s].industry for s in syms], **arr}


# ---------------------------------------------------------------- step 3: the maths for one set of columns
def analyse(dates: list[date], o: np.ndarray, h: np.ndarray, lo: np.ndarray, c: np.ndarray, v: np.ndarray,
            bench: np.ndarray, wbench: np.ndarray) -> dict:
    wd, w = S.to_weekly(dates, o, h, lo, c, v)
    sw = S.score(w["c"], w["h"], w["v"], wbench, daily=False)
    st = S.stages(w["c"], sw)
    sd = S.score(c, h, v, bench, daily=True)
    return {"wd": wd, "w": w, "sw": sw, "st": st, "sd": sd}


def _row_now(a: dict, j: int, c: np.ndarray) -> dict:
    """Table numbers for column j (stock or group) as of the last day / week so far."""
    sw, st, sd, w = a["sw"], a["st"], a["sd"], a["w"]
    wc = w["c"][:, j]
    lastc = c[-1, j]
    prev_d = c[-2, j] if c.shape[0] > 1 else np.nan
    with np.errstate(all="ignore"):
        chg1 = lastc / prev_d - 1
        chgw = wc[-1] / wc[-2] - 1 if len(wc) > 1 else np.nan
        nxt = st["next"][-1, j]
        pct_next = nxt / lastc - 1
    ws, ds = int(sw["score"][-1, j]), int(sd["score"][-1, j])
    ws0 = int(sw["score"][-2, j]) if len(wc) > 1 else -1
    ds0 = int(sd["score"][-2, j]) if c.shape[0] > 1 else -1
    return {"close": _r(lastc), "chg1": _r(chg1 * 100, 2), "chgw": _r(chgw * 100, 2),
            "stage": st["label"][-1, j] or None, "stage_n": int(st["stage"][-1, j]), "weeks": int(st["weeks"][-1, j]),
            "sw": ws if ws >= 0 else None, "sw_chg": (ws - ws0) if ws >= 0 and ws0 >= 0 else None,
            "sd": ds if ds >= 0 else None, "sd_chg": (ds - ds0) if ds >= 0 and ds0 >= 0 else None,
            "mrs": _r(sw["mrs"][-1, j], 2),
            "mrs_chg": _r(sw["mrs"][-1, j] - sw["mrs"][-2, j], 2) if len(wc) > 1 else None,
            "next": _r(nxt), "pct_next": _r(pct_next * 100, 1),
            "checks": [bool(x) for x in sw["checks"][:, -1, j]]}


def _series(a: dict, j: int, dates: list[date], o, h, lo, c, v) -> dict:  # noqa: ANN001
    """Chart data for one column: weekly (last W_SHOW + W_PAD closes) and daily (last D_SHOW + D_PAD closes);
    vpad = the volumes just before the window so the 10-week / 50-day volume average starts on the first bar."""
    w, sw, st, sd = a["w"], a["sw"], a["st"], a["sd"]
    nw, nd = len(a["wd"]), len(dates)
    w0, d0 = max(0, nw - W_SHOW), max(0, nd - D_SHOW)
    wp, dp = max(0, w0 - W_PAD), max(0, d0 - D_PAD)
    return {
        "w": {"o": _arr(w["o"][w0:, j]), "h": _arr(w["h"][w0:, j]), "l": _arr(w["l"][w0:, j]),
              "c": _arr(w["c"][w0:, j]), "v": _arr(w["v"][w0:, j], 0), "pad": _arr(w["c"][wp:w0, j]),
              "vpad": _arr(w["v"][max(0, w0 - VMA_W + 1):w0, j], 0),
              "mrs": _arr(sw["mrs"][w0:, j], 2), "sc": _iarr(sw["score"][w0:, j]),
              "st": [x or "" for x in st["label"][w0:, j]], "nx": _arr(st["next"][w0:, j]),
              "hi13": _arr(sw["hi13"][w0:, j]), "lo13": _arr(sw["lo13"][w0:, j])},
        "d": {"o": _arr(o[d0:, j]), "h": _arr(h[d0:, j]), "l": _arr(lo[d0:, j]), "c": _arr(c[d0:, j]),
              "v": _arr(v[d0:, j], 0), "pad": _arr(c[dp:d0, j]), "vpad": _arr(v[max(0, d0 - VMA_D + 1):d0, j], 0),
              "mrs": _arr(sd["mrs"][d0:, j], 2),
              "sc": _iarr(sd["score"][d0:, j])},
    }


# ---------------------------------------------------------------- the run
def run(session: Session, settings: Any = None, *, day: date | None = None, client: Any = None,  # noqa: ANN401, C901, PLR0912, PLR0915
        profiles: bool = True, history: bool = False, out_dir: Path | None = None, etfs: bool = True,
        etf_src: Any = None) -> dict:
    from trading_intel.memory.models_compass import CompassDaily

    bound = log.bind(correlation_id=uuid.uuid4().hex, job="stage_scan")
    day = day or eastern_today()
    if not is_trading_session(day) and not history:
        bound.info("stage_scan.skip_non_session", day=str(day))
        return {"skipped": True}
    prof, etf_pull = None, None

    def _client() -> Any:  # noqa: ANN401
        nonlocal client
        if client is None:
            from trading_intel.clients.cvforge import CVForgeClient
            from trading_intel.config import get_settings

            client = CVForgeClient(settings or get_settings(), timeout=60.0)
        return client

    if profiles:
        try:
            prof = fill_profiles(session, _client(), day)
        except Exception as exc:  # noqa: BLE001 - names / groups already stored still work
            session.rollback()
            prof = {"error": str(exc)[:160]}
            bound.warning("stage_scan.profiles_failed", error=str(exc)[:200])
    if etfs:                                         # ETF bars + weekly holdings (equity/stage_etfs.py)
        from trading_intel.equity import stage_etfs

        try:
            if etf_src is None:
                from trading_intel.clients.equity_data import EquityDataSource

                etf_src = EquityDataSource(_client())
            etf_pull = stage_etfs.collect(session, etf_src, day)
        except Exception as exc:  # noqa: BLE001 - stored ETF bars still work
            session.rollback()
            etf_pull = {"error": str(exc)[:160]}
            bound.warning("stage_scan.etf_pull_failed", error=str(exc)[:200])
    p = load(session, day)
    if p is None:
        return {"skipped": "no_bars"}
    dates, syms = p["dates"], p["syms"]
    o, h, lo, c, v, bench = p["o"], p["h"], p["l"], p["c"], p["v"], p["bench"]
    _, wb = S.to_weekly(dates, *(bench[:, None],) * 4, np.ones((len(dates), 1)))
    wbench = wb["c"][:, 0]
    a = analyse(dates, o, h, lo, c, v, bench, wbench)
    wd = a["wd"]
    liq = S.liquid(c, v)
    liq_now = liq[-1]
    ok_now = liq_now & (a["sw"]["score"][-1] >= 0)
    dv20 = np.nanmean(np.where(np.isfinite(c[-20:]) & np.isfinite(v[-20:]), c[-20:] * v[-20:], np.nan), axis=0)

    # ---- groups
    ind = np.array([x or "" for x in p["industry"]], dtype=object)
    names = sorted(g for g in set(ind) if g and int((liq_now & (ind == g)).sum()) >= MIN_GROUP)
    ga: dict[str, np.ndarray] = {k: np.full((len(dates), len(names)), np.nan) for k in ("o", "h", "l", "c", "v", "n")}
    members: dict[str, np.ndarray] = {}
    for k, g in enumerate(names):
        cols = np.where(ind == g)[0]
        members[g] = cols
        gl = S.group_line(o[:, cols], h[:, cols], lo[:, cols], c[:, cols], v[:, cols], liq[:, cols], MIN_GROUP)
        for f in ga:
            ga[f][:, k] = gl[f]
    gan = analyse(dates, ga["o"], ga["h"], ga["l"], ga["c"], ga["v"], bench, wbench) if names else None

    # ---- weekly breadth (stocks liquid at each week's last session): all stocks, per group, per sector
    wset = set(wd)
    ends = [i for i, d in enumerate(dates) if d in wset]
    lw = liq[ends]
    ssc, wc_, ma30 = a["sw"]["score"], a["w"]["c"], a["sw"]["slow"]
    valid = lw & (ssc >= 0)
    with np.errstate(invalid="ignore"):
        good6, above30 = valid & (ssc >= 6), valid & (wc_ > ma30)

    def share(cols: np.ndarray | None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        vv = valid if cols is None else valid[:, cols]
        g6 = good6 if cols is None else good6[:, cols]
        a3 = above30 if cols is None else above30[:, cols]
        n = vv.sum(axis=1).astype(float)
        with np.errstate(all="ignore"):
            return np.where(n > 0, 100 * g6.sum(axis=1) / n, np.nan), np.where(n > 0, 100 * a3.sum(axis=1) / n, np.nan), n

    m6, m30, mn = share(None)
    need = max(10.0, 0.5 * float(mn.max())) if mn.size else 10.0     # breadth starts once half today's count is scored
    first_w = int(np.argmax(mn >= need)) if (mn >= need).any() else len(wd) - 1

    # ---- group table + rank per week
    g_rows, g_series, rating_w = [], {}, None
    if names:
        gsw, gst = gan["sw"], gan["st"]
        g6 = np.full((len(wd), len(names)), np.nan)
        g30 = np.full((len(wd), len(names)), np.nan)
        gn = np.zeros((len(wd), len(names)))
        for k, g in enumerate(names):
            g6[:, k], g30[:, k], gn[:, k] = share(members[g])
        rating_w, rank_w = S.rate_rank(gsw["score"], gsw["mrs"], g6)
        n_ranked = int(np.isfinite(rank_w[-1]).sum())
        for k, g in enumerate(names):
            r = _row_now(gan, k, ga["c"])
            cols = members[g]
            secs = [p["sector"][i] for i in cols if liq_now[i] and p["sector"][i]]
            gid = slug(g)
            r.update({"id": gid, "name": g, "sector": max(set(secs), key=secs.count) if secs else None,
                      "n": int(liq_now[cols].sum()), "pct6": _r(g6[-1, k], 1), "pct30": _r(g30[-1, k], 1),
                      "rating": _r(rating_w[-1, k], 1), "rank": _i(rank_w[-1, k]), "of": n_ranked,
                      "rank_chg": _i(rank_w[-2, k] - rank_w[-1, k]) if len(wd) > 1 else None,
                      "dv": _r(np.nansum(dv20[cols][liq_now[cols]]), 0)})
            r["hist"] = [{"wk": wd[t].isoformat(), "mrs": _r(gsw["mrs"][t, k], 2),
                          "sw": _i(gsw["score"][t, k]) if gsw["score"][t, k] >= 0 else None,
                          "stage": gst["label"][t, k] or None, "rank": _i(rank_w[t, k])}
                         for t in range(len(wd) - 1, max(-1, len(wd) - 6), -1)]
            g_rows.append(r)
            s = _series(gan, k, dates, ga["o"], ga["h"], ga["l"], ga["c"], ga["v"])
            s["b"] = {"p6": _arr(g6[first_w:, k], 1), "p30": _arr(g30[first_w:, k], 1),
                      "rank": [_i(x) for x in rank_w[max(0, len(wd) - W_SHOW):, k]]}
            g_series[gid] = s
        g_rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0))

    # ---- stock table
    gid_of = {g: slug(g) for g in names}
    s_rows, member_rows = [], {}
    for j in np.where(ok_now)[0]:
        r = _row_now(a, int(j), c)
        g = ind[j] or None
        r.update({"sym": syms[j], "name": p["name"][j], "sector": p["sector"][j], "group": g,
                  "gid": gid_of.get(g), "dv": _r(dv20[j], 0)})
        s_rows.append(r)
        if g in gid_of:
            member_rows.setdefault(gid_of[g], []).append(int(j))
    s_rows.sort(key=lambda r: (-(r["sw"] or -1), -(r["mrs"] or -1e9)))

    # ---- sector breadth now
    sec = np.array([x or "" for x in p["sector"]], dtype=object)
    sectors = []
    for sname in sorted(set(sec) - {""}):
        cols = np.where(sec == sname)[0]
        s6, s30, sn = share(cols)
        if sn[-1] >= 10:
            sectors.append({"name": sname, "n": int(sn[-1]), "pct6": _r(s6[-1], 1), "pct30": _r(s30[-1], 1),
                            "pct6_4w": _r(s6[-5], 1) if len(s6) > 4 else None})
    sectors.sort(key=lambda r: -(r["pct6"] or 0))

    # ---- breadth extras: BPI, % above 20/50/150/200-day, sector splits, rating heatmap (stage_scan_breadth.py)
    from trading_intel.scheduler.jobs import stage_scan_breadth

    try:
        brd = stage_scan_breadth.build({
            "dates": dates, "wd": wd, "ends": ends, "first_w": first_w, "o": o, "h": h, "lo": lo, "c": c, "v": v,
            "liq": liq, "a": a, "sec": sec, "names": names, "rating_w": rating_w, "gid_of": gid_of,
            "bench": bench, "wbench": wbench})
    except Exception as exc:  # noqa: BLE001 - the scan still ships without the extras
        bound.warning("stage_scan.breadth_extras_failed", error=str(exc)[:200])
        brd = {"error": str(exc)[:160]}

    # ---- ETFs tab (scheduler/jobs/stage_scan_etf.py)
    etf = {"rows": [], "cats": [], "hold": {}, "series": {}, "files": {}, "db_rows": []}
    if etfs:
        from trading_intel.scheduler.jobs import stage_scan_etf

        try:
            etf = stage_scan_etf.build(session, day, {
                "dates": dates, "wd": wd, "ends": ends, "first_w": first_w, "bench": bench, "wbench": wbench,
                "syms": syms, "a": a, "valid": valid, "good6": good6, "above30": above30, "ok_now": ok_now,
                "o": o, "h": h, "l": lo, "c": c, "v": v}, history=history)
        except Exception as exc:  # noqa: BLE001 - the stock / group scan still ships
            session.rollback()
            bound.warning("stage_scan.etf_build_failed", error=str(exc)[:200])
            etf["error"] = str(exc)[:160]

    # ---- compass_daily (today's row; --history: every past week's last session too)
    want = [len(dates) - 1]
    if history:
        want = sorted(set(want) | {i for i in ends[:-1]})
    wk_of = {i: k for k, i in enumerate(ends)}
    db_rows = []
    for t in want:
        wt = wk_of.get(t, len(ends) - 1)
        for j in np.where(liq[t] & (a["sw"]["score"][wt] >= 0))[0]:
            db_rows.append({"symbol": syms[j], "date": dates[t], "sa_w": int(a["sw"]["score"][wt, j]),
                            "sa_d": int(a["sd"]["score"][t, j]) if a["sd"]["score"][t, j] >= 0 else None,
                            "sa_stage": a["st"]["label"][wt, j] or None, "sa_mrs": _r(a["sw"]["mrs"][wt, j], 2),
                            "sa_next": _r(a["st"]["next"][wt, j])})
    db_rows += etf["db_rows"]
    n_db = store.upsert(session, CompassDaily, db_rows, ["symbol", "date"], commit=False, chunk=1000)
    session.commit()

    # ---- 2026-12-14 (cockpit clean-up Part B): "changed stage today" = today's stage differs from the previous
    # session's stored sa_stage (compass_daily, the same rule). Rows get stage_was; the page shows a chip + filter.
    if len(dates) > 1:
        from sqlalchemy import select as _sel

        prev = dict(session.execute(_sel(CompassDaily.symbol, CompassDaily.sa_stage).where(
            CompassDaily.date == dates[-2], CompassDaily.sa_stage.isnot(None))).all())
        for r in [*s_rows, *(etf.get("rows") or [])]:
            was = prev.get(r.get("sym"))
            if was and r.get("stage") and was != r["stage"]:
                r["stage_was"] = was

    # ---- files
    folder = out_dir or COCKPIT_DATA
    (folder / "stages").mkdir(parents=True, exist_ok=True)
    built = eastern_now().isoformat(timespec="seconds")
    wk_dates = [d.isoformat() for d in wd]
    head = {"asof": dates[-1].isoformat(), "built": built, "week": wd[-1].isoformat(),
            "checks": list(S.CHECKS_W), "stage_txt": {str(k): v for k, v in STAGE_TXT.items()},
            "rules": {"min_price": S.MIN_PRICE, "min_dv": S.MIN_DV, "min_group": MIN_GROUP}}
    main = {**head, "n_stocks": len(s_rows), "n_groups": len(g_rows), "profiles": prof,
            "market": {"weeks": wk_dates[first_w:], "p6": _arr(m6[first_w:], 1), "p30": _arr(m30[first_w:], 1),
                       "n": [int(x) for x in mn[first_w:]]},
            "sectors": sectors, "groups": g_rows, "stocks": s_rows, "breadth": brd,
            "etfs": etf["rows"], "etf_cats": etf["cats"], "etf_hold": etf["hold"], "etf_pull": etf_pull,
            "etf_error": etf.get("error"), "etf_no_holdings": etf.get("no_holdings")}
    gser = {**head, "wdates": wk_dates[-W_SHOW:], "ddates": [d.isoformat() for d in dates[-D_SHOW:]],
            "bweeks": wk_dates[first_w:], "series": g_series}
    _dump(folder / "stages.json", main)
    _dump(folder / "stages_g.json", gser)
    eser = {**head, "wdates": wk_dates[-W_SHOW:], "ddates": [d.isoformat() for d in dates[-D_SHOW:]],
            "bweeks": wk_dates[first_w:], "series": etf["series"]}
    _dump(folder / "stages_e.json", eser)
    keep = set()
    for fid, payload in etf["files"].items():
        _dump(folder / "stages" / f"{fid}.json", {**head, "wdates": wk_dates[-W_SHOW:],
                                                   "ddates": [d.isoformat() for d in dates[-D_SHOW:]], **payload})
        keep.add(f"{fid}.json")
    for gid, cols in member_rows.items():
        payload = {**head, "wdates": wk_dates[-W_SHOW:], "ddates": [d.isoformat() for d in dates[-D_SHOW:]],
                   "stocks": {syms[j]: _series(a, j, dates, o, h, lo, c, v) for j in cols}}
        _dump(folder / "stages" / f"{gid}.json", payload)
        keep.add(f"{gid}.json")
    for old in (folder / "stages").glob("*.json"):
        if old.name not in keep:
            old.unlink()
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "stages.html")
    res = {"asof": dates[-1].isoformat(), "stocks": len(s_rows), "groups": len(g_rows), "db_rows": n_db,
           "profiles": prof, "top": [g["name"] for g in g_rows[:5]], "etfs": len(etf["rows"]), "etf_pull": etf_pull}
    bound.info("stage_scan.done", **res)
    return res


def _dump(path: Path, obj: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="stage_scan", description="stage scan: scores, stages, groups -> stages.html")
    ap.add_argument("--day", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date())
    ap.add_argument("--history", action="store_true", help="also write every past week's last session to compass_daily")
    ap.add_argument("--no-profiles", action="store_true", help="skip the FMP screener call (names / groups)")
    ap.add_argument("--no-etfs", action="store_true", help="skip the ETF bars / holdings pull and the ETFs tab")
    a = ap.parse_args(argv)
    s = get_settings()
    with make_session_factory(s)() as session:
        print(run(session, s, day=a.day, profiles=not a.no_profiles, history=a.history, etfs=not a.no_etfs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
