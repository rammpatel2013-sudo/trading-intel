"""One session's SPX tape -> one row per exact position traded that day (2026-12-22). Pure logic, no DB.

Mithil 12/22: "find repeated trader like this ... size, time, delta, spread, collar, iron condor ... its about pattern
recognition". These rows are what trading_intel.positions.repeat_patterns compares from day to day. Read-only test:
project doc claude/repeat-pattern-search-20261222.md.

1. Prints of 10+ lots in the SAME MILLISECOND are one package; its legs give the shape (vertical, iron, fly ...).
2. The same legs traded again that day are added to the same row: lots, clips, biggest clip, first / last / main time.
3. The tape's buy / sell side is NOT used: on spread legs it flips from day to day (one buyer got three labels).
4. Kept: positions that look like one trader's order (KEEP_*). Left out: boxes and box halves (financing).
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from trading_intel.timeutils import is_trading_session

MIN_PRINT = 10          # lots; smaller prints are the crowd
MAX_LEGS = 8            # more contracts than this in one millisecond = unrelated trades
KEEP_LOTS, KEEP_BIG, KEEP_AVG = 300, 100, 40   # day total, biggest clip, average clip
KEEP_LOTS_0DTE = 500    # expiry-day rows are kept only for rolls (two or more legs)
FINANCING_WIDTH = 400   # call + put this far apart on round strikes = half a box
SOURCE = "repeat"       # pos_packages.source of these rows: every other reader must leave them out
COLS = ("ts", "root", "expiry", "strike", "cp", "price", "size", "spot", "delta", "iv")


def trading_days(a: date, b: date) -> int:
    """Sessions after ``a`` up to and including ``b`` (next session = 1)."""
    n, step = 0, a.toordinal()
    while step < b.toordinal():
        step += 1
        n += is_trading_session(date.fromordinal(step))
    return n


def kind(legs: list[tuple]) -> str:
    """Shape of one package. leg = (root, expiry, strike, cp, lots, price, delta), sorted."""
    n = len(legs)
    exps, cps = {x[1] for x in legs}, {x[3] for x in legs}
    ks, sz = sorted({x[2] for x in legs}), [x[4] for x in legs]
    low = min(sz)
    even = max(sz) <= low * 1.1
    if n == 1:
        return "single"
    if len(exps) == 2 and n == 2:
        if len(cps) == 1 and even:
            return "calendar" if len(ks) == 1 else "diagonal"
        return "two_exp"
    if len(exps) == 2 and n == 4:
        return "roll" if even else "two_exp4"
    if len(exps) > 1:
        return "multi_exp"
    if n == 2:
        if len(cps) == 1:
            return "vertical" if even else "ratio"
        return ("straddle" if len(ks) == 1 else "call_put") if even else "ratio_cp"
    if n == 4 and len(cps) == 2 and even:
        c, p = (sorted(x[2] for x in legs if x[3] == s) for s in "CP")
        if len(c) == 2 and len(p) == 2:
            if c == p:
                return "box"
            return "iron" if p[1] <= c[0] else "iron_x"
    if n == 4 and len(cps) == 1:
        return "condor" if even else "uneven4"
    if n == 3 and len(cps) == 1 and len(ks) == 3:
        ratio = sorted(round(s / low) for s in sz)
        return "fly" if ratio == [1, 1, 2] and ks[2] - ks[1] == ks[1] - ks[0] else "three_leg"
    return "collar" if n == 3 else "multi"


def _round(k: float) -> bool:
    return k % 100 == 0


def is_financing(kd: str, legs: list[tuple]) -> bool:
    """Boxes, and their halves: a call and a put on far-apart round strikes (7000P with 8000C)."""
    if kd == "box":
        return True
    if len({x[3] for x in legs}) < 2:
        return False
    ks = sorted({x[2] for x in legs})
    return len(ks) == 2 and ks[1] - ks[0] >= FINANCING_WIDTH and _round(ks[0]) and _round(ks[1])


def features(kd: str, legs: list[tuple], spot: float) -> dict[str, Any]:
    """What makes two days' trades look alike, apart from size and time."""
    out = [(x[2] / spot - 1) * 100 * (1 if x[3] == "C" else -1) for x in legs]      # + = out of the money
    near = int(np.argmin(np.abs(out)))
    ks = [x[2] for x in legs]
    px = abs(legs[0][5] - legs[-1][5]) if kd == "vertical" else (legs[0][5] if kd == "single" else None)
    d = legs[near][6]
    return {"cp": "".join(sorted({x[3] for x in legs})) if len({x[3] for x in legs}) == 1 else "X",
            "otm": round(out[near], 3), "deep": min(out), "width": max(ks) - min(ks), "near": near,
            "delta": None if d is None or d != d else round(abs(d), 3), "price": None if px is None else round(px, 3)}


def atm_vol(df: pd.DataFrame, d: date) -> float | None:
    """The day's at-the-money option vol from the tape: puts the distance of 11/20 and 12/2 on one scale."""
    dte = (pd.to_datetime(df["expiry"]) - pd.Timestamp(d)).dt.days
    x = df[dte.between(1, 9) & df["delta"].abs().between(0.42, 0.58) & df["iv"].between(0.03, 1.5)]
    return float(x["iv"].median()) if len(x) >= 20 else None


