"""Stale-tick filter for SPX minute paths - ONE shared read helper (2026-12-01, build-queue 0u #3, Mithil 11/30).

A one-minute print that jumps more than ``JUMP_PTS`` from the minute before and snaps back the minute after (or
equals the prior close exactly) is a stale vendor tick, not a trade: 11/09 11:19 in the minute log, 11/24 13:03 in
bars_1m (high 7,237.17). Readers drop it before scoring; the stored rows are never touched (rule 8).

Used by: map_grade (grade v2), the nightly replay's scoring path (p1score.path_of) and rail_score through it.
Pure, no I/O, no imports beyond the standard library so the scripts/ side can import it as is.
"""

from __future__ import annotations

JUMP_PTS = 25.0


def _bad(prev: float, x: float, nxt: float | None, prior_close: float | None, jump: float) -> bool:
    if abs(x - prev) <= jump:
        return False
    if prior_close is not None and abs(x - prior_close) < 1e-6:
        return True
    return nxt is not None and abs(nxt - prev) <= jump


def clean_path(path: list[tuple[int, float]], *, prior_close: float | None = None,
               jump: float = JUMP_PTS) -> list[tuple[int, float]]:
    """[(minute, price)] sorted by minute -> the same list without stale one-minute ticks."""
    if len(path) < 2:
        return list(path)
    out = [path[0]]
    for i in range(1, len(path)):
        m, x = path[i]
        nxt = path[i + 1][1] if i + 1 < len(path) else None
        if _bad(out[-1][1], x, nxt, prior_close, jump):
            continue
        out.append((m, x))
    return out


def clean_bars(bars: list[tuple[int, float, float, float, float]], *, prior_close: float | None = None,
               jump: float = JUMP_PTS) -> list[tuple[int, float, float, float, float]]:
    """[(minute, open, high, low, close)] -> bars whose stale high / low wick (more than ``jump`` beyond both its
    own open/close and the neighbours' closes) is cut back to the body; a bar whose CLOSE is a stale tick is dropped.
    """
    closes = clean_path([(b[0], b[4]) for b in bars], prior_close=prior_close, jump=jump)
    keep = {m for m, _ in closes}
    out = []
    kept = [b for b in bars if b[0] in keep]
    for i, (m, o, h, lo, c) in enumerate(kept):
        ref = [c, o] + [kept[j][4] for j in (i - 1, i + 1) if 0 <= j < len(kept)]
        top, bot = max(ref), min(ref)
        if h - top > jump:
            h = max(o, c)
        if bot - lo > jump:
            lo = min(o, c)
        out.append((m, o, h, lo, c))
    return out
