#!/usr/bin/env python
"""charts_feed.py - 2026-12-22, Claude for Mithil. Files for the flip-through charts page (cockpit :8899/charts.html).

[stated] Mithil 12/22: "goal is to create tc2000 here so i dont need to pay money", "go for all" (plan: project doc
claude/live-scan-charts-plan-20261222.md). Every NYSE + Nasdaq common stock and the Stages funds, ~5,400 names.

Writes under scripts/cvxmap/data/:
  charts.html, charts.js, charts_formula.js, lwc.js     the page (copied from scripts/cvxmap/)
  charts/index.json     one column list per number (price, day move, volume vs normal, company size, float, strength ...),
                        the hits of every scan in trading_intel/scans/registry.py, the group table and what each fund holds
  charts/s/<SYM>.json   one chart: ~2 years of days, ~15 years of weeks, option walls, next earnings
  charts/h4/<SYM>.json  4-hour bars of stocks without options (the others are in stock/<SYM>.json, written by stock_feed)
  charts/pack.bin.gz    the last PACK_DAYS days of every stock, for formulas typed on the page
Reads equity_bars, equity_bars_week_old, equity_profiles, short_interest_snapshots, oi_chain_daily, compass_daily,
earnings_events, etf_holdings, and the 4-hour bars stock_feed keeps in stock/<SYM>.json. Only vendor call: 4-hour bars
of the ~1,500 stocks without options (a few days a night, like stock_feed). No database write.
Stages: one rule on weekly, daily and 4-hour bars (trading_intel/scans/stages.py). Descriptors only (rule 4).

RUN: called at the end of stock_feed (DSM "TI compass late", no new task). By hand: run_script.sh charts_feed
    python scripts/charts_feed.py --date 2026-12-21 --limit 200
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from trading_intel.scans import fields as F  # noqa: E402
from trading_intel.scans.formula import Bars, compile_formula, shift  # noqa: E402
from trading_intel.scans import stages as ST  # noqa: E402
from trading_intel.scans.registry import FIELDS, SCANS  # noqa: E402

DATA = Path(os.environ.get("CHARTS_FEED_DIR") or HERE / "cvxmap" / "data")      # env: dry runs elsewhere
PAGE = ("charts.html", "charts.js", "charts_formula.js", "lwc.js")
PACK_DAYS, DAY_BARS, WEEK_BARS, CHUNK = 280, 520, 800, 300
EPOCH = date(1970, 1, 1)


# ---------------------------------------------------------------- small helpers
def tidy(a: np.ndarray) -> np.ndarray:
    """4 decimals, 2 from $1,000 up: the page keeps prices in 32 bits, so both sides work on the same numbers."""
    with np.errstate(invalid="ignore"):
        return np.where(np.abs(a) >= 1000, np.round(a, 2), np.round(a, 4))


def col(a: np.ndarray, n: int = 2) -> list:
    out = []
    for x in np.asarray(a, dtype=float).tolist():
        out.append(None if x != x or abs(x) == float("inf") else (round(x) if n == 0 else round(x, n)))
    return out


def eday(d: date) -> int:
    return (d - EPOCH).days


def write(path: Path, data: bytes) -> None:
    """Whole file or nothing: the page may be reading while this runs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def js(obj: object) -> bytes:
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()


# ---------------------------------------------------------------- database
def rows(s, sql: str, **p) -> list:  # noqa: ANN001, ANN003
    from sqlalchemy import text

    return s.execute(text(sql), p).all()


def sessions(s, day: date | None) -> list[date]:  # noqa: ANN001
    """Stored sessions up to the newest one most stocks have (SPY's dates, like stage_scan)."""
    got = rows(s, "SELECT date FROM equity_bars WHERE symbol = 'SPY' AND date <= :d ORDER BY date",
               d=day or date(2999, 1, 1))
    ds = [r[0] if isinstance(r[0], date) else date.fromisoformat(r[0]) for r in got]
    if len(ds) < 60:
        return []
    cnt = {str(r[0]): r[1] for r in rows(s, "SELECT date, count(*) FROM equity_bars WHERE date >= :a AND date <= :b "
                                            "GROUP BY date", a=ds[-6], b=ds[-1])}
    top = max(cnt.values())
    while cnt.get(str(ds[-1]), 0) < 0.5 * top:
        ds.pop()
    return ds


