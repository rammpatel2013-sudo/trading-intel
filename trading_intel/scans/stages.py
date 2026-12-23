"""ONE stage rule on every timeframe (2026-12-22). [stated] Mithil 12/22 05:15 "adding stage analysis to this to make it
uniform ... weekly, daily, 4 hr and 20 min", 05:18 "yes".

The rule is the Stages page's weekly rule (equity/sata.py: ten checks, 13-bar breakout, 10 / 30 / 40-bar averages, strength
against SPY), counted in BARS: a "13-week high" on the 4-hour chart is a 13-bar high. No second copy of the maths.
Weekly results equal compass_daily.sa_stage by construction. Descriptor only (rule 4).
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from trading_intel.equity import sata as S

MIN_BARS = 57                         # 52-bar strength average, compared with 4 bars ago
UNCLEAR = 13                          # sata's "base of unknown side"
FRAMES = {"W": "Weekly", "D": "Daily", "H": "4-hour", "M": "20-minute"}


def fill(x: np.ndarray, keep: np.ndarray) -> np.ndarray:
    """Carry the last value over bars a stock did not trade (not before its first bar)."""
    return np.where(keep, S.ffill(x), np.nan)


def run(h: np.ndarray, c: np.ndarray, v: np.ndarray, bench: np.ndarray, *, carry: bool = True) -> dict[str, np.ndarray]:
    """bars x stocks -> {stage 0-4 or 13, bars (bars in this stage), label, next (price that changes it), score}."""
    if c.shape[0] < MIN_BARS:
        z = np.zeros(c.shape, dtype=np.int16)
        return {"stage": z, "bars": z, "label": np.full(c.shape, "", dtype=object), "next": np.full(c.shape, np.nan),
                "score": z - 1}
    if carry:                         # a missed bar inside a stock's life would blank 40 bars of averages
        live = np.maximum.accumulate(np.isfinite(c), axis=0)
        h, c, v = fill(h, live), fill(c, live), np.where(live, np.nan_to_num(v), np.nan)
    w = S.score(c, h, v, bench, daily=False)
    st = S.stages(c, w)
    return {"stage": st["stage"], "bars": st["weeks"], "label": st["label"], "next": st["next"], "score": w["score"]}


def value(stage: np.ndarray) -> np.ndarray:
    """What a formula sees: 1 to 4, 0 = a base whose side is not clear yet, NaN = not enough history."""
    s = stage.astype(float)
    return np.where(stage == UNCLEAR, 0.0, np.where(stage == 0, np.nan, s))


def runs(times: Sequence[int], stage: np.ndarray) -> list[list[int]]:
    """[[first time, stage], ...] each time one stock's stage changes: what the chart background is drawn from."""
    out: list[list[int]] = []
    for t, s in zip(times, stage.tolist(), strict=True):
        s = 0 if s == 0 else 5 if s == UNCLEAR else int(s)      # 5 = unclear base
        if not out or out[-1][1] != s:
            out.append([int(t), s])
    return out
