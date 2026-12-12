"""Where the value went - the six-week auction structure under the last cash session. Created 2026-12-11.

Mithil 12/11 (a posted ES read: "where the value went: back into the late-November base, into its thinnest zone") +
"Yes" to adding that view to the Auction tab, and TailThatWagsDog's auction posts (Donald Jones' auction market value
process: value migration = trend, the trade facilitation factor, tails, the two-day value pattern). Pure, no I/O.

For the last complete cash session (the "day") against the N cash sessions before it (the composite):
    composite   one volume profile of the N cash sessions: POC, value area, volume nodes (peaks of a lightly smoothed
                profile), the thinnest price between the two nodes around the day's POC
    filled      the day's volume inside its own value area as a share of the composite's volume in the same prices
                ("88% of six weeks' volume there, in one session")
    poc move    day POC - prior POC, ranked by size against the last ``MOVES`` moves; value-area width vs the median
    retrace     how much of the last swing (zig-zag on daily highs / lows, ``SWING_PCT``) the day's low gave back
    facilitation the day's half-hour volumes as a share of the same half hour's median over the window (Jones' TFF
                idea on volume: a market that is not facilitating trade warns of range expansion)
    tells       TTWD's daily rules on our rows: buying / selling tail (excess made before the last half hour),
                two-day value pattern (close from one side of value to the other while value migrates), waterfall POCs
    sets up     the levels the next session meets: the day's value as the new trading area, its POC, the composite
                value edge, single prints, nodes, the window's low / high
    options     fixed-strike IV change at the strike under the new POC and across +-3% (front two monthly expiries),
                ATM IV, 25-delta risk reversal and butterfly vs their two-week range (SPX oi_chain_eod snapshots)
    vol         VIX vs VIX3M, VVIX and COR1M against their last 10 closes; VIX on the past days value sat here
Descriptors, not signals (rule 4).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, time
from statistics import median

import numpy as np

from trading_intel.auction import profile as pf
from trading_intel.auction.structure_opts import (  # noqa: F401 - re-exported
    monthly_expiries,
    options_read,
)

WINDOW = 30            # cash sessions in the composite (the post's "previous 30 sessions")
MOVES = 32             # POC moves ranked against
SIGMA_ROWS = 3         # Gaussian smoothing of the composite profile, in rows (ES 3 points, NQ 15)
NODE_PROM = 0.04       # a node must stand this share of the biggest smoothed row above the dips on both sides
SWING_PCT = 2.5        # zig-zag reversal size for the "rally / decline given back" tile
CHART_DAYS = 20        # sessions on the daily value chart
TAIL_SHARE = 0.05      # a tail of at least this share of the day's range (and >= 3 rows) is a buying / selling tail
LATE = time(15, 30)    # an extreme made at or after this is not excess (the auction was still probing at the bell)


# ---------------------------------------------------------------- composite + nodes
def cash_days(bars: Sequence[dict], day: date, n: int = WINDOW) -> tuple[list[date], dict[date, dict]]:
    ses = pf.split_sessions(bars)
    before = [d for d in sorted(ses) if d < day][-n:]
    return before, ses


def smooth(vol: np.ndarray, sig: float = SIGMA_ROWS) -> np.ndarray:
    if sig <= 0 or len(vol) < 3:
        return np.asarray(vol, dtype=float)
    r = int(math.ceil(4 * sig))
    x = np.arange(-r, r + 1)
    k = np.exp(-0.5 * (x / sig) ** 2)
    k /= k.sum()
    pad = np.pad(np.asarray(vol, dtype=float), r, mode="constant")
    return np.convolve(pad, k, mode="valid")


def _prominence(s: np.ndarray, i: int) -> float:
    def side(seq: np.ndarray) -> float:
        m = s[i]
        for y in seq:
            if y > s[i]:
                break
            m = min(m, y)
        return float(s[i] - m)
    return min(side(s[:i][::-1]), side(s[i + 1:]))


def nodes(p: dict, sig: float = SIGMA_ROWS, min_prom: float = NODE_PROM) -> tuple[list[dict], np.ndarray]:
    """High-volume nodes of a profile: local peaks of the smoothed volume that stand out from both sides."""
    s = smooth(p["vol"], sig)
    if not len(s) or s.max() <= 0:
        return [], s
    out = []
    for i in range(1, len(s) - 1):
        if s[i] >= s[i - 1] and s[i] > s[i + 1]:
            pr = _prominence(s, i)
            if pr >= min_prom * s.max():
                out.append({"price": p["base"] + (i + 0.5) * p["row"], "vol": float(s[i]), "prom": pr})
    return out, s


def thinnest(p: dict, s: np.ndarray, lo: float, hi: float) -> float | None:
    """Price of the smallest smoothed volume strictly between ``lo`` and ``hi``."""
    best = None
    for i, v in enumerate(s):
        px = p["base"] + (i + 0.5) * p["row"]
        if lo < px < hi and (best is None or v < best[1]):
            best = (px, float(v))
    return best[0] if best else None


def vol_between(p: dict, lo: float, hi: float) -> float:
    return float(sum(v for i, v in enumerate(p["vol"]) if lo <= p["base"] + (i + 0.5) * p["row"] <= hi))


# ---------------------------------------------------------------- the day against the window
def poc_moves(rows: Sequence[dict], n: int = MOVES) -> list[dict]:
    out = [{"day": b["day"], "move": round(b["poc"] - a["poc"], 2)} for a, b in zip(rows, rows[1:], strict=False)]
    return out[-n:]


def rank_of(moves: Sequence[dict]) -> int | None:
    if not moves:
        return None
    last = abs(moves[-1]["move"])
    return 1 + sum(1 for m in moves[:-1] if abs(m["move"]) > last)


def swing(rows: Sequence[dict], pct: float = SWING_PCT) -> dict | None:
    """The last CONFIRMED zig-zag leg before the day (daily highs / lows, ``pct`` reversals) and how much of it the
    day's opposite extreme gave back (a rally is measured to the day's low, a decline to its high)."""
    rs = list(rows[:-1])
    if len(rs) < 3:
        return None
    f = pct / 100
    piv: list[tuple[str, float, str]] = []
    trend, hi, lo = None, (rs[0]["high"], rs[0]["day"]), (rs[0]["low"], rs[0]["day"])
    for r in rs[1:]:
        if trend is None:
            hi = max(hi, (r["high"], r["day"]), key=lambda z: z[0])
            lo = min(lo, (r["low"], r["day"]), key=lambda z: z[0])
            if r["low"] <= hi[0] * (1 - f) and hi[1] < r["day"]:
                piv.append(("hi", *hi))
                trend, lo = "down", (r["low"], r["day"])
            elif r["high"] >= lo[0] * (1 + f) and lo[1] < r["day"]:
                piv.append(("lo", *lo))
                trend, hi = "up", (r["high"], r["day"])
        elif trend == "up":
            if r["high"] >= hi[0]:
                hi = (r["high"], r["day"])
            elif r["low"] <= hi[0] * (1 - f):
                piv.append(("hi", *hi))
                trend, lo = "down", (r["low"], r["day"])
        else:
            if r["low"] <= lo[0]:
                lo = (r["low"], r["day"])
            elif r["high"] >= lo[0] * (1 + f):
                piv.append(("lo", *lo))
                trend, hi = "up", (r["high"], r["day"])
    if len(piv) < 2:
        return None
    a, b = piv[-2], piv[-1]
    d = rows[-1]
    up = b[0] == "hi"
    gave = (b[1] - d["low"]) / (b[1] - a[1]) if up else (d["high"] - b[1]) / (a[1] - b[1])
    return {"dir": "rally" if up else "decline", "from": a[1], "from_day": a[2], "to": b[1], "to_day": b[2],
            "given_back": round(100 * gave), "with": "low" if up else "high"}


def half_hours(rth: Sequence[dict]) -> list[tuple[str, float]]:
    """Volume per cash half hour from 15-minute bars: [("09:30", v), ...]."""
    acc: dict[str, float] = {}
    for b in rth:
        t = b["ts"]
        k = f"{t.hour:02d}:{0 if t.minute < 30 else 30:02d}"
        acc[k] = acc.get(k, 0.0) + float(b.get("volume") or 0)
    return sorted(acc.items())


def facilitation(day_rth: Sequence[dict], hist: Sequence[Sequence[dict]]) -> list[dict]:
    """Each half hour of the day vs the median of the same half hour over the window (1.0 = a normal half hour)."""
    base: dict[str, list[float]] = {}
    for rth in hist:
        for k, v in half_hours(rth):
            base.setdefault(k, []).append(v)
    out = []
    for k, v in half_hours(day_rth):
        med = median(base[k]) if base.get(k) else None
        out.append({"t": k, "vol": round(v), "x": round(v / med, 2) if med else None})
    return out


def _extreme_time(rth: Sequence[dict], high: bool) -> time | None:
    if not rth:
        return None
    key = (lambda b: b["high"]) if high else (lambda b: -b["low"])
    best = max(rth, key=lambda b: (key(b), -b["ts"].timestamp()))
    return best["ts"].time()


def tells(rows: Sequence[dict], day_rth: Sequence[dict], row: float) -> list[dict]:
    """TTWD's daily auction rules on our rows (his words in ``rule``; not tested on our data)."""
    out: list[dict] = []
    d = rows[-1]
    rng = d["range"] or 0.0
    t_hi, t_lo = _extreme_time(day_rth, True), _extreme_time(day_rth, False)
    need = max(3 * row, TAIL_SHARE * rng)
    if d["tail_low"] >= need and t_lo is not None and t_lo < LATE:
        out.append({"dir": "up", "name": "Buying tail", "text": f"{d['tail_low']:g} points of excess at the low "
                    f"({d['low']:g}, made {t_lo:%H:%M}).", "rule": "Buy at the next open after a buying tail."})
    if d["tail_high"] >= need and t_hi is not None and t_hi < LATE:
        out.append({"dir": "down", "name": "Selling tail", "text": f"{d['tail_high']:g} points of excess at the high "
                    f"({d['high']:g}, made {t_hi:%H:%M}).", "rule": "Sell at the next open after a selling tail."})
    if t_lo is not None and t_lo >= LATE and d["close_pct"] <= 15:
        out.append({"dir": "down", "name": "Low made last", "text": f"The low ({d['low']:g}) printed at {t_lo:%H:%M} "
                    "and the close sat on it: no excess, the auction was still probing lower at the bell.",
                    "rule": "An incomplete auction gives the next session permission to probe lower."})
    if t_hi is not None and t_hi >= LATE and d["close_pct"] >= 85:
        out.append({"dir": "up", "name": "High made last", "text": f"The high ({d['high']:g}) printed at {t_hi:%H:%M} "
                    "and the close sat on it: no excess at the top.",
                    "rule": "An incomplete auction gives the next session permission to probe higher."})
    if len(rows) >= 2:
        a = rows[-2]
        if a["close"] <= a["val"] and d["close"] >= d["vah"] and d["poc"] > a["poc"]:
            out.append({"dir": "up", "name": "Two-day value turn up", "text": "Close went from below value to above "
                        f"value across two sessions and the POC rose ({a['poc']:g} -> {d['poc']:g}).",
                        "rule": f"Anchor that must hold: {a['poc']:g}; invalid if the next POC prints at or below it."})
        if a["close"] >= a["vah"] and d["close"] <= d["val"] and d["poc"] < a["poc"]:
            out.append({"dir": "down", "name": "Two-day value turn down", "text": "Close went from above value to "
                        f"below value across two sessions and the POC fell ({a['poc']:g} -> {d['poc']:g}).",
                        "rule": f"Anchor that must hold: {a['poc']:g}; invalid if the next POC prints at or above it."})
    k = 0
    for a, b in zip(rows[-2::-1], rows[::-1], strict=False):
        if b["poc"] < a["poc"]:
            k += 1
        else:
            break
    if k >= 3:
        out.append({"dir": "down", "name": f"Waterfall POCs ({k} lower)", "text": f"The POC fell {k} sessions in a row.",
                    "rule": "Trend = value migrating one way; sell into strength while it lasts."})
    k = 0
    for a, b in zip(rows[-2::-1], rows[::-1], strict=False):
        if b["poc"] > a["poc"]:
            k += 1
        else:
            break
    if k >= 3:
        out.append({"dir": "up", "name": f"Rising POCs ({k} higher)", "text": f"The POC rose {k} sessions in a row.",
                    "rule": "Trend = value migrating one way; buy pullbacks while it lasts."})
    return out


