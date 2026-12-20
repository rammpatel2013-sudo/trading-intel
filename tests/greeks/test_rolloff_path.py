"""Gamma + vanna roll-off path (2026-12-19)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from trading_intel.greeks import rolloff_path as rp
from trading_intel.greeks.black_scholes import bs_gamma, bs_vanna
from trading_intel.greeks.defs import settlement_dt, years_to_settlement

BOOK = date(2026, 12, 18)  # Friday, December quarterly


def _chain(rows):
    return pd.DataFrame(rows, columns=["strike", "cp", "iv", "oi", "expiry"])


def test_horizon_is_first_monthly_20_days_out():
    assert rp.horizon_end(BOOK) == date(2027, 1, 15)
    assert rp.horizon_end(date(2026, 11, 27)) == date(2026, 12, 18)  # 21 days out
    assert rp.horizon_end(date(2026, 12, 1)) == date(2027, 1, 15)  # 17 days to Dec 18 -> next month


def test_step_dates_near_dailies_then_weekly_ends():
    exps = [date(2026, 12, d) for d in (21, 22, 23, 24, 28, 29, 30, 31)]
    exps += [date(2027, 1, d) for d in (4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 22)]
    got = rp.step_dates(exps, BOOK)
    assert got == [*exps[:8], date(2027, 1, 8), date(2027, 1, 15)]
    assert len(rp.step_dates(exps, BOOK, max_steps=5)) == 5
    assert rp.step_dates(exps, BOOK, max_steps=5)[-1] == date(2027, 1, 15)


def test_now_bar_matches_hand_sum_and_naive_sign():
    s = 700.0
    rows = [
        (700.0, "C", 0.2, 1000, date(2026, 12, 24)),
        (680.0, "P", 0.25, 3000, date(2027, 1, 15)),
    ]
    r = rp.rolloff_path(_chain(rows), s, BOOK)
    asof = settlement_dt(BOOK)  # Friday 16:00; 12/24 is a 13:00 half day
    t = np.array(
        [
            years_to_settlement(date(2026, 12, 24), asof),
            years_to_settlement(date(2027, 1, 15), asof),
        ]
    )
    k, iv = np.array([700.0, 680.0]), np.array([0.2, 0.25])
    w = np.array([1000.0, -3000.0]) * 100
    g = float(np.sum(w * bs_gamma(s, k, iv, t)) * s * s * 0.01 / 1e9)
    v = float(np.sum(w * bs_vanna(s, k, iv, t)) * s * 0.01 / 1e9)
    assert r["steps"][0]["gamma"] == pytest.approx(g)
    assert r["steps"][0]["vanna"] == pytest.approx(v)


def test_expired_contracts_leave_and_flip_is_found():
    # long call gamma expires on 12/24; the short put (Jan 15) is what is left
    rows = [
        (700.0, "C", 0.2, 20000, date(2026, 12, 24)),
        (700.0, "P", 0.2, 3000, date(2027, 1, 15)),
    ]
    r = rp.rolloff_path(_chain(rows), 700.0, BOOK)
    labels = [x["label"] for x in r["steps"]]
    assert labels[0] == "now" and labels[-1] == "2027-01-15"
    assert r["steps"][0]["gamma"] > 0
    after = next(x for x in r["steps"] if x["date"] == "2026-12-24")
    assert after["gamma"] < 0
    assert r["gamma"]["flip_after"] == "2026-12-24"
    assert r["steps"][-1]["gamma"] == 0.0 and r["steps"][-1]["is_monthly"]


def test_book_day_and_empty_rows_ignored():
    rows = [(700.0, "C", 0.2, 1000, BOOK), (700.0, "C", 0.0, 1000, date(2026, 12, 24))]
    assert rp.rolloff_path(_chain(rows), 700.0, BOOK) == {"found": False, "reason": "empty book"}


def test_zero_line_and_push_point():
    # calls above spot, puts below: long gamma up top, short gamma down low -> one zero line in between
    rows = []
    for k in range(680, 721, 2):
        rows.append((float(k), "C", 0.2, 4000 if k >= 700 else 100, date(2026, 12, 31)))
        rows.append((float(k), "P", 0.2, 4000 if k <= 700 else 100, date(2026, 12, 31)))
    r = rp.rolloff_path(_chain(rows), 700.0, BOOK)
    now = r["steps"][0]
    assert r["strike_step"] == 2.0
    assert now["zero_line"] is not None and 690 < now["zero_line"] < 710
    assert now["most_short"] < now["zero_line"] < now["most_long"]
    assert now["em"] == pytest.approx(700 * 0.2 / np.sqrt(252), rel=1e-6)