def load(s, day: date | None, limit: int | None = None) -> dict | None:  # noqa: ANN001
    from sqlalchemy import select

    from trading_intel.equity.stage_etfs import etfs
    from trading_intel.memory.models_equity import EquityProfile
    from trading_intel.scheduler.jobs.stage_scan import panel

    dates = sessions(s, day)
    if not dates:
        return None
    funds = {e["sym"]: e for e in etfs()}
    prof = {p.symbol: p for p in s.execute(select(EquityProfile)).scalars()}
    s.expunge_all()                  # plain values from here on: a rollback later must not empty them
    have = {r[0] for r in rows(s, "SELECT symbol FROM equity_bars WHERE date = :d", d=dates[-1])}
    stocks = sorted(x for x, p in prof.items() if x in have and x not in funds and not p.is_etf)[:limit]
    syms = stocks + [f for f in funds if f in have]
    return {"dates": dates, "syms": syms, "prof": prof, "funds": funds, **panel(s, syms, dates)}


def extras(s, day: date) -> dict:  # noqa: ANN001
    """Per-symbol facts from the other owner tables; a missing table or an empty one just leaves gaps."""
    out: dict[str, dict] = {}
    since = day - timedelta(days=7)
    q = {
        "short": ("SELECT symbol, short_interest, settlement_date FROM short_interest_snapshots WHERE source = "
                  "'finra_si_all' AND ts = (SELECT max(ts) FROM short_interest_snapshots WHERE source = 'finra_si_all' "
                  "AND ts <= :d)", {"d": day}),
        "walls": ("SELECT symbol, call_wall, put_wall, ts FROM oi_chain_daily WHERE source IN ('convex_eod', 'cvforge_bank') AND ts >= :a "
                  "AND ts < :b ORDER BY ts", {"a": since, "b": day + timedelta(days=1)}),
        "flip": ("SELECT symbol, gex_flip, date FROM compass_daily WHERE date >= :a AND date <= :d AND gex_flip IS NOT "
                 "NULL ORDER BY date", {"a": since, "d": day}),
        "earn": ("SELECT symbol, min(date) FROM earnings_events WHERE date > :d AND date <= :b GROUP BY symbol",
                 {"d": day, "b": day + timedelta(days=100)}),
        "holds": ("SELECT etf, symbol, weight FROM etf_holdings h WHERE as_of = (SELECT max(as_of) FROM etf_holdings x "
                  "WHERE x.etf = h.etf) ORDER BY etf, weight DESC", {}),
    }
    for k, (sql, p) in q.items():
        d: dict = {}
        try:
            for r in rows(s, sql, **p):
                if k == "holds":
                    d.setdefault(r[0], []).append(tuple(r[1:]))
                else:
                    d[r[0]] = tuple(r[1:])
        except Exception as exc:  # noqa: BLE001
            s.rollback()
            print(f"charts_feed.{k}_missing {type(exc).__name__}: {str(exc)[:120]}", flush=True)
        out[k] = d
    return out