def where_value(d: dict, comp: dict) -> str:
    if d["vah"] <= comp["val"] + 3:
        return "below the window's value area"
    if d["val"] >= comp["vah"] - 3:
        return "above the window's value area"
    return "inside the window's value area"


def sets_up(d: dict, comp: dict, nds: Sequence[dict], last: float | None, lo: float, hi: float) -> list[dict]:
    """Reference levels for the next session, highest first."""
    lv = [{"price": d["vah"], "label": "Day value high"}, {"price": d["poc"], "label": "Day POC (first destination)"},
          {"price": d["val"], "label": "Day value low"}, {"price": comp["val"], "label": "Window value low"},
          {"price": comp["vah"], "label": "Window value high"}, {"price": comp["poc"], "label": "Window POC"},
          {"price": lo, "label": "Window low"}, {"price": hi, "label": "Window high"}]
    for a, b in d.get("singles") or []:
        lv.append({"price": (a + b) / 2, "label": f"Single prints {a:g}-{b:g}"})
    for n in nds:
        lv.append({"price": n["price"], "label": "Volume node"})
    if last is not None:
        lv.append({"price": last, "label": "Last (overnight)", "last": True})
    ref = last if last is not None else d["close"]
    keep = [x for x in lv if abs(x["price"] - ref) <= max(0.04 * ref, 3 * (d["vah"] - d["val"]))]
    seen, out = set(), []
    for x in sorted(keep, key=lambda z: -z["price"]):
        k = round(x["price"])
        if k in seen and not x.get("last"):
            continue
        seen.add(k)
        out.append({**x, "price": round(x["price"], 2)})
    return out


