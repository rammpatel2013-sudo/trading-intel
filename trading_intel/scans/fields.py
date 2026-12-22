"""Per-stock numbers the scans need beyond a year of daily bars (2026-12-22). Pure functions, no DB."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

GL_MONTHS = 3
RED, BLUE = (3, 5, 8, 10, 12, 15), (30, 35, 40, 45, 50, 60)     # Dr. Wish's weekly averages


def green_line(months: Sequence[tuple[date, float]], today: date) -> tuple[float | None, date | None]:
    """(price, month) of the newest green line: a monthly high that was the all-time high and then stood for at least
    3 finished months. ``months`` = (any day in the month, that month's high), oldest first. Today's month may break
    the line (that is the breakout), so it is not used to draw it."""
    done = [(d, h) for d, h in months if (d.year, d.month) != (today.year, today.month) and h and h > 0]
    top, when, held = 0.0, None, 0
    line: tuple[float | None, date | None] = (None, None)
    for d, h in done:
        if h > top:
            top, when, held = h, d, 0
        else:
            held += 1
        if held >= GL_MONTHS:
            line = (top, when)
    # a line already broken in a finished month is history: the newest all-time high has not stood 3 months yet
    return line if line[0] == top else (None, None)


def ema_last(xs: Sequence[float], n: int) -> float | None:
    if len(xs) < n:
        return None
    a, e = 2 / (n + 1), xs[0]
    for x in xs[1:]:
        e += a * (x - e)
    return e


def rwb(weekly_closes: Sequence[float]) -> int | None:
    """1 = every short weekly average is above every long one, 0 = not, None = under 60 weeks of history."""
    r, b = [ema_last(weekly_closes, n) for n in RED], [ema_last(weekly_closes, n) for n in BLUE]
    if any(x is None for x in r + b):
        return None
    return int(min(r) > max(b))  # type: ignore[type-var]


def pct_rank(window: Sequence[float]) -> float:
    """Excel PERCENTRANK of the last value inside the window, 0..1."""
    return sum(x < window[-1] for x in window) / (len(window) - 1)


def strength(closes: Sequence[float], bench: Sequence[float]) -> tuple[int, int] | None:
    """(1-month strength, thrust) the way @jfsrev's table does it: price / RSP on the same days, ranked in its own last
    21 sessions; thrust = 60% last 7 sessions + 40% last 21 + 0.1 x the change of the 7-session rank over 3 sessions.
    Checked 2026-12-22 against his 2026-11-02 table: 40 of 40 numbers equal."""
    if len(closes) < 21 or len(closes) != len(bench):
        return None
    r = [c / b if b else math.nan for c, b in zip(closes, bench, strict=True)]
    if any(math.isnan(x) for x in r[-21:]):
        return None
    m, w, w3 = pct_rank(r[-21:]), pct_rank(r[-7:]), pct_rank(r[-10:-3])
    return round(100 * m), round(100 * (0.6 * w + 0.4 * m + 0.1 * (w - w3)))


def yoy(quarters: Sequence[tuple[date, float | None]]) -> float | None:
    """Latest quarter vs the one about a year earlier, %. None when either is missing or last year was not positive."""
    q = [(d, v) for d, v in sorted(quarters) if v is not None]
    if len(q) < 2:
        return None
    d1, v1 = q[-1]
    old = [v for d, v in q[:-1] if 330 <= (d1 - d).days <= 400]
    if not old or old[-1] <= 0:
        return None
    return round((v1 / old[-1] - 1) * 100, 1)


def atr_level(sma50: float, atr: float, k: float) -> float:
    """The price that sits k normal daily moves above the 50-day on @jfsrev's rule: (P/S - 1) / (ATR/P) = k."""
    return (sma50 + math.sqrt(sma50 * sma50 + 4 * k * sma50 * atr)) / 2
