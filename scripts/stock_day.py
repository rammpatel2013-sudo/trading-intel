#!/usr/bin/env python3
"""stock_day.py - created 2026-12-20. Stock page "Today + tomorrow" view (nightly), one file per active name.

Mithil 12/19-12/20, after the Bullflow NOW screen ("can we add this kind of view for equity?" -> "Yes";
"build it nightly first ... live every 5 minutes later?" -> "yes"). For every name that traded real option size
today (tape >= $1M) plus the watchlist, writes ``<stock dir>/day/<SYM>.json`` for the Stock page:

  * today's 5-minute price path (FMP via CVForge; falls back to the tape's own stock price per 5 minutes),
  * net call premium and net put premium through the day (bought minus sold, tape >= $25k prints, deep
    in-the-money stock-tied trades left out),
  * the biggest trades of the day as chart markers (time, strike, call/put, expiry, bought/sold, $),
  * tomorrow's levels: gamma flip (compass_daily), call wall / put wall (oi_chain_daily, the Stock page's own),
    one normal day's move from 30-day IV, and a plain levels plan (trim / buy-the-dip zone / quick stop /
    floor) - a reading of the levels, NOT a tested rule,
  * a gamma heatmap strike x expiry from tonight's close book (calls +, puts -: assumed dealer side) with the
    change from the session before.

Missing on purpose (we do not collect them): option sweeps (the tape never marks one) and dark-pool price
levels. Reads existing tables only (compass_daily, oi_chain_daily, oi_chain_eod, tas_prints); writes files
only, no table. Descriptor only (rule 4).

Run (NAS):  bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh stock_day
Flags: --date YYYY-MM-DD  --symbols NOW,MU  --limit N  --no-bars (no vendor calls)
"""
# ruff: noqa: E501, ANN401, N803, N806

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

DIR = Path(os.environ.get("STOCK_FEED_DIR") or HERE / "cvxmap" / "data" / "stock") / "day"
MIN_TAPE = 1_000_000  # a name joins when today's option tape is at least this much ($)
MAX_NAMES = 450
BIG_MIN = 250_000  # a trade gets a chart marker from this size ($)
BIG_N = 8
DEEP_ITM = 0.30  # puts 30%+ above / calls 30%+ below the stock = stock-tied, left out of the lines
HEAT_EXP = 6  # nearest expiries in the heatmap
HEAT_SPAN = 0.12  # strikes within 12% of the close
HEAT_ROWS = 15
BARS_PER_MIN = 300  # CVForge calls per minute for the 5-minute bars


# ---------------------------------------------------------------- pure pieces
def fnum(x: object, n: int = 2) -> float | None:
    try:
        v = float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else round(v, n)


def slot(ts: datetime) -> str:
    """5-minute slot of a time, 'HH:MM' (09:30, 09:35, ...)."""
    m = (ts.hour * 60 + ts.minute) // 5 * 5
    return f"{m // 60:02d}:{m % 60:02d}"


def stock_tied(strike: float, cp: str, spot: float | None) -> bool:
    if not spot:
        return False
    return (cp == "P" and strike >= spot * (1 + DEEP_ITM)) or (
        cp == "C" and strike <= spot * (1 - DEEP_ITM)
    )


def prem_lines(prints: Sequence[dict]) -> dict[str, Any]:
    """Net call / net put premium through the day ($M, running total per 5-minute slot) + day totals.
    Bought adds, sold subtracts, side-unknown left out of the lines (counted in the totals)."""
    by: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    tot = {
        "call_buy": 0.0,
        "call_sell": 0.0,
        "put_buy": 0.0,
        "put_sell": 0.0,
        "unknown": 0.0,
        "tied": 0.0,
    }
    for p in prints:
        if not "09:30" <= p["ts"].strftime("%H:%M") < "16:00":
            continue
        if stock_tied(p["strike"], p["cp"], p.get("spot")):
            tot["tied"] += p["notional"]
            continue
        side = p.get("side")
        if side not in ("buy", "sell"):
            tot["unknown"] += p["notional"]
            continue
        k = ("call_" if p["cp"] == "C" else "put_") + side
        tot[k] += p["notional"]
        sgn = 1.0 if side == "buy" else -1.0
        by[slot(p["ts"])][0 if p["cp"] == "C" else 1] += sgn * p["notional"]
    rows, c, q = [], 0.0, 0.0
    for s in sorted(by):
        c += by[s][0]
        q += by[s][1]
        rows.append([s, round(c / 1e6, 3), round(q / 1e6, 3)])
    return {"lines": rows, "totals": {k: round(v / 1e6, 3) for k, v in tot.items()}}


