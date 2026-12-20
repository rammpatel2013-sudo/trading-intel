"""vanna_regime (2026-12-20): one book -> the stored vanna-regime numbers; the 'all three at a bottom' marks."""
from datetime import date, datetime, timedelta

import pytest

from trading_intel.greeks import defs as D
from trading_intel.greeks import vanna_regime as VR

DAY = date(2026, 12, 17)
ASOF = datetime(2026, 12, 17, 10, 0)
CURVE = D.RateCurve(((0.25, 0.04),), "test", DAY)


def _legs(days=(0, 1, 3, 8, 9, 30), iv=0.20, oi=1000.0):
    out = []
    for dd in days:
        for k in range(6800, 7401, 25):
            out.append({"e": DAY + timedelta(days=dd), "fam": "PM", "k": float(k), "cOI": oi, "pOI": oi,
                        "cIV": iv, "pIV": iv})
    return out


def test_columns_split_and_add_up():
    r = VR.regime_read(_legs(), 7100.0, ASOF, CURVE)
    assert set(r) == set(VR.COLS)
    assert r["vex_near_bn"] == pytest.approx(r["vex_c_near_bn"] + r["vex_p_near_bn"], abs=1e-5)
    assert r["vex_all_bn"] == pytest.approx(r["vex_c_all_bn"] + r["vex_p_all_bn"], abs=1e-5)
    assert r["chex_all_bn"] == pytest.approx(r["chex_c_all_bn"] + r["chex_p_all_bn"], abs=1e-5)
    strikes = len(range(6800, 7401, 25))
    assert r["oi_all"] == 6 * strikes * 2 * 1000.0
    assert r["oi_near"] == 3 * strikes * 2 * 1000.0              # 1, 3, 8 days: 0DTE and 9 / 30 days are not near
    assert r["vex_near_oi"] == pytest.approx(r["vex_near_bn"] * D.BN / r["oi_near"], rel=1e-4)
    assert r["gex_calls_bn"] > 0 and r["gex_puts_bn"] > 0          # each side shown as a size
    assert r["iv_7d"] == pytest.approx(0.20, abs=1e-6) and r["iv_30d"] == pytest.approx(0.20, abs=1e-6)


def test_near_window_matches_the_stock_page_definition():
    from trading_intel.greeks.vanna_near import NEAR_MAX_DAYS, NEAR_MIN_DAYS

    assert (NEAR_MIN_DAYS, NEAR_MAX_DAYS) == (1, 8)
    only_far = VR.regime_read(_legs(days=(0, 9, 30)), 7100.0, ASOF, CURVE)
    assert only_far["oi_near"] == 0 and only_far["vex_near_bn"] == 0 and only_far["vex_near_oi"] is None


def test_bad_or_missing_iv_and_oi_are_dropped():
    legs = _legs(days=(3,))
    legs[0]["cIV"] = 25.0          # broken vendor IV -> no greek (D3)
    legs[1]["pOI"] = 0
    r = VR.regime_read(legs, 7100.0, ASOF, CURVE)
    assert r["oi_all"] == (len(legs) * 2 - 2) * 1000.0
    assert VR.regime_read([], 7100.0, ASOF, CURVE) is None
    assert VR.regime_read(_legs(), 0.0, ASOF, CURVE) is None


def test_bottom_marks_need_all_three_low_against_their_own_window():
    rows = [{"vex_near_bn": 1.0, "vex_all_bn": 10.0, "vex_near_oi": 1000.0} for _ in range(VR.BOTTOM_WINDOW - 1)]
    rows.append({"vex_near_bn": 0.3, "vex_all_bn": 3.0, "vex_near_oi": 300.0})     # all three at 0.30 of the high
    rows.append({"vex_near_bn": 0.3, "vex_all_bn": 9.0, "vex_near_oi": 300.0})     # total not low -> no mark
    m = VR.bottom_marks(rows)
    assert m[0] == {"shares": None, "bottom": False}                               # not enough history yet
    assert m[VR.BOTTOM_WINDOW - 1]["bottom"] and m[VR.BOTTOM_WINDOW - 1]["shares"] == [0.3, 0.3, 0.3]
    assert not m[VR.BOTTOM_WINDOW]["bottom"]
    rows[-1]["vex_all_bn"] = None
    assert VR.bottom_marks(rows)[-1] == {"shares": None, "bottom": False}
