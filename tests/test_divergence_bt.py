"""divergence_bt (2026-12-14): walk-forward backtest of the weekly divergence rule, no look-ahead."""
from datetime import date, timedelta

import numpy as np

from trading_intel.equity import divergence_bt as B


def _bars(seed: int, n: int = 700):
    rng = np.random.default_rng(seed)
    dates, d = [], date(2023, 1, 2)
    while len(dates) < n:
        if d.weekday() < 5:
            dates.append(d)
        d += timedelta(days=1)
    c = 20 * np.exp(np.cumsum(rng.normal(0, 0.025, n)))
    return dates, c * 1.01, c * 0.99, c


def test_backtest_shapes_and_no_lookahead() -> None:
    bars = {f"S{i}": _bars(i) for i in range(6)}
    r = B.backtest(bars, list(bars))
    assert r["names"] == 6
    assert r["baseline"][4]["n"] > 0
    assert set(r["groups"]) >= {"bull|seen|any", "bear|confirmed|A"}
    # truncating the future must not change past signals (walk uses bars up to t only)
    wk, wh, wl, wc = B.dv.weekly(*bars["S1"])
    full = [x for x in B.walk(wk, wh, wl, wc) if x["week"] <= wk[110].isoformat()]
    cut = B.walk(wk[:111], wh[:111], wl[:111], wc[:111])
    assert [(x["week"], x["side"], x["kind"]) for x in full] == [(x["week"], x["side"], x["kind"]) for x in cut]
