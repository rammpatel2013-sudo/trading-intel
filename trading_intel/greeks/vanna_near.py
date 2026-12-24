"""vanna_near.py - 2026-12-19, Claude for Mithil. Near-dated vanna ("NVE near") per name per session.

Mithil 12/19 04:10 ("yes" - add the low-vanna-near visual for index and stock, labelled "room to move, either way").
What the 12/19 test found (project doc claude/nve-near-test-20261219.md, 592 stocks): low near vanna is NOT an up
signal. Oct 21 - Dec it came with bigger moves BOTH ways (less near positioning holding the price); in the thinner
Jun - Oct 20 data the up effect reversed. So the read is a descriptor: "room to move, either way" (rule 4).

Written ONLY here, on compass_daily (migration 0114, one row per name per session - hard rule 8):
  vn_near     $bn dealer delta per +1 IV point from contracts that settle 1-8 calendar days after the session (house
              VEX - trading_intel/greeks/defs.gex_at 'vanna' - naive sign calls +, puts -, weight = open interest)
  vn_near_oi  vn_near in $ per near contract (so names of any size compare)
  vn_z        vn_near_oi vs the name's own prior 15 stored sessions (needs 8)
  vn_room     vn_z <= ROOM_Z (about the lowest fifth)
Source: oi_chain_eod, the session's closing book - convex_eod (stocks); SPX / SPY / QQQ fall back to cvx_full, then
the optionsdata.ai closing chain (od_full:SPXW / SPY / QQQ, from 2026-11-20) when the one before has no near contracts. Spot = equity_bars close. Each leg keeps its own IV; forward = spot, rate 0
(1-8 days: the carry is far below the rounding of the read).

Run: called at the start of scripts/stock_feed.py (DSM "TI compass late" 18:50 - no new task);
     python scripts/stock_feed.py --vn-backfill 2026-10-21   one-time history (each day uses the ones before it)
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Iterable, Sequence

import numpy as np

from trading_intel.greeks import defs as D

NEAR_MIN_DAYS, NEAR_MAX_DAYS = 1, 8       # contracts settling 1-8 calendar days after the session (0 = expired)
Z_LOOKBACK, Z_MIN = 15, 8                 # own prior sessions for the z (the 12/19 test's setting)
ROOM_Z = -0.85                            # ~ lowest fifth of a normal spread
MIN_NEAR_OI = 500                         # fewer near contracts than this -> no read (the test's floor)
INDEX_FALLBACK = ("SPX", "SPY", "QQQ")    # convex_eod lacks their near book on most days -> cvx_full -> od_full
SOURCES = ("convex_eod", "cvx_full")
INDEX_OD = {"SPX": "od_full:SPXW", "SPY": "od_full:SPY", "QQQ": "od_full:QQQ"}   # optionsdata closing chain (PM roots)
COLS = ("vn_near", "vn_near_oi", "vn_z", "vn_room")


# ---------------------------------------------------------------- pure maths (tests/greeks/test_vanna_near.py)
def near_read(legs: Sequence[dict], spot: float, day: date, mult: float = D.DEFAULT_MULTIPLIER) -> dict | None:
    """Legs {expiry, strike, cp, oi, iv} of one name's closing book -> {vn_near ($bn / IV pt), vn_near_oi ($ / contract),
    near_oi} or None. Only contracts settling 1-8 days after ``day``; IV as a decimal; no IV -> no greek (D3)."""
    if not spot or spot <= 0:
        return None
    asof = datetime.combine(day, time(16, 0))
    K, T, IV, CP, W = [], [], [], [], []
    for g in legs:
        e = g["expiry"]
        dd = (e - day).days
        if dd < NEAR_MIN_DAYS or dd > NEAR_MAX_DAYS:
            continue
        iv, oi = g.get("iv"), g.get("oi")
        if iv is None or oi is None or not np.isfinite(iv) or iv <= 0.005 or iv > 6 or oi <= 0:
            continue
        t = D.years_to_settlement(e, asof, "PM")
        if t is None:
            continue
        K.append(float(g["strike"])), T.append(t), IV.append(float(iv)), CP.append(str(g["cp"]).upper()[:1])
        W.append(float(oi))
    n = float(sum(W))
    if n < MIN_NEAR_OI:
        return None
    S = float(spot)
    book = D.Book.build(K, T, IV, CP, W, [S] * len(K), [0.0] * len(K), S, mult)
    vn = float(D.gex_at(book, [S], "vanna")[0])
    return {"vn_near": vn, "vn_near_oi": vn * D.BN / n, "near_oi": n}


def own_z(history: Iterable[float | None], value: float | None, lookback: int = Z_LOOKBACK,
          min_obs: int = Z_MIN) -> float | None:
    """value vs the last ``lookback`` earlier readings (oldest first); None below ``min_obs`` or a flat history."""
    if value is None or not np.isfinite(value):
        return None
    h = [float(x) for x in history if x is not None and np.isfinite(x)][-lookback:]
    if len(h) < min_obs:
        return None
    sd = float(np.std(h, ddof=1))
    if sd <= 0:
        return None
    return (float(value) - float(np.mean(h))) / sd


def room(z: float | None) -> bool | None:
    return None if z is None else bool(z <= ROOM_Z)


def label(z: float | None) -> str:
    """Plain words for the page (same cut-offs)."""
    if z is None:
        return "not enough history"
    if z <= ROOM_Z:
        return "room to move, either way"
    if z >= -ROOM_Z:
        return "more held than usual"
    return "normal"


# ---------------------------------------------------------------- DB (one day)
def _rows(session, sql: str, **p):  # noqa: ANN001, ANN202
    from sqlalchemy import text

    return session.execute(text(sql), p).all()


def universe(session, day: date) -> list[str]:  # noqa: ANN001
    """Names with a closing chain stored for the session + the index funds."""
    syms = {r[0] for r in _rows(session, "SELECT symbol FROM oi_chain_daily WHERE ts = :d AND source IN ('convex_eod', 'cvforge_bank')", d=day)}
    return sorted(syms | set(INDEX_FALLBACK))


def load_legs(session, syms: Sequence[str], day: date) -> dict[str, list[dict]]:  # noqa: ANN001
    d0 = datetime.combine(day, time(0))
    rows = _rows(session, """SELECT symbol, source, expiry, strike, cp, oi, iv FROM oi_chain_eod
        WHERE symbol = ANY(:syms) AND ts >= :d0 AND ts < :d1 AND source = ANY(:src) AND oi > 0
        AND expiry > :e0 AND expiry <= :e1""", syms=list(syms), d0=d0, d1=d0 + timedelta(days=1),
                 src=list(SOURCES) + [INDEX_OD[x] for x in syms if x in INDEX_OD],
                 e0=day, e1=day + timedelta(days=NEAR_MAX_DAYS))
    by: dict[str, dict[str, list[dict]]] = {}
    for s, src, e, k, cp, oi, iv in rows:
        e = e if isinstance(e, date) else date.fromisoformat(str(e)[:10])
        by.setdefault(s, {}).setdefault(src, []).append(
            {"expiry": e, "strike": float(k), "cp": cp, "oi": None if oi is None else float(oi),
             "iv": None if iv is None else float(iv)})
    out = {}
    for s, srcs in by.items():
        order = (*SOURCES, INDEX_OD[s]) if s in INDEX_OD else SOURCES[:1]
        for src in order:
            if srcs.get(src):
                out[s] = srcs[src]
                break
    return out


def build_day(session, day: date, syms: Sequence[str] | None = None, write: bool = True) -> list[dict]:  # noqa: ANN001
    """Compute + write the four columns for one session. Returns the rows written."""
    syms = list(syms) if syms else universe(session, day)
    if not syms:
        return []
    closes = {s: float(c) for s, c in _rows(session, "SELECT symbol, close FROM equity_bars WHERE symbol = ANY(:s) "
                                                     "AND date = :d AND close > 0", s=syms, d=day)}
    legs = load_legs(session, syms, day)
    hist: dict[str, list[float]] = {}
    for s, _d, v in _rows(session, """SELECT symbol, date, vn_near_oi FROM compass_daily WHERE symbol = ANY(:s)
            AND date < :d AND date >= :f AND vn_near_oi IS NOT NULL ORDER BY symbol, date""",
                          s=syms, d=day, f=day - timedelta(days=60)):
        hist.setdefault(s, []).append(float(v))
    out = []
    for s in syms:
        if s not in legs or s not in closes:
            continue
        r = near_read(legs[s], closes[s], day)
        if r is None:
            continue
        z = own_z(hist.get(s, []), r["vn_near_oi"])
        out.append({"symbol": s, "date": day, "vn_near": round(r["vn_near"], 6), "vn_near_oi": round(r["vn_near_oi"], 4),
                    "vn_z": None if z is None else round(z, 3), "vn_room": room(z)})
    if write and out:
        write_rows(session, out)
    return out


def write_rows(session, rows: list[dict]) -> int:  # noqa: ANN001
    """vn_* only, on (symbol, date) - never touches any other compass_daily column (rows are created if missing)."""
    from trading_intel.equity.store import _ins
    from trading_intel.memory.models_compass import CompassDaily as CD
    from trading_intel.timeutils import eastern_now

    stamp = eastern_now().replace(tzinfo=None)
    vals = [{**r, "computed_at": stamp} for r in rows]
    ins = _ins(session)
    for i in range(0, len(vals), 500):
        stmt = ins(CD.__table__).values(vals[i:i + 500])
        stmt = stmt.on_conflict_do_update(index_elements=["symbol", "date"], set_={c: stmt.excluded[c] for c in COLS})
        session.execute(stmt)
    session.commit()
    return len(vals)


def backfill(session_factory, start: date, end: date) -> int:  # noqa: ANN001
    """One-time history, oldest first (each session's z reads the sessions written before it)."""
    with session_factory() as s:
        days = [r[0] for r in _rows(s, "SELECT DISTINCT date FROM equity_bars WHERE symbol = 'SPY' AND date >= :a "
                                       "AND date <= :b ORDER BY 1", a=start, b=end)]
    n = 0
    for d in days:
        with session_factory() as s:
            k = len(build_day(s, d))
        n += k
        print(f"vanna_near.backfill {d} names={k}", flush=True)
    return n