class OldWeeks:
    """equity_bars_week_old for the stock asked for, read CHUNK names at a time (all of it would not fit the NAS)."""

    def __init__(self, sf: Callable, syms: Sequence[str]) -> None:
        self.sf, self.syms, self.at = sf, syms, {s: i // CHUNK for i, s in enumerate(syms)}
        self.k, self.d = -1, {}

    def get(self, sym: str, default: Sequence = ()) -> Sequence[tuple]:
        k = self.at.get(sym)
        if k is not None and k != self.k:
            from sqlalchemy import select

            from trading_intel.memory.models_equity import EquityBarWeekOld as W

            self.k, self.d = k, {}
            try:
                with self.sf() as s:
                    for r in s.execute(select(W.symbol, W.week, W.open, W.high, W.low, W.close, W.volume).where(
                            W.symbol.in_(self.syms[k * CHUNK:(k + 1) * CHUNK])).order_by(W.symbol, W.week)):
                        self.d.setdefault(r[0], []).append(tuple(r[1:]))
            except Exception as exc:  # noqa: BLE001 - before migration 0120 the charts start in 2023
                print(f"charts_feed.old_missing {type(exc).__name__}", flush=True)
        return self.d.get(sym, default)


# ---------------------------------------------------------------- stages: one rule, three timeframes
def esec(t: str) -> int:
    """'2026-12-21 13:30' (New York clock) -> the seconds the page uses for the same bar."""
    return eday(date.fromisoformat(t[:10])) * 86400 + int(t[11:13]) * 3600 + int(t[14:16]) * 60


def _h4_file(folder: Path, sym: str) -> list:
    try:
        d = json.loads((folder / f"{sym}.json").read_text(encoding="utf-8"))
        return (d.get("h4") if isinstance(d, dict) else d) or []
    except (OSError, ValueError):
        return []


def hour4(syms: Sequence[str], day: date, settings: object | None) -> tuple[list[int], dict[str, np.ndarray]]:
    """(bar times, {h c v: bars x stocks}) on SPY's 4-hour bars. ``settings`` given = also refresh the stocks no other
    job keeps 4-hour bars for."""
    own = DATA / "charts" / "h4"
    if settings is not None:
        import stock_feed as SFD

        need = [s for s in syms if not (DATA / "stock" / f"{s}.json").exists()]
        old = {s: _h4_file(own, s) for s in need}
        for part in (need[i:i + CHUNK] for i in range(0, len(need), CHUNK)):
            for s, b in SFD.fetch_h4(settings, part, day, {s: old[s] for s in part}).items():
                if b != old[s]:
                    write(own / f"{s}.json", js(b))
        print(f"charts_feed.h4 own={len(need)}", flush=True)

    def bars(s: str) -> list:
        return _h4_file(DATA / "stock", s) or _h4_file(own, s)

    ts = [b[0] for b in bars("SPY") if b[4] and b[0][:10] <= day.isoformat()]
    at = {t: i for i, t in enumerate(ts)}
    a = {k: np.full((len(ts), len(syms)), np.nan) for k in ("h", "c", "v")}
    for j, s in enumerate(syms) if ts else ():
        for b in bars(s):
            i = at.get(b[0])
            if i is not None and b[4]:
                a["h"][i, j], a["c"][i, j], a["v"][i, j] = b[2] or b[4], b[4], b[5] or 0
    return [esec(t) for t in ts], a


def stages(p: dict, settings: object | None = None) -> dict[str, dict]:
    """{W, D, H: {t: bar times, stage, bars, label, next}}; needs SPY. Weekly = the Stages page's own numbers."""
    from trading_intel.equity.sata import to_weekly

    if "SPY" not in p["syms"]:
        return {}
    k, d = p["syms"].index("SPY"), p["dates"]
    wd, w = to_weekly(d, *(p[x] for x in ("o", "h", "l", "c", "v")))
    out = {"W": {"t": [eday(x - timedelta(days=x.weekday())) * 86400 for x in wd],
                 **ST.run(w["h"], w["c"], w["v"], w["c"][:, k], carry=False)},
           "D": {"t": [eday(x) * 86400 for x in d], **ST.run(p["h"], p["c"], p["v"], p["c"][:, k])}}
    try:
        ht, h = hour4(p["syms"], d[-1], settings)
        if len(ht) > 60:
            out["H"] = {"t": ht, **ST.run(h["h"], h["c"], h["v"], h["c"][:, k])}
    except Exception as exc:  # noqa: BLE001 - weekly and daily still show
        print(f"charts_feed.h4_failed {type(exc).__name__}: {str(exc)[:160]}", flush=True)
    return out


# ---------------------------------------------------------------- weeks, green line
def weeks(dates: Sequence[date], a: dict, j: int, old: Sequence[tuple]) -> list[list]:
    """[Monday, o, h, l, c, v] - the stored old weeks, then weeks made from the daily bars."""
    out = [[w if isinstance(w, date) else date.fromisoformat(w), o, h, lo, c, v or 0] for w, o, h, lo, c, v in old]
    for i in np.flatnonzero(np.isfinite(a["c"][:, j])):
        d = dates[i]
        wk = d - timedelta(days=d.weekday())
        o, h, lo, c, v = (float(a[k][i, j]) for k in ("o", "h", "l", "c", "v"))
        h, lo, v = (h if h == h else c), (lo if lo == lo else c), (v if v == v else 0)
        if out and out[-1][0] == wk:
            w = out[-1]
            w[2], w[3], w[4], w[5] = max(w[2], h), min(w[3], lo), c, w[5] + v
        else:
            out.append([wk, o if o == o else c, h, lo, c, v])
    return out


def months(dates: Sequence[date], a: dict, j: int, old: Sequence[tuple]) -> list[tuple[date, float]]:
    out: dict[tuple, tuple[date, float]] = {}
    for w, _, h, *_ in old:
        d = w if isinstance(w, date) else date.fromisoformat(w)
        k = (d.year, d.month)
        out[k] = (d, max(h or 0, out.get(k, (d, 0))[1]))
    h = a["h"][:, j]
    for i in np.flatnonzero(np.isfinite(h)):
        k = (dates[i].year, dates[i].month)
        out[k] = (dates[i], max(float(h[i]), out.get(k, (dates[i], 0))[1]))
    return [out[k] for k in sorted(out)]


# ---------------------------------------------------------------- the numbers
def facts(p: dict, x: dict) -> dict[str, np.ndarray]:
    """The formula fields (registry.FIELDS), one value per stock."""
    n, syms, a = len(p["syms"]), p["syms"], p
    f = {k: np.full(n, np.nan) for k in FIELDS}
    close = a["c"][-1]
    rsp = syms.index("RSP") if "RSP" in syms else None
    for j, sym in enumerate(syms):
        pr = p["prof"].get(sym)
        old = x["old"].get(sym, ())
        if pr is not None and sym not in p["funds"]:
            if pr.shares_out:
                f["CAP"][j] = pr.shares_out * close[j] / 1e6
            if pr.shares_float:
                f["FLOAT"][j] = pr.shares_float / 1e6
                if sym in x["short"] and x["short"][sym][0] is not None:
                    f["SHORT"][j] = 100 * x["short"][sym][0] / pr.shares_float
            for k, v in (("SALESG", pr.sales_yoy), ("EPSG", pr.eps_yoy)):
                if v is not None:
                    f[k][j] = v
        m = months(p["dates"], a, j, old)
        gl, when = F.green_line(m, p["dates"][-1])
        # known at yesterday's close: a line is only broken once, so today's bar never draws it
        if gl is not None and when is not None:
            f["GL"][j] = gl
        f["ATH"][j] = max((h for _, h in m), default=np.nan)
        wk = [w[4] for w in weeks(p["dates"], a, j, old[-120:])]
        r = F.rwb(wk)
        if r is not None:
            f["RWB"][j] = r
        if rsp is not None:
            c, b = a["c"][-21:, j], a["c"][-21:, rsp]
            if np.isfinite(c).all() and np.isfinite(b).all() and (st := F.strength(c.tolist(), b.tolist())):
                f["RS"][j], f["THRUST"][j] = st
    return f


def table(p: dict, f: dict[str, np.ndarray], b: Bars) -> dict[str, list]:
    """The index columns shown in the list and above the chart."""
    s, a = b.series, b.a
    with np.errstate(all="ignore"):
        c, c1, atr, s50 = a["C"][-1], s("C1")[-1], s("ATR14")[-1], s("AVGC50")[-1]
        pct = lambda k: 100 * (c / shift(a["C"], k)[-1] - 1)  # noqa: E731
        f["X50"] = (c / s50 - 1) / (atr / c)
        return {
            "px": col(c, 4), "chg": col(100 * (c / c1 - 1)), "gap": col(100 * (a["O"][-1] / c1 - 1)),
            "rvol": col(a["V"][-1] / s("AVGV50.1")[-1]), "w1": col(pct(5), 1), "m1": col(pct(21), 1),
            "m3": col(pct(63), 1), "m6": col(pct(126), 1), "dv": col(s("AVGV50")[-1] * c / 1e6, 1),
            "av": col(s("AVGV50")[-1] / 1e3, 0), "atr": col(atr, 4), "s50": col(s50, 4),
            "ti65": col(s("AVGC7")[-1] / s("AVGC65")[-1], 3), "adr": col(s("ADR20")[-1], 1),
            "late": col(100 * (c - a["L"][-1]) / atr, 0), "hi52": col(100 * (c / _nanmax(a["H"][-252:]) - 1), 1),
            "cap": col(f["CAP"], 0), "float": col(f["FLOAT"], 1), "short": col(f["SHORT"], 1),
            "salesg": col(f["SALESG"], 0), "epsg": col(f["EPSG"], 0), "rs": col(f["RS"], 0),
            "thrust": col(f["THRUST"], 0), "x50": col(f["X50"], 1), "gl": col(f["GL"], 4), "ath": col(f["ATH"], 4),
            "rwb": col(f["RWB"], 0),
        }


def _nanmax(a: np.ndarray) -> np.ndarray:
    return np.where(np.isfinite(a), a, -np.inf).max(axis=0)


def order(hits: np.ndarray, t: dict[str, list], sort: str, top: int) -> list[int]:
    down, key = (False, sort[1:]) if sort.startswith("-") else (True, sort)
    v = t[key]
    ok = [int(i) for i in np.flatnonzero(hits)]
    ok.sort(key=lambda i: (v[i] is None, -(v[i] or 0) if down else (v[i] or 0)))
    return ok[:top] if top else ok


def groups(p: dict, x: dict) -> list[dict]:
    at = {s: i for i, s in enumerate(p["syms"])}
    out = []
    for sym, e in p["funds"].items():
        if sym in at and (e.get("lev") or 1) == 1:
            held = [at[h[0]] for h in x["holds"].get(sym, ()) if h[0] in at][:60]
            out.append({"i": at[sym], "cat": e["cat"], "name": e["name"], "holds": held})
    return out


# ---------------------------------------------------------------- build
def build(sf: Callable, day: date | None = None, limit: int | None = None, settings: object | None = None) -> dict:
    from trading_intel.timeutils import eastern_now

    t0 = time.time()
    with sf() as s:
        p = load(s, day, limit)
        if p is None:
            print("charts_feed SKIP: no stored prices", flush=True)
            return {"skipped": "no_bars"}
        x = extras(s, p["dates"][-1])
    x["old"] = OldWeeks(sf, p["syms"])
    x["st"] = stages(p, settings)          # before rounding: the weekly ones equal the stored sa_stage
    for k in ("o", "h", "l", "c"):
        p[k] = tidy(p[k])
    d, syms = p["dates"], p["syms"]
    n = min(PACK_DAYS, len(d))
    b = Bars(*(p[k][-n:] for k in ("o", "h", "l", "c", "v")))
    f = facts(p, x)
    for z, r in x["st"].items():
        f[f"STAGE{z}"], f[f"AGE{z}"] = ST.value(r["stage"][-1]), np.where(r["stage"][-1] > 0, r["bars"][-1], np.nan)
    t = table(p, f, b)
    for z in "WDH":
        t[f"st{z.lower()}"], t[f"ag{z.lower()}"] = col(f[f"STAGE{z}"], 0), col(f[f"AGE{z}"], 0)
    nst = len(syms) - sum(1 for y in syms if y in p["funds"])
    is_stock = np.arange(len(syms)) < nst
    hits = {z.id: order(compile_formula(z.formula).run(b, f) & is_stock, t, z.sort, z.top) for z in SCANS}
    print(f"charts_feed.scans day={d[-1]} names={len(syms)} s={time.time() - t0:.0f} "
          + " ".join(f"{k}={len(v)}" for k, v in hits.items()), flush=True)

    out = DATA / "charts"
    for j, sym in enumerate(syms):
        write(out / "s" / f"{sym}.json", js(one(p, x, j)))
    pack = np.stack([p[k][-n:].T for k in ("o", "h", "l", "c", "v")]).astype("<f4")          # field, stock, day
    write(out / "pack.bin.gz", gzip.compress(pack.tobytes(), 6))
    pr = p["prof"]
    write(out / "index.json", js({
        "day": d[-1].isoformat(), "built": eastern_now().strftime("%Y-%m-%d %H:%M"), "stocks": nst, "days": n,
        "short_day": next((str(v[1])[:10] for v in x["short"].values()), None),
        "s": syms, "name": [(pr[y].name if y in pr else None) or p["funds"].get(y, {}).get("name") or "" for y in syms],
        "ind": [(pr[y].industry or "") if y in pr else "" for y in syms], "t": t,
        "lab": {z: r["label"][-1].tolist() for z, r in x["st"].items()},
        "nxt": {z: col(r["next"][-1], 4) for z, r in x["st"].items()},
        "earn": [str(x["earn"][y][0])[:10] if y in x["earn"] else None for y in syms],
        "scans": [{"id": z.id, "who": z.who, "name": z.name, "f": z.formula, "sort": z.sort, "top": z.top,
                   "note": z.note, "hits": hits[z.id]} for z in SCANS],
        "fields": FIELDS, "groups": groups(p, x)}))
    keep = {f"{y}.json" for y in syms}
    if not limit:
        for old in (out / "s").glob("*.json"):
            if old.name not in keep:
                old.unlink(missing_ok=True)
    copy_page()
    print(f"charts_feed.done names={len(syms)} s={time.time() - t0:.0f}", flush=True)
    return {"day": str(d[-1]), "names": len(syms), "hits": {k: len(v) for k, v in hits.items()}}


def one(p: dict, x: dict, j: int) -> dict:
    sym, d = p["syms"][j], p["dates"]
    ok = np.flatnonzero(np.isfinite(p["c"][:, j]))[-DAY_BARS:]
    fill = {k: np.where(np.isfinite(p[k][ok, j]), p[k][ok, j], p["c"][ok, j]) for k in ("o", "h", "l")}
    w = weeks(d, p, j, x["old"].get(sym, ()))[-WEEK_BARS:]
    out = {"s": sym, "d": {"t": [eday(d[i]) for i in ok], **{k: col(fill[k], 4) for k in ("o", "h", "l")},
                           "c": col(p["c"][ok, j], 4), "v": col(np.nan_to_num(p["v"][ok, j]), 0)},
           "w": {"t": [eday(r[0]) for r in w], **{k: col(tidy(np.array([r[i] for r in w], dtype=float)), 4)
                                                 for i, k in ((1, "o"), (2, "h"), (3, "l"), (4, "c"))},
                 "v": col(np.array([r[5] for r in w], dtype=float), 0)}}
    out["st"] = {z: ST.runs(r["t"], r["stage"][:, j]) for z, r in x["st"].items()}
    wl, fl = x["walls"].get(sym), x["flip"].get(sym)
    if wl:
        out["wall"] = [wl[0], wl[1], str(wl[2])[:10]]
    if fl:
        out["flip"] = [fl[0], str(fl[1])[:10]]
    return out


def copy_page() -> None:
    for name in PAGE:
        src = HERE / "cvxmap" / name
        dst = DATA / name
        if src.exists() and (not dst.exists() or dst.read_bytes() != src.read_bytes()):
            write(dst, src.read_bytes())


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--date", type=date.fromisoformat)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--no-h4", action="store_true", help="no vendor calls")
    ap.add_argument("--page-only", action="store_true", help="copy the page files, build nothing")
    a = ap.parse_args()
    if a.page_only:
        copy_page()
        return 0
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    sys.path.insert(0, str(HERE))
    st = get_settings()
    build(make_session_factory(st), a.date, a.limit, None if a.limit or a.no_h4 else st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
