"""surface_read maths (2026-12-20): one side per strike, put->call ramp, fixed-strike change, tiles, verdict words."""
from __future__ import annotations

from datetime import date

from trading_intel.vol import surface_read as sr


def book(spot: float, level: float, tilt: float, put_gap: float = 0.0) -> list[dict]:
    """IV (decimal) = level + tilt * (1 - k/spot0); puts carry an extra put_gap (vendor put/call gap)."""
    rows = []
    for k in range(5000, 9001, 25):
        base = level + tilt * (1 - k / 7000)
        rows.append({"strike": float(k), "cp": "C", "iv": base, "oi": 10})
        rows.append({"strike": float(k), "cp": "P", "iv": base + put_gap, "oi": 10})
    return rows


def test_unchanged_surface_reads_zero_even_when_price_moves():
    t = sr.compare(book(7000, 0.18, 0.6), book(7200, 0.18, 0.6), 7000, 7200)
    assert t is not None and abs(t["at_price"]) < 1e-9 and abs(t["insurance"]) < 1e-9 and abs(t["upside"]) < 1e-9
    # headline still moves: price slid down the curve (sticky strike) -> all of it is "slide"
    assert t["headline"] < -1.0 and abs(t["slide"] - t["headline"]) < 1e-9


def test_put_call_gap_change_has_no_step():
    a = sr.compare(book(7000, 0.18, 0.6, put_gap=0.0), book(7000, 0.18, 0.6, put_gap=0.01), 7000, 7000)
    chg = [g["chg"] for g in a["grid"]]
    steps = [abs(y - x) for x, y in zip(chg, chg[1:], strict=False)]
    assert max(steps) < 0.2          # a ramp, never a jump at the side switch


def test_tiles_read_insurance_and_upside():
    prev = book(7000, 0.18, 0.6)
    cur = [dict(r, iv=r["iv"] + (0.012 if r["strike"] < 6300 else (-0.02 if r["strike"] > 7400 else 0))) for r in prev]
    t = sr.compare(prev, cur, 7000, 7000)
    assert t["insurance"] > 1.0 and t["upside"] < -1.5 and abs(t["at_price"]) < 0.01


def test_smile_needs_enough_strikes():
    assert sr.smile([{"strike": 7000.0, "cp": "C", "iv": 0.2}], 7000) is None


def test_verdict_cases():
    t = {"insurance": 1.5, "upside": -2.0, "at_price": -0.6}
    v = sr.verdict(0.032, t)
    assert v["key"] == "rally_not_trusted" and v["wrong_way"] and v["words"]["insurance"] == "pricier"
    assert sr.verdict(0.02, {"insurance": -0.8, "upside": -0.5, "at_price": -0.5})["key"] == "fear_leaving"
    assert sr.verdict(0.02, {"insurance": 0.0, "upside": 0.9, "at_price": 0.1})["key"] == "rally_chased"
    assert sr.verdict(-0.015, {"insurance": 1.2, "upside": 0.5, "at_price": 0.8})["key"] == "real_fear"
    d = sr.verdict(-0.013, {"insurance": -0.7, "upside": 1.4, "at_price": 0.0})
    assert d["key"] == "drop_not_confirmed" and d["wrong_way"]
    assert sr.verdict(0.001, {"insurance": 0.1, "upside": 0.0, "at_price": 0.0})["key"] == "quiet"
    assert len(v["watch"]) == 3 and {k for k, _ in v["watch"]} == {"up", "side", "down"}


def test_pick_monthlies_skips_wednesday_vix_am_and_short_dated():
    ex = [date(2026, 12, 18), date(2027, 1, 15), date(2027, 1, 20), date(2027, 2, 17), date(2027, 2, 19),
          date(2027, 3, 19)]
    assert sr.pick_monthlies(ex, date(2026, 12, 18)) == [date(2027, 1, 15), date(2027, 2, 19)]
    assert sr.pick_monthlies(ex, date(2026, 12, 14)) == [date(2027, 1, 15), date(2027, 2, 19)]  # Dec-18 has 4 days
    assert sr.is_monthly(date(2026, 4, 2)) is False
