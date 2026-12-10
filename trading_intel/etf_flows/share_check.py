"""Fund-size check for the leveraged-ETF close flow (2026-12-07).

Why: on 12/04 and 12/07 the vendor share count (FMP ``shares-float`` via CVForge) put TSLL at $42-45B when the
fund is ~$3-4B (~312M shares) - every close-flow total that day was ~$3-9B too big. Nothing checked the count.

The check needs no second vendor: a fund's size is compared with how much of it trades on a normal day
(median daily $ volume of its own 1-minute bars, last ~10 full sessions, from ``bars_1m``). Real single-stock
funds hold about 2-20 days of their trading (TSLL ~11, MSFU ~14, AAPU ~16, METU ~11, GGLL ~6); index funds held
long-term reach ~35 (SSO). TSLL with the bad count = ~100+ days. Too big -> the count is not trusted.

Only "too big" is checked: a too-small count understates the flow by a few $M, a too-big one by billions.
Not checked when there are fewer than ``MIN_SESSIONS`` full sessions of bars (new fund / fresh install).
Pure functions, descriptor only (rule 4).
"""

from __future__ import annotations

from collections.abc import Sequence
from statistics import median

MAX_DAYS_SINGLE = 40.0  # single-stock funds (registry verify=True): size <= 40 normal days of trading
MAX_DAYS = 120.0  # index / sector / commodity funds
MIN_SESSIONS = 3  # full sessions of bars needed before the check runs
MIN_BARS = 100  # 1-minute bars that make a session "full"


def normal_dollar_volume(days: Sequence[tuple[float, int]]) -> float | None:
    """Median daily $ volume over full sessions. ``days`` = (sum of close x volume, bar count) per session."""
    full = [usd for usd, n in days if n >= MIN_BARS and usd and usd > 0]
    return median(full) if len(full) >= MIN_SESSIONS else None


def limit_for(single_stock: bool) -> float:
    return MAX_DAYS_SINGLE if single_stock else MAX_DAYS


def check(shares: float | None, prev_close: float | None, dollar_volume: float | None,
          single_stock: bool) -> tuple[bool, float | None]:
    """(ok, days of normal trading the fund's size equals). ok=True when it can't be tested."""
    if not shares or not prev_close or not dollar_volume:
        return True, None
    days = float(shares) * float(prev_close) / float(dollar_volume)
    return days <= limit_for(single_stock), days


def why(symbol: str, shares: float, prev_close: float, days: float, single_stock: bool) -> str:
    size = shares * prev_close
    return (f"{symbol}: share count gives a ${size / 1e9:.1f}B fund = {days:.0f} days of its normal trading "
            f"(limit {limit_for(single_stock):.0f}) - vendor count looks wrong")
