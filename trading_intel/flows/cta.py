"""CTA trend model with per-window flip levels (2026-11-25, monday1 #22, McElligott gap G2).

Nomura's CTA read (Charlie McElligott) runs several time-series trend models on each index, each looking back
a different window, weights them, and quotes the PRICE at which each window's signal flips ("holding SPX above
7,043 flips the 12-month window long", 11/24/26; the 12-month window = 46% of the signal). Our old model was one
sign (close vs its 50-day average) with no flip level. This one is a free, public-data replica:

* windows 1 / 3 / 6 / 12 months (21 / 63 / 126 / 252 sessions), weights 0.08 / 0.16 / 0.30 / 0.46 (12m = 46%).
* each window's signal = the sign of its return, its strength = return / (vol x sqrt(window)) clipped to +-1.
* score = sum(weight x strength) in [-1, 1]; position = score x (target vol / realized vol, capped);
  $ = position x assumed CTA AUM (``CTA_AUM``, an estimate - read the sign and the levels, rank the $).
* FLIP LEVEL of a window for the NEXT close = the close ``window - 1`` sessions back (the price the window's
  return is measured from once tomorrow's bar is in). Cross it and that window's sign flips.
* ``shock_table`` re-prices the score for next-close moves of -5% .. +5% (Nomura: "+4% shock -> +$34B").

Pure functions on a close series (oldest first). Descriptor only (rule 4): the weights are a public
replication, not Nomura's model; the AUM is an assumption.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

WINDOWS: tuple[int, ...] = (21, 63, 126, 252)
WEIGHTS: tuple[float, ...] = (0.08, 0.16, 0.30, 0.46)
NAMES = {21: "1m", 63: "3m", 126: "6m", 252: "12m"}
VOL_WINDOW = 63
SHOCKS: tuple[float, ...] = (-0.05, -0.04, -0.03, -0.02, -0.01, 0.0, 0.01, 0.02, 0.03, 0.04, 0.05)


def _vol(closes: Sequence[float], n: int = VOL_WINDOW) -> float | None:
    c = [float(x) for x in closes[-(n + 1):]]
    if len(c) < 21:
        return None
    r = [math.log(b / a) for a, b in zip(c[:-1], c[1:])]
    m = sum(r) / len(r)
    v = sum((x - m) ** 2 for x in r) / max(len(r) - 1, 1)
    return math.sqrt(v * 252.0)


def _strength(ret: float, vol_ann: float | None, window: int) -> float:
    if not vol_ann:
        return 1.0 if ret > 0 else -1.0 if ret < 0 else 0.0
    t = ret / (vol_ann * math.sqrt(window / 252.0))
    return max(-1.0, min(1.0, t))


def window_signals(closes: Sequence[float], price: float | None = None) -> list[dict]:
    """Per-window signal for a close at ``price`` (default: the last close) measured over ``closes``."""
    c = [float(x) for x in closes]
    vol = _vol(c)
    p = float(price) if price is not None else c[-1]
    offset = 0 if price is None else 1  # a hypothetical NEXT close looks back one bar less
    out = []
    for w, wt in zip(WINDOWS, WEIGHTS):
        if len(c) < w + 1 - offset:
            continue
        base = c[-(w + 1 - offset)]
        ret = p / base - 1.0
        out.append({"window": NAMES[w], "sessions": w, "weight": wt, "base": base, "ret": ret,
                    "sign": 1 if ret > 0 else -1 if ret < 0 else 0, "strength": _strength(ret, vol, w)})
    return out


def score(sigs: Sequence[dict]) -> float:
    tw = sum(s["weight"] for s in sigs) or 1.0
    return sum(s["weight"] * s["strength"] for s in sigs) / tw


def flip_levels(closes: Sequence[float]) -> list[dict]:
    """For the NEXT close: each window's flip price (the close it will be measured from) and its side now."""
    c = [float(x) for x in closes]
    last = c[-1]
    out = []
    for w, wt in zip(WINDOWS, WEIGHTS):
        if len(c) < w:
            continue
        lvl = c[-w]
        out.append({"window": NAMES[w], "weight": wt, "flip": lvl, "dist_pct": (lvl / last - 1.0) * 100.0,
                    "now": "long" if last > lvl else "short" if last < lvl else "flat"})
    return sorted(out, key=lambda r: r["flip"])


def model(closes: Sequence[float], *, target_vol: float = 0.12, w_max: float = 2.0,
          aum_usd: float = 300e9) -> dict | None:
    """The full CTA read for one index (closes oldest first, >= 253 sessions for all four windows)."""
    c = [float(x) for x in closes if x]
    if len(c) < 64:
        return None
    vol = _vol(c)
    scaler = min(target_vol / vol, w_max) if vol else 1.0
    sigs = window_signals(c)
    sc = score(sigs)
    pos = sc * scaler
    table = []
    for sh in SHOCKS:
        p = c[-1] * (1.0 + sh)
        sc2 = score(window_signals(c, p))
        table.append({"move_pct": sh * 100.0, "price": p, "score": sc2,
                      "flow_usd": (sc2 - sc) * scaler * aum_usd})
    return {
        "last": c[-1], "vol_63d": vol, "vol_scaler": scaler, "score": sc,
        # 2026-11-30 (McElligott round 2, Q1): his -100..+100 signal score and the +-2% / +-4% $ he quotes
        "score_100": round(sc * 100.0, 1),
        "key_moves": [{"move_pct": r["move_pct"], "price": round(r["price"], 2), "flow_usd": r["flow_usd"],
                       "score_100": round(r["score"] * 100.0, 1)}
                      for r in table if abs(abs(r["move_pct"]) - 2.0) < 1e-9 or abs(abs(r["move_pct"]) - 4.0) < 1e-9],
        "regime": "long" if sc > 0.2 else "short" if sc < -0.2 else "flat / mixed",
        "position": pos, "position_usd": pos * aum_usd, "aum_usd": aum_usd,
        "windows": sigs, "flips": flip_levels(c), "shock_table": table,
        "n_closes": len(c), "complete": len(c) >= max(WINDOWS) + 1,
        "note": "public replica (1/3/6/12-month trend, 12m = 46% weight); $ = assumed CTA AUM - rank it",
    }
