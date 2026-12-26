"""Value shift for the Auction tab (2026-12-24): how far the day's value area moved, and is that speeding up or fading.

Alma 12/20: rises that keep halving = buyers tiring. One case, untested: shown, never an alert.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np


def value_shift(rows: Sequence[dict[str, Any]], n: int = 5) -> dict[str, Any] | None:
    """How far the middle of the day's value area moved from the day before, newest last. ``rows`` = auction daily rows
    {day, val, vah}. Holiday half sessions with under a quarter of the usual volume are left out."""
    vol = [r["volume"] for r in rows if r.get("volume")]
    if vol:
        usual = float(np.median(vol))
        rows = [r for r in rows if not r.get("volume") or r["volume"] >= usual / 4]
    if len(rows) < 4:
        return None
    mid = [(r["val"] + r["vah"]) / 2 for r in rows]
    mv = [{"day": rows[i]["day"], "pts": round(mid[i] - mid[i - 1], 1)} for i in range(1, len(rows))][-n:]
    a, b = mv[-2]["pts"], mv[-1]["pts"]
    if a * b < 0:
        word = "turned up" if b > 0 else "turned down"
    else:
        word = ("rising" if b >= 0 else "falling") + (", faster" if abs(b) > abs(a) else ", slower")
    three = [x["pts"] for x in mv[-3:]]
    fading = len(three) == 3 and all(x > 0 for x in three) and three[1] <= 0.6 * three[0] and three[2] <= 0.6 * three[1]
    return {"moves": mv, "word": "rising, but each step is much smaller" if fading else word}