# ---------------------------------------------------------------- vol complex flags
def vol_flags(vol: dict, vix_hist: dict[date, float] | None, here_days: Sequence[date]) -> list[str]:
    out = []
    v, v3 = vol.get("VIX") or {}, vol.get("VIX3M") or {}
    if v.get("spark") and v3.get("spark") and v.get("date") == v3.get("date"):
        a, b = v["spark"], v3["spark"]
        n = min(len(a), len(b))
        inv = [x > y for x, y in zip(a[-n:], b[-n:])]
        if inv and inv[-1]:
            k = next((i for i, x in enumerate(reversed(inv[:-1]), 1) if x), None)
            out.append(f"VIX {a[-1]:g} above VIX3M {b[-1]:g}" + (f": first close above since {k} sessions ago" if k and k > 1
                       else ", second close in a row" if k else f": first close above in {n - 1}+ sessions"))
    for name in ("VVIX", "COR1M", "VIX"):
        s = (vol.get(name) or {}).get("spark") or []
        if len(s) >= 11:
            w = s[-11:-1]
            if s[-1] > max(w):
                out.append(f"{name} {s[-1]:g}: highest close in two weeks")
            elif s[-1] < min(w):
                out.append(f"{name} {s[-1]:g}: lowest close in two weeks")
    if vix_hist and here_days:
        xs = [vix_hist[d] for d in here_days if d in vix_hist]
        if xs:
            out.append(f"Last time value sat here ({here_days[0]:%b} {here_days[0].day}"
                       + (f"-{here_days[-1]:%b} {here_days[-1].day}" if len(here_days) > 1 else "")
                       + f"): VIX closed {min(xs):g}-{max(xs):g}")
    return out


