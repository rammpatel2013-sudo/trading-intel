"""roll - put futures bars from before a contract roll on today's contract (2026-12-21).

bars_15m holds FMP's continuous ES / NQ: on roll day the price steps by the carry (Dec 14 -> 15, 2026: ES minus SPX
went from 2 to 65). Profiles, gaps and value areas that cross that step were mixing two price scales, and one "futures
minus cash" number cannot turn them into index points. Here every bar before a roll is moved by the step, at read time;
the stored bars stay as the vendor sent them. Pure functions, no I/O.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time
from statistics import median

MIN_STEP = 0.0025        # a day-to-day basis change above 0.25% of price is a roll (normal drift: ~0.02%)
SIDE = 13                # half a cash session of 15-minute bars on each side of the break
OPEN, CLOSE = time(9, 30), time(16, 0)


def basis_points(fut: Sequence[dict], cash: Sequence[dict]) -> list[tuple[datetime, float]]:
    """(bar time, futures minus cash) at every cash-session bar both have."""
    c = {b["ts"]: b["close"] for b in cash if b.get("close") and OPEN <= b["ts"].time() < CLOSE}
    return [(b["ts"], float(b["close"]) - float(c[b["ts"]])) for b in fut if b.get("close") and b["ts"] in c]


def _clean(pts: list[tuple[datetime, float]], tol: float) -> list[tuple[datetime, float]]:
    """Drop a day whose basis is off while the days on both sides agree with each other (one bad vendor day)."""
    days: dict[date, list[float]] = {}
    for t, v in pts:
        days.setdefault(t.date(), []).append(v)
    ds = sorted(days)
    med = [median(days[d]) for d in ds]
    bad = {ds[i] for i in range(1, len(ds) - 1)
           if abs(med[i + 1] - med[i - 1]) <= tol and abs(med[i] - med[i - 1]) > tol and abs(med[i] - med[i + 1]) > tol}
    return [p for p in pts if p[0].date() not in bad]


def find_rolls(fut: Sequence[dict], cash: Sequence[dict]) -> list[dict]:
    """[{"at": first bar of the new contract, "step": points}], oldest first."""
    if not fut:
        return []
    tol = MIN_STEP * float(fut[-1]["close"] or fut[-1]["high"])
    pts = _clean(basis_points(fut, cash), tol)
    v = [x for _, x in pts]
    out: list[dict] = []
    j = 3
    while j <= len(v) - 3:
        if abs(median(v[j:j + SIDE]) - median(v[max(j - SIDE, 0):j])) <= tol:
            j += 1
            continue
        k = max(range(j, min(j + SIDE, len(v) - 2)), key=lambda q: abs(v[q] - v[q - 1]))   # the break itself
        step = median(v[k:k + 2 * SIDE]) - median(v[max(k - 2 * SIDE, 0):k])
        if abs(step) <= tol:
            j += 1
            continue
        t0, t1 = pts[k - 1][0], pts[k][0]
        between = [(a, b) for a, b in zip(fut, fut[1:], strict=False) if t0 < b["ts"] <= t1
                   and b.get("open") is not None and a.get("close") is not None]
        miss = lambda ab, st=step: abs(float(ab[1]["open"]) - float(ab[0]["close"]) - st)  # noqa: E731
        best = min(between, key=miss, default=None)       # the bar that opens one step away from the last close
        if best is not None and miss(best) <= 0.5 * abs(step):
            at = best[1]["ts"]
        else:                                             # no clean step: the evening re-open between the two sessions
            at = next((b["ts"] for b in fut if t0 < b["ts"] <= t1 and b["ts"].time() >= time(18)), t1)
        out.append({"at": at, "step": round(step * 4) / 4})
        j = k + SIDE
    return out


def adjust(fut: Sequence[dict], rolls: Sequence[dict]) -> list[dict]:
    """New bars, every price before a roll moved by its step (several rolls add up). The latest contract is untouched."""
    if not rolls:
        return list(fut)
    out = []
    for b in fut:
        add = sum(r["step"] for r in rolls if b["ts"] < r["at"])
        out.append({**b, **{k: b[k] + add for k in ("open", "high", "low", "close") if b.get(k) is not None}} if add else b)
    return out
