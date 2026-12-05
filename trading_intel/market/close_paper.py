"""Close paper tests (2026-12-05) - pure maths, no database. Job: scheduler/jobs/close_paper.py.

Two reads from this chat that passed or half-passed a first look, now scored every night on paper (nothing traded,
nothing drawn) before anything goes on a cockpit as a rule:

  z16   at 15:30, SPX above or below its zero line projected to the close (gamma sign flip of today's expiry, OI +
        volume so far, 10 minutes to expiry, naive dealer sign). Pred = toward the line. First look (26 sessions,
        claude/trifecta-last30-test-20261205.md): 74-76% - beats the baseline but overlaps plain mean reversion.
  mid   at 14:00 and 15:00, the Call/Put Centre midpoint of BUYERS in the last 30 minutes (size-weighted strike of
        0DTE call buys and of put buys, averaged; >= 50 contracts each side). Scored as a close target vs spot:
        |close - mid| vs |close - spot| and "within 10 pts" (the fly zone). First look
        (claude/call-put-center-test-20261205.md): afternoon buyers' MID closer than spot, n = 14 - not yet a result.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

T_CLOSE = 10 / 525600   # 10 minutes in years: the line "projected to the close"
MIN_SIDE = 50


def _gamma(S: float, K: float, iv: float, t: float) -> float:
    iv = min(3.0, max(0.03, iv))
    d1 = (math.log(S / K) + 0.5 * iv * iv * t) / (iv * math.sqrt(t))
    return math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi) / (S * iv * math.sqrt(t))


def zero_line(book: Iterable[tuple[float, str, float, float]], spot: float, t: float = T_CLOSE) -> float | None:
    """book: (strike, cp, contracts (OI + volume), iv). Gamma sign change nearest spot within +-1.5%."""
    rows = [(k, 1.0 if cp == "C" else -1.0, q, iv) for k, cp, q, iv in book if q and iv and iv > 0]
    if not rows or not spot:
        return None
    best, prev, px = None, None, None
    for i in range(151):
        x = spot * (1 - 0.015 + i * 0.0002)
        v = sum(sg * q * _gamma(x, k, iv, t) for k, sg, q, iv in rows)
        if prev is not None and v != 0 and prev != 0 and (v > 0) != (prev > 0):
            z = px - prev * (x - px) / (v - prev)
            if best is None or abs(z - spot) < abs(best - spot):
                best = z
        prev, px = v, x
    return best


def centre_mid(buys: Iterable[tuple[float, str, float]], min_side: int = MIN_SIDE) -> tuple[float | None, int]:
    """buys: (strike, cp, contracts) of BUYER prints in the window -> (midpoint of call and put centres, contracts)."""
    c = p = cn = pn = 0.0
    for k, cp, n in buys:
        if cp == "C":
            c += k * n
            cn += n
        else:
            p += k * n
            pn += n
    if cn < min_side or pn < min_side:
        return None, int(cn + pn)
    return (c / cn + p / pn) / 2, int(cn + pn)


def score_side(spot: float | None, level: float | None, close: float | None) -> tuple[int | None, bool | None]:
    """pred = +1 if the level is above spot (expect up), -1 below; hit = close moved that way."""
    if spot is None or level is None or level == spot:
        return None, None
    pred = 1 if level > spot else -1
    if close is None or close == spot:
        return pred, None
    return pred, (close > spot) == (pred > 0)