def big_trades(prints: Sequence[dict], n: int = BIG_N, floor: float = BIG_MIN) -> list[list]:
    """The day's biggest single trades (not stock-tied) as [HH:MM, strike, C/P, expiry, side, $M, stock price]."""
    keep = [
        p
        for p in prints
        if p["notional"] >= floor and not stock_tied(p["strike"], p["cp"], p.get("spot"))
    ]
    keep.sort(key=lambda p: -p["notional"])
    return [
        [
            p["ts"].strftime("%H:%M"),
            fnum(p["strike"]),
            p["cp"],
            p["expiry"].isoformat() if hasattr(p["expiry"], "isoformat") else str(p["expiry"]),
            p.get("side") or "unknown",
            round(p["notional"] / 1e6, 2),
            fnum(p.get("spot")),
        ]
        for p in keep[:n]
    ]


def bars_from_tape(prints: Sequence[dict]) -> list[list]:
    """Fallback price path: the tape's stock price, last one per 5-minute slot, as [HH:MM, o, h, l, c]."""
    by: dict[str, list[float]] = defaultdict(list)
    for p in sorted(prints, key=lambda p: p["ts"]):
        if p.get("spot"):
            by[slot(p["ts"])].append(p["spot"])
    return [[s, fnum(v[0]), fnum(max(v)), fnum(min(v)), fnum(v[-1])] for s, v in sorted(by.items())]


def plan(
    close: float,
    flip: float | None,
    call_wall: float | None,
    put_wall: float | None,
    em: float | None,
) -> dict[str, Any]:
    """Tomorrow's levels in plain words (a reading of the levels, not a tested rule).

    support = the nearest of flip / put wall under the close; trim = the call wall (if above);
    buy-the-dip zone = support to support + 0.3 normal moves; quick stop = 0.25 normal moves under the
    support; floor = the next support down (or one normal move under the stop)."""
    e = em or close * 0.02
    sup = sorted([x for x in (flip, put_wall) if x and x < close], reverse=True)
    out: dict[str, Any] = {"em": fnum(e), "above_flip": bool(flip and close >= flip)}
    if call_wall and call_wall > close:
        out["trim"] = [fnum(call_wall - 0.25 * e), fnum(call_wall + 0.25 * e)]
    if sup:
        s = sup[0]
        out["dip"] = [fnum(s), fnum(min(s + 0.3 * e, close))]
        out["stop"] = fnum(s - 0.25 * e)
        out["floor"] = (
            fnum(sup[1]) if len(sup) > 1 and sup[1] < s - 0.25 * e else fnum(s - 1.25 * e)
        )
    if flip and close < flip:
        out["say"] = (
            f"Under the gamma flip {flip:,.2f}: dealers add to moves. No dip-buy edge from the levels; "
            f"a close back over {flip:,.2f} is the first sign that changes."
        )
    elif sup and flip:
        out["say"] = (
            f"Over the gamma flip: dealers calm moves. Dips into {out['dip'][0]:,.2f}-{out['dip'][1]:,.2f} "
            f"are where the levels sit; under {out['stop']:,.2f} that reading is wrong."
        )
    elif sup:
        out["say"] = (
            f"No gamma flip in our data. Dips into {out['dip'][0]:,.2f}-{out['dip'][1]:,.2f} are where the "
            f"levels sit; under {out['stop']:,.2f} that reading is wrong."
        )
    else:
        out["say"] = "No support level under the price in our data."
    return out