# ---------------------------------------------------------------- build
def build(bars: Sequence[dict], rows: Sequence[dict], spec: pf.Spec, last: float | None = None,  # noqa: PLR0913
          basis: float | None = None, snaps: dict | None = None, vol: dict | None = None,
          vix_hist: dict[date, float] | None = None) -> dict | None:
    """Everything the 'Where the value went' section shows, for the last row in ``rows``."""
    if len(rows) < 6:
        return None
    d = rows[-1]
    day = date.fromisoformat(d["day"])
    before, ses = cash_days(bars, day)
    if len(before) < 10 or day not in ses:
        return None
    comp_bars = [b for x in before for b in ses[x]["rth"]]
    cp = pf.profile(comp_bars, spec.row)
    va = pf.value_area(cp) if cp else None
    if not va:
        return None
    comp = {**va, "low": cp["low"], "high": cp["high"], "volume": cp["volume"], "sessions": len(before),
            "from": before[0].isoformat(), "to": before[-1].isoformat()}
    nds, s = nodes(cp)
    below = [n for n in nds if n["price"] <= d["poc"]]
    above = [n for n in nds if n["price"] > d["poc"]]
    lo_n = max(below, key=lambda n: n["price"]) if below else None
    hi_n = min(above, key=lambda n: n["price"]) if above else None
    thin = thinnest(cp, s, lo_n["price"], hi_n["price"]) if lo_n and hi_n else None
    dp = pf.profile(ses[day]["rth"], spec.row)
    in_comp = vol_between(cp, d["val"], d["vah"])
    filled = round(100 * vol_between(dp, d["val"], d["vah"]) / in_comp) if in_comp > 0 else None
    widths = [r["vah"] - r["val"] for r in rows if date.fromisoformat(r["day"]) >= before[0]]
    moves = poc_moves(rows)
    poc_cash = d["poc"] - basis if basis is not None else None
    here = [date.fromisoformat(r["day"]) for r in rows[:-1] if date.fromisoformat(r["day"]) >= before[0]
            and r["val"] <= d["vah"] and r["vah"] >= d["val"]]       # past value areas overlapping the day's
    rows_win = [r for r in rows if date.fromisoformat(r["day"]) >= before[0]]
    out = {
        "day": d["day"], "comp": comp, "nodes": [{k: round(v, 2) for k, v in n.items()} for n in nds],
        "node_lo": lo_n["price"] if lo_n else None, "node_hi": hi_n["price"] if hi_n else None, "thinnest": thin,
        "filled": filled, "where": where_value(d, comp),
        "poc": d["poc"], "poc_prev": rows[-2]["poc"], "poc_move": round(d["poc"] - rows[-2]["poc"], 2),
        "poc_rank": rank_of(moves), "moves": moves, "width": d["vah"] - d["val"],
        "width_med": round(median(widths), 1) if widths else None, "swing": swing(rows_win or rows),
        "facilitation": facilitation(ses[day]["rth"], [ses[x]["rth"] for x in before]),
        "tells": tells(rows, ses[day]["rth"], spec.row),
        "sets_up": sets_up(d, comp, nds, last, cp["low"], cp["high"]),
        "chart_rows": [{k: r[k] for k in ("day", "val", "vah", "poc", "close", "high", "low")} for r in rows[-CHART_DAYS:]],
        "profile": {"base": cp["base"], "row": cp["row"], "comp": [round(float(x)) for x in cp["vol"]],
                    "smooth": [round(float(x)) for x in s],
                    "day_base": dp["base"] if dp else None, "day": [round(float(x)) for x in dp["vol"]] if dp else []},
        "here_days": [x.isoformat() for x in here], "last": last,
        "options": options_read(snaps, day, poc_cash) if snaps and spec.cash == "SPX" else None,
        "vol_flags": vol_flags(vol or {}, vix_hist, here) if spec.cash == "SPX" else []}
    return out
