"""tape_health 2026-12-04: tape vs its own normal, light market day vs capture short, plain alerts."""

from __future__ import annotations

from datetime import date

from trading_intel.scheduler.jobs import tape_health as th


def test_compares_to_itself_not_to_the_market_share():
    # 12/03 real numbers: 1.89M contracts vs our 2.19M normal, chain 5.15M vs 5.04M normal -> ok (was "thin" at 37%)
    vsm, mkt, st = th.classify(1_890_827, 2_190_000, 5_146_366, 5_040_000, [])
    assert st == "ok" and round(vsm) == 86 and round(mkt) == 102


def test_light_market_day_vs_capture_short():
    # 11/27 half day: tape 58% of normal, the whole market 69% -> light market day, not a fault
    assert th.classify(1_489_186, 2_550_000, 3_544_448, 5_140_000, [])[2] == "light"
    # tape 55% while the market is normal -> capture short
    assert th.classify(1_200_000, 2_190_000, 5_100_000, 5_040_000, [])[2] == "thin"
    # market volume not stored yet -> thin (we can't call it light)
    assert th.classify(1_200_000, 2_190_000, None, None, [])[2] == "thin"


def test_hole_wins():
    assert th.classify(2_200_000, 2_190_000, 5e6, 5e6, ["gap 11:18-11:42"])[2] == "hole"
    assert th.classify(200_000, 2_190_000, 5e6, 5e6, [])[2] == "hole"


def test_alert_lines_are_plain():
    base = {"date": date(2026, 11, 27), "prints": 151_689, "empty_rth_slots": None}
    light = th.alert_line(dict(base, status="light", vs_median_pct=58.0, market_pct=69.0))
    assert "LIGHT MARKET DAY" in light and "Nothing wrong" in light and "69%" in light
    thin = th.alert_line(dict(base, status="thin", vs_median_pct=55.0, market_pct=None))
    assert "CAPTURE SHORT" in thin and "not known" in thin
    hole = th.alert_line(dict(base, status="hole", vs_median_pct=90.0, market_pct=100.0, empty_rth_slots="gap 11:18-11:42"))
    assert "HOLE" in hole and "11:18" in hole
