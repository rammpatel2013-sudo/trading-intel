"""Norseman tab maths (2026-12-03): distribution days, rally count, series."""

from datetime import date, timedelta

from trading_intel.market import norseman_tab as nt


def _rows(closes, vols):
    d0 = date(2026, 11, 2)
    return [(d0 + timedelta(days=i), c, c, c, v) for i, (c, v) in enumerate(zip(closes, vols))]


def test_distribution_day_needs_drop_and_higher_volume(monkeypatch):
    closes = [100.0] * 30 + [99.7, 99.7, 99.0]  # -0.3% higher vol = dist; flat; -0.7% on LOWER vol = not
    vols = [10.0] * 30 + [12.0, 12.0, 9.0]
    monkeypatch.setattr(nt, "_bars", lambda *a, **k: _rows(closes, vols))
    out = nt.nasdaq_tracker(None, date(2026, 12, 5))
    assert out["dist_count"] == 1
    assert [f["dist"] for f in out["dist_days"]][-3:] == [True, False, False]


def test_rally_day_count_and_ftd(monkeypatch):
    closes = [110.0] * 24 + [100.0, 101.0, 102.0, 101.5, 102.0, 104.0]  # low, then day1..: FTD on day 5 (+1.96%)
    vols = [10.0] * 24 + [10.0, 10.0, 10.0, 10.0, 10.0, 14.0]
    monkeypatch.setattr(nt, "_bars", lambda *a, **k: _rows(closes, vols))
    out = nt.nasdaq_tracker(None, date(2026, 12, 5))
    assert out["rally"]["low"] == 100.0
    assert out["rally"]["day"] == 5
    assert out["ftd"]["day"] == 5


def test_series_changes(monkeypatch):
    closes = [100.0 + i for i in range(80)]
    monkeypatch.setattr(nt, "_bars", lambda *a, **k: _rows(closes, [1.0] * 80))
    s = nt.series(None, "X", date(2027, 1, 1))
    assert s["last"] == 179.0 and s["d1"] == round(179 / 178 * 100 - 100, 2)
    assert len(s["pts"]) == 80 and s["pts"][-1]["m5"] == 177.0