def heatmap(today: Sequence[dict], prev: Sequence[dict], close: float) -> dict[str, Any] | None:
    """Gamma by strike x expiry ($ of stock per 1% move, calls +, puts -: assumed dealer side) from tonight's
    close book, nearest HEAT_EXP expiries, strikes within HEAT_SPAN of the close; chg = % change vs the
    session before (same strike and expiry; None when it was not there)."""

    def grid(rows: Sequence[dict]) -> dict[tuple, float]:
        g: dict[tuple, float] = defaultdict(float)
        for r in rows:
            if r.get("gxoi") is None:
                continue
            g[(r["expiry"], float(r["strike"]))] += (
                (1 if r["cp"] == "C" else -1) * float(r["gxoi"]) * 100 * close * close * 0.01
            )
        return g

    gt, gp = grid(today), grid(prev)
    if not gt:
        return None
    exps = sorted({e for e, _ in gt})[:HEAT_EXP]
    ks = sorted({k for e, k in gt if e in exps and abs(k / close - 1) <= HEAT_SPAN})
    if not ks:
        return None
    if len(ks) > HEAT_ROWS:  # keep the rows nearest the close
        ks = sorted(sorted(ks, key=lambda k: abs(k - close))[:HEAT_ROWS])
    ks = ks[::-1]  # high strikes on top
    g = [[fnum(gt.get((e, k)), 0) for e in exps] for k in ks]
    chg = []
    for k in ks:
        row = []
        for e in exps:
            a, b = gt.get((e, k)), gp.get((e, k))
            row.append(fnum((a - b) / abs(b) * 100, 0) if a is not None and b else None)
        chg.append(row)
    return {"exp": [e.isoformat() for e in exps], "k": ks, "g": g, "chg": chg}


def one_day_move(close: float, iv30: float | None) -> float | None:
    return fnum(close * iv30 / math.sqrt(252), 3) if close and iv30 else None


def next_session(day: date) -> date:
    from trading_intel.timeutils import is_trading_session

    d = day + timedelta(days=1)
    while not is_trading_session(d):
        d += timedelta(days=1)
    return d


# ---------------------------------------------------------------- database
def _rows(s: Any, sql: str, **params: Any) -> list[dict]:
    from sqlalchemy import text

    res = s.execute(text(sql), params)
    keys = list(res.keys())
    return [dict(zip(keys, r, strict=True)) for r in res.fetchall()]


def latest_day(s: Any) -> date:
    return _rows(s, "SELECT max(date) d FROM compass_daily WHERE opt_oi IS NOT NULL")[0]["d"]


def pick(
    s: Any, day: date, watch: Sequence[str], symbols: Sequence[str] | None, limit: int | None
) -> list[str]:
    """Names with a compass row on the day that traded >= MIN_TAPE of options today, biggest first, + watchlist."""
    if symbols:
        return [x.strip().upper() for x in symbols if x.strip()]
    tape = _rows(
        s,
        "SELECT root, sum(notional) n FROM tas_prints WHERE trade_date = :d GROUP BY root "
        "HAVING sum(notional) >= :m ORDER BY 2 DESC",
        d=day,
        m=MIN_TAPE,
    )
    have = {
        r["symbol"]
        for r in _rows(
            s, "SELECT symbol FROM compass_daily WHERE date = :d AND close IS NOT NULL", d=day
        )
    }
    out = [r["root"] for r in tape if r["root"] in have]
    out += [w for w in watch if w in have and w not in out]
    out = out[:MAX_NAMES]
    return out[:limit] if limit else out


