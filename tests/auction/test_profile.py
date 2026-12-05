"""Auction maths (trading_intel/auction/profile.py) - 2026-12-05."""

from datetime import date, datetime, timedelta

import pytest

from trading_intel.auction import profile as pf
from tests.auction.fakes import bars

ES = pf.SPECS["ES"]
# ES 30-minute cash bars of 2026-12-03 (FMP via CVForge). The reference page's row for that day:
# value 7386-7424, POC 7408, range 78, close at 77%, 1,074k, clean.
D1203 = [(7355.0, 7388.5, 7354.0, 7380.75, 152361), (7380.75, 7388.75, 7370.5, 7386.5, 125805),
         (7386.5, 7396.75, 7371.5, 7392.0, 96670), (7391.75, 7420.0, 7389.75, 7409.25, 125091),
         (7409.25, 7421.5, 7407.25, 7415.75, 65503), (7415.5, 7424.5, 7412.25, 7420.5, 63605),
         (7420.25, 7432.25, 7417.0, 7420.75, 54232), (7420.5, 7426.5, 7402.5, 7408.5, 61034),
         (7408.5, 7413.5, 7398.0, 7403.5, 60241), (7403.5, 7413.0, 7401.5, 7402.0, 44687),
         (7402.0, 7407.25, 7394.25, 7399.5, 50918), (7399.75, 7415.5, 7399.5, 7408.25, 53623),
         (7408.25, 7417.5, 7403.25, 7414.0, 131763)]


def _d1203():
    t0 = datetime(2026, 12, 3, 9, 30)
    return [{"ts": t0 + timedelta(minutes=30 * i), "open": o, "high": h, "low": lo, "close": c, "volume": v}
            for i, (o, h, lo, c, v) in enumerate(D1203)]


def test_real_day_matches_reference_page_within_a_few_points():
    r = pf.session_row(date(2026, 12, 3), _d1203(), None, ES)
    assert r["range"] == pytest.approx(78.25)
    assert r["close_pct"] == 77
    assert abs(r["poc"] - 7408) <= 5
    assert abs(r["val"] - 7386) <= 3 and abs(r["vah"] - 7424) <= 2
    assert not r["poor_high"] and not r["poor_low"]          # reference: clean


def test_value_area_holds_seventy_percent_and_contains_poc():
    p = pf.profile(_d1203(), 1.0)
    va = pf.value_area(p)
    lo_i = int((va["val"] - p["base"]) / p["row"])
    hi_i = int((va["vah"] - p["base"]) / p["row"])
    assert p["vol"][lo_i:hi_i].sum() >= 0.7 * p["vol"].sum() - 1e-6
    assert va["val"] <= va["poc"] <= va["vah"]


def test_flat_top_is_a_poor_high():
    t0 = datetime(2026, 12, 3, 9, 30)
    b = [{"ts": t0 + timedelta(minutes=15 * i), "open": 100, "high": 110, "low": 100 - 10 * i, "close": 101, "volume": 10}
         for i in range(4)]
    ex = pf.extremes(pf.profile(b, 1.0), ES)
    assert ex["poor_high"] and not ex["poor_low"]


def test_sessions_overnight_and_rows():
    b = bars(date(2026, 11, 22), 14)
    s = pf.split_sessions(b)
    d = date(2026, 11, 24)
    assert all(9 * 60 + 30 <= x["ts"].hour * 60 + x["ts"].minute < 16 * 60 for x in s[d]["rth"])
    assert all(x["ts"] < datetime(2026, 11, 24, 9, 30) for x in s[d]["on"])
    assert min(x["ts"] for x in s[d]["on"]) == datetime(2026, 11, 23, 16, 0)   # 16:00 bar = overnight
    rows = pf.daily_rows(b, ES)
    assert [r["day"] for r in rows][:2] == ["2026-11-23", "2026-11-24"]
    assert rows[1]["open_loc"] in ("gap above range", "gap below range", "above value", "below value", "inside value")
    assert len(rows[1]["closes30"]) == 13


def test_gap_fill_and_otf():
    rows = [{"day": "2026-12-01", "high": 100, "low": 90, "poc": 95}, {"day": "2026-12-02", "high": 120, "low": 105, "poc": 110},
            {"day": "2026-12-03", "high": 125, "low": 108, "poc": 112}]
    later = [{"ts": datetime(2026, 12, 3, 20), "high": 110, "low": 103}]
    g = pf.unfilled_gaps(rows, later)
    assert g == [{"low": 100, "high": 103, "side": "up", "from": "2026-12-01", "to": "2026-12-02"}]
    o = pf.otf(rows)
    assert o["up"] == 2 and o["ended"] is None
    o2 = pf.otf(rows + [{"day": "2026-12-04", "high": 124, "low": 101, "poc": 110}])
    assert o2["ended"] == "up"


def test_unfinished_and_share_above():
    rows = [{"day": "2026-12-01", "high": 100, "low": 90, "poor_high": True, "poor_low": True}]
    later = [{"ts": datetime(2026, 12, 2, 10), "high": 99, "low": 85}]
    u = pf.unfinished(rows, later)
    assert u == [{"price": 100, "side": "high", "day": "2026-12-01"}]
    c = pf.composite(_d1203(), ES)
    assert 0 <= pf.share_above(c, 7400) <= 100
    assert pf.share_above(c, 7000) == 100
