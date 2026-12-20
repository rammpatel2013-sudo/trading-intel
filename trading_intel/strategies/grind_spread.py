"""grind_spread - created 2026-12-19 (Mithil 21:21 "Yes" to locking the rule and scoring it nightly). Pure maths, no I/O.

The 0DTE "grind" credit-spread alert from the intraday risk-reversal test (doc claude/rr-bf-divergence-test-20261219.md,
research research/rr_bf_div_test_20261219/). Frozen here exactly as tested; paper-scored nightly on REAL quotes and
kept silent until it passes PASS_RULE and Mithil says yes.

  1. 3-minute SPX bars from 09:30. Per bar, from the 0DTE SPXW tape: median trade IV of 25-delta puts and calls
     (|delta| 0.18-0.32) and of at-the-money options (|delta| 0.42-0.58), 3+ prints each, carried 2 bars at most.
     RR = 25d put IV - 25d call IV (vol points).
  2. Grind = the last 30 min moved at least 1 sigma (sigma from the ATM IV) and price is within 0.25 sigma of the
     day's high (up) / low (down). 10:00-14:00 (bar start). 15-min cooldown per side.
  3. RR residual = the 15-min RR change (clipped) minus what the price move alone gives (frozen pooled slope:
     -2.626 vol pts per 1 sigma of 15-min move, puts cheapen as SPX rises).
       drop:  puts bid harder than the drop explains (residual >= +0.17)  -> SELL a put spread
              puts not bid (residual <= -2.33)                              -> WAIT (the drop kept going)
       rally: puts staying bid (cheapened 3.11+ less than the rally gives) -> SELL a call spread
              puts cheapening as normal (>= +0.30 more than expected)       -> WAIT
     (thresholds = the test's thirds, 100 events / 25 days, 11/12-12/18.)
  4. Strike (Mithil 20:59 "strike selection is key"): the FARTHEST strike 10-150 pts out that still pays >= $0.75
     on the 15-wide spread (natural price: short bid - long ask). 25 days: 78% win, +$28 a trade (Nov -$45, Dec +$92).
  5. Out when the loss reaches 3x the credit (spread mid >= 4x credit; filled at the natural price), else held to
     the close. $1.20 per contract per side. 10-wide is scored as a shadow.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

VERSION = "v1-2026-12-19"
SIGNAL = "GRIND_SPREAD_PAPER"

BAR_MIN = 3
FIRST_T, LAST_T = 600, 840          # bar start, minutes after midnight (10:00-14:00)
COOLDOWN_BARS = 5
MIN_PRINTS = 3
FFILL_BARS = 2
GRIND_SIGMA = 1.0
NEAR_EXTREME_SIGMA = 0.25
YEAR_MIN = 525_600                  # the feed quotes 0DTE IV on calendar time
RR_CLIP = (-15.3524, 17.5337)       # 2% / 98% of the 15-min RR change in the test
RR_SLOPE, RR_ICPT = -2.62598, -0.14356
SELL_DN, WAIT_DN = 0.1748, -2.3313   # residual thirds, drop side
SELL_UP, WAIT_UP = -3.1061, 0.2985   # rally side (sign flipped: + = puts cheapened more than expected)

WIDTH, SHADOW_WIDTH = 15.0, 10.0
MIN_CREDIT = 0.75
MIN_OUT, MAX_OUT = 10.0, 150.0
STOP_X = 4.0                         # spread mid >= 4x credit  = loss of 3x the credit
COMMISSION = 1.20
PASS_RULE = {"min_n": 30, "min_avg": 0.0, "weeks_positive": 3}


def bars_3m(minutes: Iterable[tuple[int, float, float, float]]) -> list[dict]:
    """``minutes`` = (minute of day, high, low, close) for 09:30-15:59 -> 3-min bars (t = bar start)."""
    out: dict[int, dict] = {}
    for m, h, lo, c in sorted(minutes):
        if m < 570 or m >= 960:
            continue
        t = 570 + (m - 570) // BAR_MIN * BAR_MIN
        b = out.get(t)
        if b is None:
            out[t] = {"t": t, "h": h, "l": lo, "c": c}
        else:
            b["h"], b["l"], b["c"] = max(b["h"], h), min(b["l"], lo), c
    return [out[t] for t in sorted(out)]


def attach_vol(bars: list[dict], vol: dict[int, tuple]) -> None:
    """``vol[t]`` = (ivp25, n_put, ivc25, n_call, iv_atm, n_atm) for bar start t. Adds RR / ATM (vol points)."""
    last: dict[str, tuple[float | None, int]] = {"p": (None, 99), "c": (None, 99), "a": (None, 99)}
    for b in bars:
        v = vol.get(b["t"])
        vals = {"p": (v[0], v[1]), "c": (v[2], v[3]), "a": (v[4], v[5])} if v else {}
        for k in ("p", "c", "a"):
            x, n = vals.get(k, (None, 0))
            if x is not None and n is not None and n >= MIN_PRINTS:
                last[k] = (float(x), 0)
            else:
                last[k] = (last[k][0], last[k][1] + 1)
            b["iv" + k] = last[k][0] if last[k][1] <= FFILL_BARS else None
        b["RR"] = (b["ivp"] - b["ivc"]) * 100 if b["ivp"] is not None and b["ivc"] is not None else None
        b["ATM"] = b["iva"] * 100 if b["iva"] is not None else None
    atm = [b["ATM"] for b in bars]
    fill = None
    for i, x in enumerate(atm):            # carry forward, then back for the opening bars
        fill = x if x is not None else fill
        bars[i]["ATMf"] = fill
    first = next((x for x in atm if x is not None), None)
    for b in bars:
        if b["ATMf"] is None:
            b["ATMf"] = first


def sigma(spot: float, atm_pts: float, minutes: float) -> float:
    return spot * atm_pts / 100 * math.sqrt(max(minutes, 0.0) / YEAR_MIN)


def label(side: str, rr_conf: float) -> str | None:
    if side == "dn":
        return "SELL" if rr_conf >= SELL_DN else "WAIT" if rr_conf <= WAIT_DN else None
    return "SELL" if rr_conf <= SELL_UP else "WAIT" if rr_conf >= WAIT_UP else None


def events(bars: Sequence[dict]) -> list[dict]:
    """Grind events with their RR read. One dict per event that gets a SELL / WAIT call."""
    out, last = [], {"up": -99, "dn": -99}
    hod, lod = -math.inf, math.inf
    for i, b in enumerate(bars):
        hod, lod = max(hod, b["h"]), min(lod, b["l"])
        if not (FIRST_T <= b["t"] <= LAST_T) or i < 10 or not b.get("ATMf"):
            continue
        s30 = sigma(b["c"], b["ATMf"], 30)
        ret10 = b["c"] - bars[i - 10]["c"]
        for side in ("up", "dn"):
            if side == "up":
                cond = ret10 >= GRIND_SIGMA * s30 and b["c"] >= hod - NEAR_EXTREME_SIGMA * s30
            else:
                cond = ret10 <= -GRIND_SIGMA * s30 and b["c"] <= lod + NEAR_EXTREME_SIGMA * s30
            if not cond or i - last[side] < COOLDOWN_BARS:
                continue
            last[side] = i
            r0, r1 = bars[i - 5].get("RR"), b.get("RR")
            if r0 is None or r1 is None:
                continue
            d_rr = min(max(r1 - r0, RR_CLIP[0]), RR_CLIP[1])
            z5 = (b["c"] - bars[i - 5]["c"]) / s30
            res = d_rr - (RR_SLOPE * z5 + RR_ICPT)
            rr_conf = -res if side == "up" else res
            grp = label(side, rr_conf)
            if grp is None:
                continue
            out.append({"t": b["t"], "entry_min": b["t"] + BAR_MIN, "side": side, "spot": b["c"],
                        "group": grp, "rr_conf": round(rr_conf, 3), "sigma_rest": round(
                            sigma(b["c"], b["ATMf"], 960 - b["t"] - BAR_MIN), 1)})
    return out


def pick_strike(quotes: dict, spot: float, side: str, width: float = WIDTH,
                min_credit: float = MIN_CREDIT) -> tuple[float, float] | None:
    """Farthest short strike (10-150 pts out) whose spread pays >= ``min_credit`` at the natural price.
    ``quotes`` = {(strike, cp): (bid, ask)} at the entry minute. Returns (short strike, credit) or None."""
    cp, sg = ("P", -1) if side == "dn" else ("C", 1)
    ks = sorted({k for (k, c) in quotes if c == cp and MIN_OUT <= (k - spot) * sg <= MAX_OUT},
                key=lambda k: -abs(k - spot))
    for k in ks:
        s, lg = quotes.get((k, cp)), quotes.get((k + sg * width, cp))
        if not s or not lg or s[0] is None or lg[1] is None:
            continue
        cr = s[0] - lg[1]
        if cr >= min_credit:
            return k, round(cr, 2)
    return None


def walk(path: Sequence[dict], k: float, side: str, width: float, credit: float, close: float) -> dict:
    """``path`` = quote dicts for each minute AFTER entry, in order ({"m": minute, (k, cp): (bid, ask), ...}).
    Stop when the spread mid reaches STOP_X x credit (filled at the natural price), else settle at ``close``."""
    cp, sg = ("P", -1) if side == "dn" else ("C", 1)
    lk = k + sg * width
    for q in path:
        s, lg = q.get((k, cp)), q.get((lk, cp))
        if not s or not lg or None in (*s, *lg):
            continue
        mid = (s[0] + s[1]) / 2 - (lg[0] + lg[1]) / 2
        if mid >= STOP_X * credit:
            pts = credit - (s[1] - lg[0])
            return {"exit": "stop", "exit_min": q["m"], "pnl_pts": round(pts, 2),
                    "usd": round(pts * 100 - 4 * COMMISSION, 2)}
    intr = max(0.0, min(width, (k - close) if cp == "P" else (close - k)))
    pts = credit - intr
    return {"exit": "settled", "exit_min": 960, "pnl_pts": round(pts, 2), "usd": round(pts * 100 - 2 * COMMISSION, 2)}


def hhmm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def score(trades: Sequence[dict]) -> list[dict]:
    """Rows per (group, width): n / win % / avg $ / total $, plus whether SELL 15-wide passes PASS_RULE
    (n >= 30, avg > 0, each of the last 3 weeks > 0)."""
    groups: dict = {}
    for t in trades:
        groups.setdefault((t["group"], t["width"]), []).append(t)
    out = []
    for (g, w), v in sorted(groups.items()):
        usd = [t["usd"] for t in v]
        weeks: dict = {}
        for t in v:
            weeks.setdefault(t.get("week", ""), []).append(t["usd"])
        last3 = [sum(weeks[k]) for k in sorted(weeks)[-PASS_RULE["weeks_positive"]:]]
        passes = (g == "SELL" and w == WIDTH and len(v) >= PASS_RULE["min_n"]
                  and sum(usd) / len(v) > PASS_RULE["min_avg"]
                  and len(last3) == PASS_RULE["weeks_positive"] and all(x > 0 for x in last3))
        out.append({"group": g, "width": w, "n": len(v), "win": round(100 * sum(x > 0 for x in usd) / len(v)),
                    "avg": round(sum(usd) / len(v)), "total": round(sum(usd)), "passes": passes})
    return out