def read(s: Any, syms: list[str], day: date) -> dict[str, Any]:
    d0 = datetime.combine(day, datetime.min.time())
    comp = {
        r["symbol"]: r
        for r in _rows(
            s,
            "SELECT symbol, close, gex_flip, iv30 FROM compass_daily "
            "WHERE date = :d AND symbol = ANY(:x)",
            d=day,
            x=syms,
        )
    }
    walls = {}
    for r in _rows(
        s,
        """SELECT DISTINCT ON (symbol) symbol, ts, call_wall, put_wall FROM oi_chain_daily
                         WHERE source IN ('convex_eod', 'cvforge_bank') AND symbol = ANY(:x) AND ts <= :d1 AND ts >= :d0
                         ORDER BY symbol, ts DESC""",
        x=syms,
        d0=d0 - timedelta(days=7),
        d1=d0 + timedelta(days=1),
    ):
        walls[r["symbol"]] = r
    prints: dict[str, list] = defaultdict(list)
    for r in _rows(
        s,
        """SELECT root, ts, strike, cp, expiry, side, notional, spot FROM tas_prints
                         WHERE trade_date = :d AND root = ANY(:x) ORDER BY ts""",
        d=day,
        x=syms,
    ):
        r["strike"], r["notional"] = float(r["strike"]), float(r["notional"] or 0)
        r["spot"] = float(r["spot"]) if r["spot"] is not None else None
        prints[r["root"]].append(r)
    # 2026-12-23: the heat map's two books = the stock's full closing chain; SPY / QQQ and a stock without one = evening pull
    from trading_intel.chain_bank.closing import FULL_SQL, INDEX3, full_days

    last2: dict[str, list] = defaultdict(list)
    chain: dict[tuple, list] = defaultdict(list)
    stocks = [x for x in syms if x not in INDEX3]
    stamps = full_days(s, day, back=1)
    for ts in stamps if stamps and stamps[0].date() == day else []:
        for r in _rows(s, f"SELECT c.symbol, c.expiry, c.strike, c.cp, c.gxoi FROM {FULL_SQL}",
                       syms=stocks, full=ts, day=ts.date()):
            if ts not in last2[r["symbol"]]:
                last2[r["symbol"]].append(ts)
            chain[(r["symbol"], ts)].append(r)
    rest = [x for x in syms if x not in last2]
    books = _rows(
        s,
        """SELECT ts, symbol FROM (SELECT DISTINCT ts, symbol FROM oi_chain_eod WHERE source = 'convex_eod'
                        AND symbol = ANY(:x) AND ts >= :f AND ts < :d1) t ORDER BY symbol, ts DESC""",
        x=rest,
        f=d0 - timedelta(days=7),
        d1=d0 + timedelta(days=1),
    )
    old: dict[str, list] = defaultdict(list)
    for b in books:
        if len(old[b["symbol"]]) < 2:
            old[b["symbol"]].append(b["ts"])
    want = [(sym, ts) for sym, tss in old.items() for ts in tss]
    if want:
        for r in _rows(
            s,
            """SELECT symbol, ts, expiry, strike, cp, gxoi FROM oi_chain_eod WHERE source = 'convex_eod'
                             AND symbol = ANY(:x) AND ts = ANY(:t) AND oi > 0""",
            x=[w[0] for w in want],
            t=sorted({w[1] for w in want}),
        ):
            if r["ts"] in old.get(r["symbol"], []):
                chain[(r["symbol"], r["ts"])].append(r)
    last2.update(old)
    return {"comp": comp, "walls": walls, "prints": prints, "last2": last2, "chain": chain}


# ---------------------------------------------------------------- vendor bars
def fetch_bars(settings: Any, syms: Sequence[str], day: date) -> dict[str, list]:
    """Today's 5-minute bars per name from FMP via CVForge, [HH:MM, o, h, l, c] 09:30-15:55; failures skipped."""
    try:
        from trading_intel.clients.cvforge import CVForgeClient

        cv = CVForgeClient(settings, timeout=15)
    except Exception as exc:
        print(f"stock_day.bars SKIP: {exc}", flush=True)
        return {}
    gap = 60.0 / BARS_PER_MIN

    def one(i_sym: tuple[int, str]) -> tuple[str, list]:
        i, sym = i_sym
        time.sleep((i % 6) * gap)
        try:
            d = cv.fmp(
                "historical-chart/5min",
                {"symbol": sym, "from": day.isoformat(), "to": day.isoformat()},
            )
            rows = []
            for x in d or []:
                t = str(x.get("date", ""))
                if t[:10] == day.isoformat() and "09:30" <= t[11:16] <= "15:55":
                    rows.append(
                        [
                            t[11:16],
                            fnum(x.get("open")),
                            fnum(x.get("high")),
                            fnum(x.get("low")),
                            fnum(x.get("close")),
                        ]
                    )
            return sym, sorted(rows)
        except Exception:
            return sym, []

    out = {}
    with ThreadPoolExecutor(6) as ex:
        for sym, rows in ex.map(one, enumerate(syms)):
            if rows:
                out[sym] = rows
    return out