def day_events(prints: pd.DataFrame, d: date) -> list[dict[str, Any]]:
    """All positions of session ``d`` worth comparing with other days. ``prints`` has the columns COLS."""
    df = prints[(prints["size"] >= MIN_PRINT) & prints["cp"].isin(["C", "P"]) & prints["price"].notna()
                & prints["spot"].gt(0)].copy()
    if df.empty:
        return []
    vol = atm_vol(df, d)
    df["pq"] = df["price"] * df["size"]
    g = (df.groupby(["ts", "root", "expiry", "strike", "cp"], sort=True)
         .agg(lots=("size", "sum"), pq=("pq", "sum"), spot=("spot", "median"), delta=("delta", "median")).reset_index())
    ts, spot = list(g["ts"]), g["spot"].to_numpy()
    rows = list(zip(g["root"], g["expiry"], g["strike"].astype(float), g["cp"], g["lots"].astype(int),
                    (g["pq"] / g["lots"]).round(4), g["delta"], strict=True))
    cut = [i for i in range(len(ts)) if i == 0 or ts[i] != ts[i - 1]]
    pos: dict[tuple, dict[str, Any]] = {}
    for i, j in zip(cut, [*cut[1:], len(ts)], strict=True):
        if j - i > MAX_LEGS:
            continue
        legs = rows[i:j]
        kd, lots = kind(legs), min(x[4] for x in legs)
        k = (kd, tuple(x[:4] for x in legs))
        a = pos.get(k)
        if a is None:
            pos[k] = {"kind": kd, "legs": legs, "lots": lots, "clips": 1, "big": lots, "t0": ts[i], "t1": ts[i],
                      "at": ts[i], "spot": float(spot[i])}
            continue
        a["lots"] += lots
        a["clips"] += 1
        a["t1"] = ts[i]
        if lots > a["big"]:
            a.update(big=lots, at=ts[i], legs=legs, spot=float(spot[i]))
    out = []
    for a in pos.values():
        if a["lots"] < KEEP_LOTS or a["big"] < KEEP_BIG or a["lots"] / a["clips"] < KEEP_AVG:
            continue
        if is_financing(a["kind"], a["legs"]):
            continue
        exps = sorted({x[1] for x in a["legs"]})
        td = trading_days(d, exps[0])
        if td < 1 and (len(a["legs"]) < 2 or a["lots"] < KEEP_LOTS_0DTE):
            continue
        f = features(a["kind"], a["legs"], a["spot"])
        if f["deep"] < -6:                       # deep in the money: financing or a stock replacement
            continue
        gap = trading_days(exps[0], exps[-1]) if len(exps) > 1 else 0
        out.append({**a, **f, "date": d, "td": td, "gap": gap, "vol": vol})
    return sorted(out, key=lambda e: (e["at"], e["kind"], str(e["legs"])))


# ---------------------------------------------------------------- pos_packages rows
def leg_name(leg: tuple) -> str:
    return f"{leg[0]}|{leg[1]}|{leg[2]:g}{leg[3]}"


def event_key(e: dict[str, Any]) -> str:
    raw = e["kind"] + " " + " ".join(leg_name(x) for x in e["legs"])
    return "R|" + hashlib.sha1(raw.encode()).hexdigest()[:20]  # noqa: S324 - a short name, not security


def to_row(e: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Event -> pos_packages row (source 'repeat'). Everything the matcher needs back sits in ``legs`` (JSON)."""
    near, far = e["legs"][e["near"]], max(e["legs"], key=lambda x: abs(x[2] - e["legs"][e["near"]][2]))
    extra = {k: e[k] for k in ("big", "spot", "otm", "width", "delta", "price", "td", "gap", "vol", "near")}
    extra["at"] = e["at"].isoformat()
    legs = [[x[0], str(x[1]), x[2], x[3], int(x[4]), float(x[5])] for x in e["legs"]]
    return {"symbol": "SPX", "trade_date": e["date"], "pkg_key": event_key(e), "structure": e["kind"], "cp": e["cp"],
            "dear_root": near[0], "dear_expiry": near[1], "dear_strike": near[2], "cheap_root": far[0],
            "cheap_expiry": far[1], "cheap_strike": far[2], "first_ts": e["t0"], "last_ts": e["t1"],
            "lots": int(e["lots"]), "fills": int(e["clips"]), "net": e["price"], "side": 0, "vote": 0.0,
            "action": "unknown", "oi_score": None, "roll_key": None, "source": SOURCE, "ingested_at": now,
            "legs": json.dumps({"legs": legs, **extra}),
            "position_key": " ".join(leg_name(x) for x in e["legs"])[:200]}


def from_row(r: dict[str, Any]) -> dict[str, Any]:
    x = json.loads(r["legs"])
    d = r["trade_date"] if isinstance(r["trade_date"], date) else date.fromisoformat(str(r["trade_date"])[:10])
    legs = [(a[0], date.fromisoformat(a[1]), float(a[2]), a[3], a[4], a[5]) for a in x["legs"]]
    return {**{k: x[k] for k in ("big", "spot", "otm", "width", "delta", "price", "td", "gap", "vol", "near")},
            "at": datetime.fromisoformat(x["at"]), "legs": legs, "date": d, "kind": r["structure"], "cp": r["cp"],
            "lots": int(r["lots"]), "clips": int(r["fills"]), "key": r["pkg_key"]}
