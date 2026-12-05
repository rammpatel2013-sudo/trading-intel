"""Full-chain SPX ledger maths (2026-12-05): roll, OI cap, expiry drop, AM/PM kept apart, health by group."""

from datetime import date

import pytest

from trading_intel.positions.ledger_full import (
    DayRow,
    Pos,
    cap_to_oi,
    dte_group,
    groups_for,
    health,
    morning_health,
    roll,
)

D1, D2 = date(2026, 12, 3), date(2026, 12, 4)
DEC18, DEC4 = date(2026, 12, 18), date(2026, 12, 4)
PUT = ("PM", DEC18, 6800.0, "P")
PUT_AM = ("AM", DEC18, 6800.0, "P")
ZERO = ("PM", DEC4, 7000.0, "C")


def test_cap_keeps_sign_and_ignores_missing_oi():
    assert cap_to_oi(-5000.0, 2500) == -2500.0
    assert cap_to_oi(300.0, 2500) == 300.0
    assert cap_to_oi(300.0, None) == 300.0
    assert cap_to_oi(0.0, 10) == 0.0
    assert cap_to_oi(50.0, 0) == 0.0


def test_roll_sums_raw_and_caps_carried_book():
    # the 12/05 example: ledger says customers long 4,000, this morning's OI is 2,500, then net buy 300
    book = {PUT: Pos(pos=4000.0, pos_cap=4000.0)}
    out = roll(book, {PUT: DayRow(oi=2500.0, net=300.0, dte=14)}, D2)
    assert out[PUT].pos == 4300.0  # raw never capped (the sign test)
    assert out[PUT].pos_cap == 2800.0  # trimmed to 2,500 then + 300


def test_roll_drops_expired_and_zero_and_carries_untraded():
    book = {ZERO: Pos(100.0, 100.0), PUT: Pos(-200.0, -200.0)}
    out = roll(book, {ZERO: DayRow(oi=150.0, net=50.0, dte=0)}, D2)
    assert ZERO not in out  # expires today -> gone after the day
    assert out[PUT] == Pos(-200.0, -200.0)  # not traded today, carried unchanged
    out2 = roll(out, {PUT: DayRow(oi=900.0, net=200.0, dte=13)}, date(2026, 12, 7))
    assert PUT not in out2  # back to zero -> no row


def test_am_and_pm_same_strike_are_separate_contracts():
    rows = {PUT: DayRow(oi=1000.0, net=10.0, dte=15), PUT_AM: DayRow(oi=5000.0, net=-40.0, dte=15)}
    out = roll({}, rows, D1)
    assert out[PUT].pos == 10.0 and out[PUT_AM].pos == -40.0


def test_health_matches_pos_ledger_definitions():
    h = health([(4000.0, 2500.0), (-100.0, 1000.0), (0.0, 500.0)])
    assert h["n"] == 3 and h["impossible_n"] == 1
    assert h["impossible_size_pct"] == pytest.approx(100 * 4000 / 4100, abs=0.01)
    assert h["excess_pct"] == pytest.approx(100 * 1500 / 4100, abs=0.01)
    assert h["oi_cov_pct"] == pytest.approx(100 * 2600 / 4000, abs=0.01)
    assert health([])["impossible_size_pct"] is None


def test_groups():
    assert dte_group(0) == "dte_0" and dte_group(1) == "dte_1" and dte_group(7) == "dte_2_7"
    assert (
        dte_group(30) == "dte_8_30" and dte_group(90) == "dte_31_90" and dte_group(91) == "dte_91p"
    )
    assert set(groups_for(PUT, 14)) == {"all", "pm", "dte_8_30", "pm_0_30"}
    assert set(groups_for(PUT_AM, 14)) == {"all", "am", "dte_8_30"}
    assert "pm_0_30" not in groups_for(PUT, 31)


def test_morning_health_scores_yesterdays_book_on_todays_oi():
    book = {PUT: Pos(pos=4000.0, pos_cap=2600.0)}
    rows = {PUT: DayRow(oi=2500.0, net=0.0, dte=14), PUT_AM: DayRow(oi=None, net=5.0, dte=14)}
    hl = morning_health(book, rows)
    assert (
        hl[("all", "pos")]["impossible_n"] == 1 and hl[("all", "pos")]["n"] == 1
    )  # no-OI row not scored
    assert hl[("all", "pos_cap")]["excess_pct"] == pytest.approx(100 * 100 / 2600, abs=0.01)
    assert ("am", "pos") not in hl