# ---------------------------------------------------------------- build
def one(sym: str, day: date, R: dict[str, Any], bars: dict[str, list]) -> dict[str, Any] | None:
    c = R["comp"].get(sym)
    if not c or c.get("close") is None:
        return None
    close = float(c["close"])
    pr = R["prints"].get(sym, [])
    w = R["walls"].get(sym) or {}
    flip = fnum(c.get("gex_flip"))
    cw, pw = fnum(w.get("call_wall")), fnum(w.get("put_wall"))
    em = one_day_move(close, c.get("iv30"))
    tss = R["last2"].get(sym, [])
    heat = None
    if tss:
        heat = heatmap(
            R["chain"].get((sym, tss[0]), []),
            R["chain"].get((sym, tss[1]), []) if len(tss) > 1 else [],
            close,
        )
        if heat:
            heat["book"] = tss[0].date().isoformat() if hasattr(tss[0], "date") else str(tss[0])
    b = bars.get(sym) or bars_from_tape(pr)
    pl = prem_lines(pr)
    return {
        "s": sym,
        "day": day.isoformat(),
        "next": next_session(day).isoformat(),
        "close": fnum(close),
        "bars": b,
        "bars_src": "fmp" if bars.get(sym) else "tape",
        "prem": pl["lines"],
        "totals": pl["totals"],
        "big": big_trades(pr),
        "levels": {"flip": flip, "call_wall": cw, "put_wall": pw, "em": em},
        "plan": plan(close, flip, cw, pw, em),
        "heat": heat,
        "n_prints": len(pr),
    }


def build(
    sf: Any,
    day: date | None = None,
    *,
    symbols: Sequence[str] | None = None,
    limit: int | None = None,
    with_bars: bool = True,
    settings: Any = None,
) -> dict[str, Any]:
    from trading_intel.config import get_settings

    settings = settings or get_settings()
    t0 = time.time()
    with sf() as s:
        day = day or latest_day(s)
        names = pick(s, day, settings.watchlist_symbols, symbols, limit)
        R = read(s, names, day)
    bars = fetch_bars(settings, names, day) if with_bars else {}
    DIR.mkdir(parents=True, exist_ok=True)
    done = []
    for sym in names:
        d = one(sym, day, R, bars)
        if d is None:
            continue
        (DIR / f"{sym}.json").write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
        done.append(sym)
    idx = {
        "day": day.isoformat(),
        "names": done,
        "built": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    if symbols or limit:  # dry runs keep the names already on file
        try:
            old = json.loads((DIR / "index.json").read_text(encoding="utf-8"))
            if old.get("day") == idx["day"]:
                idx["names"] = sorted(set(old.get("names", [])) | set(done))
        except Exception:  # noqa: S110
            pass
    (DIR / "index.json").write_text(json.dumps(idx), encoding="utf-8")
    print(
        f"stock_day.done day={day} names={len(done)} bars={len(bars)} s={time.time() - t0:.0f}",
        flush=True,
    )
    return idx


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date")
    ap.add_argument("--symbols")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--no-bars", action="store_true")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    st = get_settings()
    build(
        make_session_factory(st),
        date.fromisoformat(a.date) if a.date else None,
        symbols=a.symbols.split(",") if a.symbols else None,
        limit=a.limit,
        with_bars=not a.no_bars,
        settings=st,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
