"""vol/skew_hist.py - the one-time skew history maths (0088 skew board, 2026-12-02)."""

from datetime import date, timedelta

import numpy as np
import pytest

from trading_intel.vol import rr_history as RR
from trading_intel.vol import skew_hist as SH


def _bars(day: date, spot: float, expiries: list[date], put_vol: float, call_vol: float) -> list[tuple]:
    """Exact Black-Scholes closes for a flat put wing / call wing (as-traded spot, the module's own rate)."""
    out = []
    r = RR.short_rate(day)
    for e in expiries:
        t = (e - day).days / 365
        for cp, vol, ks in (("P", put_vol, np.arange(0.6 * spot, 1.03 * spot, 2.5)),
                            ("C", call_vol, np.arange(0.97 * spot, 1.4 * spot, 2.5))):
            px, _ = RR.bs_price_delta(spot, ks, t, r, np.full(len(ks), vol), cp)
            out += [(e, cp, float(k), day, float(p)) for k, p in zip(ks, px, strict=True)]
    return out


def test_rows_from_bars_constant_maturity_recovers_the_wings():
    day = date(2026, 11, 20)
    exps = [day + timedelta(days=d) for d in (21, 49, 84)]
    rows = SH.rows_from_bars({day: 100.0}, _bars(day, 100.0, exps, 0.60, 0.45))
    r = rows[day]
    assert r["n_exp"] == 3
    assert r["skew25"] == pytest.approx(0.15, abs=0.01)
    assert r["skew25_60"] == pytest.approx(0.15, abs=0.01)
    assert 0.44 <= r["iv30"] <= 0.61 and 0.44 <= r["iv60"] <= 0.61


def test_rows_from_bars_skips_days_without_a_usable_expiry():
    day = date(2026, 11, 20)
    far = [day + timedelta(days=150)]                # beyond 100 days: not a term point
    assert SH.rows_from_bars({day: 100.0}, _bars(day, 100.0, far, 0.6, 0.45)) == {}
    assert SH.rows_from_bars({}, _bars(day, 100.0, [day + timedelta(days=30)], 0.6, 0.45)) == {}


def test_tasks_cover_every_monthly_in_the_window_both_sides():
    start = date(2026, 1, 2)
    spot = {start + timedelta(days=i): 100.0 + i * 0.1 for i in range(0, 60)}
    t = SH.tasks_for("HOOD", spot, start)
    exps = {x[1] for x in t}
    assert len(exps) >= 4 and {x[2] for x in t} == {"P", "C"}
    assert all(x[0].startswith("O:HOOD") and x[4] <= x[5] for x in t)
    assert all(SH.DTE_LO <= (x[1] - x[4]).days <= SH.DTE_HI for x in t)
    assert SH.option_root("BRK.B") == SH.option_root("BRK-B") == "BRKB"


def test_fetch_bars_flattens():
    tasks = [("O:X1", date(2026, 1, 16), "P", 90.0, date(2026, 1, 2), date(2026, 1, 3))]
    got = SH.fetch_bars(lambda tk, a, b: [(a, 1.5)], tasks, workers=2)
    assert got == [(date(2026, 1, 16), "P", 90.0, date(2026, 1, 2), 1.5)]


def test_atm_iv_by_strike_at_the_price():
    day = date(2026, 11, 20)
    b = _bars(day, 100.0, [day + timedelta(days=35)], 0.50, 0.50)
    puts = [(k, c) for e, cp, k, d, c in b if cp == "P"]
    calls = [(k, c) for e, cp, k, d, c in b if cp == "C"]
    assert SH.atm_iv(100.0, 35 / 365, RR.short_rate(day), puts, calls) == pytest.approx(0.50, abs=0.005)
    assert SH.atm_iv(100.0, 35 / 365, RR.short_rate(day), [], []) is None
    rows = SH.rows_from_bars({day: 100.0}, _bars(day, 100.0, [day + timedelta(days=d) for d in (21, 49, 84)], 0.5, 0.5))
    assert rows[day]["iv30"] == pytest.approx(0.50, abs=0.01) and rows[day]["iv60"] == pytest.approx(0.50, abs=0.01)
