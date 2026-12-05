"""Auction maths on 15-minute futures bars (24 hours) - created 2026-12-05. Pure functions, no I/O.

Bars are dicts {ts (naive Eastern, bar start), open, high, low, close, volume}, oldest first.
Volume at price: each bar's volume is spread evenly over the price rows it covered (low..high). With 15-minute bars
this is an estimate: on 12/03 the 30-minute version put the ES POC 4 points from the reference page (7412 vs 7408)
and the value area within 2 points (7384-7425 vs 7386-7424); 15-minute bars land closer.
TPO count per row = how many bars touched it. A tail (excess) = the run of rows touched by one bar only at the high
or low; less than ``tail_rows`` of it = a POOR high / low (an unfinished auction that tends to be revisited).
Single prints = a run of one-bar rows inside the range (a fast move that left no trade behind).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import numpy as np

RTH_OPEN, RTH_CLOSE = time(9, 30), time(16, 0)
GLOBEX_OPEN = time(18, 0)
VA_SHARE = 0.70


@dataclass(frozen=True)
class Spec:
    symbol: str
    cash: str          # the cash index this future tracks
    tick: float
    row: float         # profile row height (points)
    tail_rows: int     # tail shorter than this = poor high / low
    single_rows: int   # inside single-print run at least this long is reported
    name: str


SPECS = {"ES": Spec("ES", "SPX", 0.25, 1.0, 2, 4, "S&P"), "NQ": Spec("NQ", "NDX", 0.25, 5.0, 2, 3, "Nasdaq")}


# ---------------------------------------------------------------- volume / TPO by price
def _rows(bars: Sequence[dict], row: float) -> tuple[float, int]:
    lo = min(b["low"] for b in bars)
    hi = max(b["high"] for b in bars)
    base = math.floor(lo / row) * row
    return base, int(math.floor(hi / row) - math.floor(lo / row)) + 1


def profile(bars: Sequence[dict], row: float) -> dict | None:
    """Volume and TPO count per price row. Row i covers [base + i*row, base + (i+1)*row)."""
    bars = [b for b in bars if b.get("high") is not None and b.get("low") is not None]
    if not bars:
        return None
    base, n = _rows(bars, row)
    vol = np.zeros(n)
    tpo = np.zeros(n, dtype=int)
    for b in bars:
        a = int(math.floor(b["low"] / row) - math.floor(base / row))
        z = int(math.floor(b["high"] / row) - math.floor(base / row))
        a, z = max(a, 0), min(z, n - 1)
        vol[a:z + 1] += float(b.get("volume") or 0.0) / (z - a + 1)
        tpo[a:z + 1] += 1
    return {"base": base, "row": row, "vol": vol, "tpo": tpo,
            "low": min(b["low"] for b in bars), "high": max(b["high"] for b in bars),
            "volume": float(sum(float(b.get("volume") or 0.0) for b in bars))}


def value_area(p: dict, share: float = VA_SHARE) -> dict | None:
    """POC = row with the most volume (ties: nearest the profile's middle). Value area grows from the POC, two rows
    at a time on the heavier side (the usual market-profile rule), until it holds ``share`` of the volume."""
    v = p["vol"]
    if v.sum() <= 0:
        return None
    n, mid = len(v), (len(v) - 1) / 2.0
    top = np.flatnonzero(v == v.max())
    poc = int(min(top, key=lambda i: abs(i - mid)))
    a = b = poc
    got, want = float(v[poc]), float(v.sum()) * share
    while got < want and (a > 0 or b < n - 1):
        up = float(v[b + 1:b + 3].sum()) if b < n - 1 else -1.0
        dn = float(v[max(a - 2, 0):a].sum()) if a > 0 else -1.0
        if up >= dn:
            step = min(2, n - 1 - b)
            b += step
            got += up
        else:
            step = min(2, a)
            a -= step
            got += dn
    r, base = p["row"], p["base"]
    return {"poc": base + (poc + 0.5) * r, "val": base + a * r, "vah": base + (b + 1) * r}


def _tail_rows(tpo: np.ndarray, from_top: bool) -> int:
    seq = tpo[::-1] if from_top else tpo
    k = 0
    for c in seq:
        if c != 1:
            break
        k += 1
    return k


def extremes(p: dict, spec: Spec) -> dict:
    """Poor high / low and inside single prints from the TPO counts."""
    tpo, r, base = p["tpo"], p["row"], p["base"]
    t_hi, t_lo = _tail_rows(tpo, True), _tail_rows(tpo, False)
    singles = []
    i, n = t_lo, len(tpo) - t_hi
    while i < n:
        if tpo[i] == 1:
            j = i
            while j < n and tpo[j] == 1:
                j += 1
            if j - i >= spec.single_rows:
                singles.append((base + i * r, base + j * r))
            i = j
        else:
            i += 1
    return {"poor_high": t_hi < spec.tail_rows, "poor_low": t_lo < spec.tail_rows,
            "tail_high": t_hi * r, "tail_low": t_lo * r, "singles": singles}


# ---------------------------------------------------------------- sessions
def split_sessions(bars: Sequence[dict]) -> dict[date, dict]:
    """{trade date: {"rth": [...], "on": [...]}}. RTH = bars starting 09:30-15:45. Overnight for day D = bars from the
    previous evening 18:00 (or the last RTH day's close) to D 09:30, including Sunday evening for Monday."""
    rth: dict[date, list] = {}
    for b in bars:
        t = b["ts"]
        if RTH_OPEN <= t.time() < RTH_CLOSE:
            rth.setdefault(t.date(), []).append(b)
    days = sorted(d for d, x in rth.items() if sum(float(b.get("volume") or 0) for b in x) > 0)
    out: dict[date, dict] = {d: {"rth": rth[d], "on": []} for d in days}
    for b in bars:
        t = b["ts"]
        if RTH_OPEN <= t.time() < RTH_CLOSE:
            continue
        d = t.date() if t.time() < RTH_OPEN else t.date() + timedelta(days=1)
        nxt = next((x for x in days if x >= d), None)
        if nxt is not None and t >= datetime.combine(nxt, RTH_OPEN) - timedelta(days=4):
            out[nxt]["on"].append(b)
    return out


def _open_loc(op: float, prior: dict | None) -> tuple[str, float | None]:
    if not prior:
        return "first day", None
    gap = op - prior["close"]
    if op > prior["high"]:
        return "gap above range", gap
    if op < prior["low"]:
        return "gap below range", gap
    if op > prior["vah"]:
        return "above value", gap
    if op < prior["val"]:
        return "below value", gap
    return "inside value", gap


def _migration(va: dict, prior: dict | None) -> str:
    if not prior:
        return ""
    if va["val"] > prior["vah"]:
        return "higher, no overlap"
    if va["vah"] < prior["val"]:
        return "lower, no overlap"
    if va["val"] >= prior["val"] and va["vah"] <= prior["vah"]:
        return "inside"
    if va["val"] <= prior["val"] and va["vah"] >= prior["vah"]:
        return "outside"
    return "overlapping higher" if va["poc"] >= prior["poc"] else "overlapping lower"


def session_row(day: date, rth: Sequence[dict], prior: dict | None, spec: Spec) -> dict | None:
    """One cash session -> its auction row (the reference page's daily table)."""
    rth = sorted(rth, key=lambda b: b["ts"])
    p = profile(rth, spec.row)
    if p is None:
        return None
    va = value_area(p)
    if va is None:
        return None
    hi, lo = p["high"], p["low"]
    op, cl = float(rth[0]["open"]), float(rth[-1]["close"])
    where, gap = _open_loc(op, prior)
    ex = extremes(p, spec)
    return {"day": day.isoformat(), "open": op, "high": hi, "low": lo, "close": cl, "volume": p["volume"],
            **va, "range": hi - lo, "close_pct": round(100 * (cl - lo) / (hi - lo)) if hi > lo else 50,
            "open_loc": where, "gap": gap, "migration": _migration(va, prior), **ex,
            "closes30": closes_30(rth)}


def closes_30(rth: Sequence[dict]) -> list[float]:
    """30-minute closes from 15-minute bars: the close of every bar that ends a :00 or :30 half hour."""
    out = []
    for b in rth:
        if b["ts"].minute in (15, 45) and b.get("close") is not None:
            out.append(float(b["close"]))
    return out


def daily_rows(bars: Sequence[dict], spec: Spec) -> list[dict]:
    """Every complete cash session in the bars, oldest first, each compared with the one before."""
    rows, prior = [], None
    for d, s in split_sessions(bars).items():
        r = session_row(d, s["rth"], prior, spec)
        if r is None:
            continue
        on = s["on"]
        if on:
            r["on_high"] = max(b["high"] for b in on)
            r["on_low"] = min(b["low"] for b in on)
            r["on_volume"] = float(sum(float(b.get("volume") or 0) for b in on))
        rows.append(r)
        prior = r
    return rows


def composite(bars: Sequence[dict], spec: Spec) -> dict | None:
    """24-hour profile over a stretch of bars: POC, value area, range, volume, the rows for the histogram."""
    p = profile(bars, spec.row)
    if p is None:
        return None
    va = value_area(p)
    if va is None:
        return None
    return {**va, "low": p["low"], "high": p["high"], "volume": p["volume"], "base": p["base"], "row": p["row"],
            "vol": [round(float(x)) for x in p["vol"]], **extremes(p, spec)}


def share_above(comp: dict, price: float) -> float | None:
    """Share of a composite's volume that sits above ``price`` (0-100)."""
    v = np.asarray(comp["vol"], dtype=float)
    if v.sum() <= 0:
        return None
    k = int(math.floor((price - comp["base"]) / comp["row"]))
    k = min(max(k, -1), len(v) - 1)
    return round(100.0 * float(v[k + 1:].sum()) / float(v.sum()), 0)


# ---------------------------------------------------------------- multi-day reads
def unfilled_gaps(rows: Sequence[dict], bars: Sequence[dict]) -> list[dict]:
    """Cash-session gaps (today's whole range above yesterday's high, or below its low) that no later bar - day or
    night - has traded back through. A partly filled gap keeps its untouched part."""
    out = []
    for prev, cur in zip(rows, rows[1:]):
        if cur["low"] > prev["high"]:
            a, b, side = prev["high"], cur["low"], "up"
        elif cur["high"] < prev["low"]:
            a, b, side = cur["high"], prev["low"], "down"
        else:
            continue
        start = datetime.fromisoformat(cur["day"]) + timedelta(hours=16)
        for x in bars:
            if x["ts"] < start:
                continue
            if side == "up" and x["low"] < b:
                b = max(a, x["low"])
            elif side == "down" and x["high"] > a:
                a = min(b, x["high"])
            if b - a <= 0:
                break
        if b - a > 0:
            out.append({"low": a, "high": b, "side": side, "from": prev["day"], "to": cur["day"]})
    return out


def naked_pocs(rows: Sequence[dict], bars: Sequence[dict]) -> list[dict]:
    """Cash-session POCs no later bar has traded through."""
    out = []
    for r in rows:
        start = datetime.fromisoformat(r["day"]) + timedelta(hours=16)
        if all(not (x["low"] <= r["poc"] <= x["high"]) for x in bars if x["ts"] >= start):
            out.append({"price": r["poc"], "day": r["day"]})
    return out


def unfinished(rows: Sequence[dict], bars: Sequence[dict]) -> list[dict]:
    """Poor highs / lows that no later bar has repaired (traded beyond them): the unfinished business."""
    out = []
    for r in rows:
        start = datetime.fromisoformat(r["day"]) + timedelta(hours=16)
        later = [x for x in bars if x["ts"] >= start]
        if r["poor_high"] and all(x["high"] <= r["high"] for x in later):
            out.append({"price": r["high"], "side": "high", "day": r["day"]})
        if r["poor_low"] and all(x["low"] >= r["low"] for x in later):
            out.append({"price": r["low"], "side": "low", "day": r["day"]})
    return out


def otf(rows: Sequence[dict]) -> dict:
    """One-time-frame: the run of sessions each making a higher low (up) or a lower high (down), counted back from the
    last session. ``ended`` = the last session broke a run of at least 2 that the session before still had."""
    def run(rs: Sequence[dict], up: bool) -> int:
        k = 0
        for a, b in zip(rs[-2::-1], rs[::-1]):
            if (b["low"] > a["low"]) if up else (b["high"] < a["high"]):
                k += 1
            else:
                break
        return k

    up, dn = run(rows, True), run(rows, False)
    prev_up = run(rows[:-1], True) if len(rows) > 2 else 0
    prev_dn = run(rows[:-1], False) if len(rows) > 2 else 0
    ended = "up" if (up == 0 and prev_up >= 2) else "down" if (dn == 0 and prev_dn >= 2) else None
    return {"up": up, "down": dn, "ended": ended, "prev_up": prev_up, "prev_down": prev_dn}


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def windows(bars: Sequence[dict], asof: date) -> dict[str, list[dict]]:
    """24-hour bars for this week (Sunday evening on), last week and the last three weeks."""
    ws = week_start(asof)
    t_this = datetime.combine(ws - timedelta(days=1), GLOBEX_OPEN)
    t_last = t_this - timedelta(days=7)
    t_3w = t_this - timedelta(days=14)
    return {"this_week": [b for b in bars if b["ts"] >= t_this],
            "last_week": [b for b in bars if t_last <= b["ts"] < t_this],
            "3_weeks": [b for b in bars if b["ts"] >= t_3w]}


def overnight_now(bars: Sequence[dict], rows: Sequence[dict], now: datetime) -> dict | None:
    """The overnight session in progress (after the last cash close, before the next open): range, last, volume."""
    if not rows:
        return None
    last_close = datetime.fromisoformat(rows[-1]["day"]) + timedelta(hours=16)
    on = [b for b in bars if last_close <= b["ts"] <= now]
    if not on:
        return None
    hi = max(b["high"] for b in on)
    lo = min(b["low"] for b in on)
    t_hi = max((b for b in on if b["high"] == hi), key=lambda b: b["ts"])["ts"]
    t_lo = max((b for b in on if b["low"] == lo), key=lambda b: b["ts"])["ts"]
    return {"high": hi, "low": lo, "last": float(on[-1]["close"]), "volume": float(sum(b["volume"] or 0 for b in on)),
            "t_high": t_hi.isoformat(), "t_low": t_lo.isoformat(), "bars": len(on)}


def rnd(x: float | None, tick: float = 0.25) -> float | None:
    return None if x is None else round(round(x / tick) * tick, 2)
