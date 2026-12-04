"""AI-complex setup scan - pure rules (2026-12-03). Descriptor only (rule 4); no AI (rule 7).

Mithil 12/03: "goal is to trade ... just give me stock daily based on ... step 2 setup". The dark-pool leg
has no tested edge on its own (2 tests, 250 days, every band crosses 0), so it is only the SHORTLIST; the
setup is his swing method - a mean-reversion pullback on the 4H chart into support, never a chase.

RULE v1 - frozen 2026-12-03 (change only with a dated log line, same as the seven tests):
  shortlist   dark 1W > 1 and 2W > 1 and 1W >= 2W, own base (1W / own 3M) >= 1.2,
              options > 50% bullish on >= 1,000 contracts
  pulled back close >= 4% under the highest close of the last 10 sessions AND 4H RSI(14) <= 45
  at support  any of: within 2% of the swing VWAP (anchored at the swing low), inside the Fib 38.2-61.8%
              retracement (+-1%), or 0-3% above the put wall (<= 60 DTE, chain no older than 5 days)
  no chase    the day's gain < 5%
  SETUP = all four. WATCH = shortlist names with a buy zone below price (the zone a pullback must reach).
Every SETUP and WATCH name goes into desk_picks (source "ai_setup") so the paper track scores it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd

from trading_intel.grader.technicals import frame, swing

OWN_BASE_MIN = 1.2
BULL_MIN = 50.0
OPT_VOL_MIN = 1000.0
HI_LOOKBACK = 10
PULLBACK_PCT = 4.0
RSI4H_MAX = 45.0
AVWAP_BAND = 0.02
FIB_PAD = 0.01
WALL_ABOVE = 0.03
CHASE_D1 = 5.0


def shortlist_misses(dark: Mapping[str, Any], bull: float | None, opt_vol: float | None) -> list[str]:
    """Why a name is NOT on the shortlist (empty list = it is)."""
    miss: list[str] = []
    w1, w2, base = dark.get("w1"), dark.get("w2"), dark.get("base")
    if w1 is None or w2 is None:
        return ["no dark data"]
    if not (w1 > 1 and w2 > 1):
        miss.append("dark < 1")
    elif w1 < w2:
        miss.append("dark streak broke")
    if base is None or base < OWN_BASE_MIN:
        miss.append(f"own base {base:.2f}x" if base is not None else "no 3M base")
    if opt_vol is None or opt_vol < OPT_VOL_MIN:
        miss.append(f"{int(opt_vol or 0):,} contracts")
    elif bull is None or bull <= BULL_MIN:
        miss.append(f"options {bull:.0f}%" if bull is not None else "no options split")
    return miss


def _zones(sw: Any, put_wall: float | None) -> list[tuple[str, float, float]]:
    z: list[tuple[str, float, float]] = []
    if sw.avwap:
        z.append(("VWAP", sw.avwap * (1 - AVWAP_BAND), sw.avwap * (1 + AVWAP_BAND)))
    z.append(("Fib 38-62", sw.fibs[0.618] * (1 - FIB_PAD), sw.fibs[0.382] * (1 + FIB_PAD)))
    if put_wall:
        z.append(("Put wall", float(put_wall), float(put_wall) * (1 + WALL_ABOVE)))
    return z


def evaluate(daily: pd.DataFrame, h4: pd.DataFrame, put_wall: float | None = None) -> dict[str, Any]:
    """One shortlisted name: daily bars (o,h,l,c,v, oldest first, last row = today) + 4H bars.

    Returns the four checks, the support hits, the buy zone (highest zone a 4% pullback reaches) and
    ``setup``."""
    d = frame(daily)
    c = float(d["c"].iloc[-1])
    d1 = (c / float(d["c"].iloc[-2]) - 1) * 100 if len(d) > 1 else 0.0
    hi = float(d["c"].iloc[-HI_LOOKBACK:].max())
    dd = (c / hi - 1) * 100
    r4 = float(frame(h4)["rsi"].iloc[-1]) if len(h4) > 15 else None
    sw = swing(daily)
    zones = _zones(sw, put_wall)
    hits = [n for n, lo, top in zones if lo <= c <= top]
    pulled = dd <= -PULLBACK_PCT and r4 is not None and r4 <= RSI4H_MAX
    chase = d1 >= CHASE_D1
    cap = hi * (1 - PULLBACK_PCT / 100)  # a zone counts only where the 4% pullback rule is also met
    best = None
    for n, lo, top in zones:
        t = min(top, cap)
        if lo <= t and lo < c and (best is None or t > best[2]):
            best = (n, lo, t)
    s50 = d["sma50"]
    slope = float(s50.iloc[-1] / s50.iloc[-11] - 1) * 100 if len(s50.dropna()) > 11 else None
    return {
        "close": c,
        "d1": d1,
        "off_high": dd,
        "rsi4h": r4,
        "pulled": bool(pulled),
        "support": hits,
        "chase": bool(chase),
        "setup": bool(pulled and hits and not chase),
        "zone": None if best is None else {"type": best[0], "lo": round(best[1], 2), "hi": round(best[2], 2),
                                           "dist": round((best[2] / c - 1) * 100, 1)},
        "avwap": sw.avwap,
        "fib382": sw.fibs[0.382],
        "fib618": sw.fibs[0.618],
        "put_wall": put_wall,
        "sma50_slope": slope,
    }
