"""Wall-hold read (Lakha / Mithil's call-wall conviction framework) from optionsdata.ai, per name, every ~5 min.

Walls: in the next weekly (Friday) expiry, the call strike ABOVE spot with the largest gamma $ OI is the call wall, the put strike
BELOW spot with the largest gamma $ OI the put wall (within WALL_BAND of spot). OI-based - no dealer sign is known.

The 3 conditions (call-wall-conviction, 2026-10-27):
  1 level stable      the same wall strike on the last STABLE_READS reads
  2 price at level    spot within AT_PCT of the wall
  3 vol offered       the wall strike's IV fell against the ATM IV since the reference read (~30 min earlier):
                      d = (wall_iv_now - wall_iv_ref) - (atm_iv_now - atm_iv_ref) <= -VOL_STEP
read: 'hold' = 1+2+3; 'test' = 2 with the wall IV BID against ATM (d >= +VOL_STEP: buyers paying up for the strike,
the wall is being pushed); 'near' = 1+2 with the IV flat; '-' otherwise. Descriptors only (rule 4).
"""

from __future__ import annotations

from datetime import datetime, timedelta

WALL_BAND = 0.15
AT_PCT = 0.006
VOL_STEP = 0.002          # 0.2 vol points (IVs are decimals)
STABLE_READS = 3
REF_MINUTES = 30


def pick_walls(gmap: dict[tuple[float, str], float], spot: float) -> tuple[tuple[float, float] | None,
                                                                          tuple[float, float] | None]:
    """((call wall strike, gamma $), (put wall strike, gamma $)) from {(strike, 'C'|'P'): gamma $ OI}."""
    calls = [(k, abs(g)) for (k, cp), g in gmap.items() if cp == "C" and spot < k <= spot * (1 + WALL_BAND)]
    puts = [(k, abs(g)) for (k, cp), g in gmap.items() if cp == "P" and spot * (1 - WALL_BAND) <= k < spot]
    cw = max(calls, key=lambda x: x[1]) if calls and max(c[1] for c in calls) > 0 else None
    pw = max(puts, key=lambda x: x[1]) if puts and max(p[1] for p in puts) > 0 else None
    return cw, pw


def _ref(hist: list[dict], now: datetime) -> dict | None:
    """The read closest to REF_MINUTES before ``now`` (or the first of the day)."""
    if not hist:
        return None
    target = now - timedelta(minutes=REF_MINUTES)
    older = [h for h in hist if h["ts"] <= target]
    return older[-1] if older else hist[0]


def read(side: str, now_row: dict, hist: list[dict]) -> str:
    """side 'cw' | 'pw'. ``now_row`` / ``hist`` rows carry spot, atm_iv, <side>_k, <side>_iv, ts."""
    k, iv, spot, atm = now_row.get(f"{side}_k"), now_row.get(f"{side}_iv"), now_row.get("spot"), now_row.get("atm_iv")
    if not k or not spot:
        return "-"
    last = [h.get(f"{side}_k") for h in hist[-(STABLE_READS - 1):]] + [k]
    stable = len(last) >= STABLE_READS and len(set(last)) == 1
    at = abs(spot / k - 1) <= AT_PCT
    ref = _ref(hist, now_row["ts"])
    d = None
    if ref and iv is not None and atm is not None and ref.get(f"{side}_iv") is not None and ref.get("atm_iv") is not None \
            and ref.get(f"{side}_k") == k:
        d = (iv - ref[f"{side}_iv"]) - (atm - ref["atm_iv"])
    if at and stable and d is not None and d <= -VOL_STEP:
        return "hold"
    if at and d is not None and d >= VOL_STEP:
        return "test"
    if at and stable:
        return "near"
    return "-"
