"""Weekly RSI + MACD divergence scan (2026-12-03)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from trading_intel.equity import divergence as dv


def _bull_weeks() -> np.ndarray:
    """Slow rise, fast crash to 60 (week 55), rebound, slow grind to a LOWER low 58 (week 77), two up weeks."""
    up = np.linspace(90, 100, 40)
    crash = np.linspace(100, 60, 16)  # weeks 40-55
    bounce = np.linspace(62, 75, 10)  # 56-65
    grind = np.linspace(74, 58, 12)  # 66-77
    tail = np.array([62.0, 63.0])  # 78-79
    return np.concatenate([up, crash, bounce, grind, tail])


def test_rsi_bounds_and_direction() -> None:
    r = dv.rsi(np.linspace(10, 20, 40))
    assert np.isnan(r[0]) and r[-1] == 100.0
    r = dv.rsi(np.concatenate([np.linspace(20, 10, 20), np.linspace(10, 11, 20)]))
    assert 0 <= np.nanmin(r) <= np.nanmax(r) <= 100


def test_weekly_groups_mon_fri() -> None:
    start = date(2026, 11, 2)  # Monday
    days = [start + timedelta(days=i) for i in range(12) if (start + timedelta(days=i)).weekday() < 5]
    c = np.arange(1.0, len(days) + 1)
    wk, wh, wl, wc = dv.weekly(days, c + 1, c - 1, c)
    assert wk == [date(2026, 11, 6), date(2026, 11, 13)]
    assert list(wc) == [5.0, 10.0] and list(wh) == [6.0, 11.0] and list(wl) == [0.0, 5.0]


def test_finds_bullish_divergence() -> None:
    wc = _bull_weeks()
    hits = dv.find(wc + 0.5, wc - 0.5, wc)
    bull = [h for h in hits if h["side"] == "bull"]
    assert len(bull) == 1
    h = bull[0]
    assert h["i2"] == 77 and h["i1"] == 55
    assert h["px2"] < h["px1"] and h["rsi2"] > h["rsi1"]
    assert h["grade"] in ("A", "B") and h["status"] == "confirmed"  # 63 closes above the week-77 high (58.5)
    assert abs(h["trigger"] - 58.5) < 1e-9


def test_mirror_is_bearish() -> None:
    wc = 200 - _bull_weeks()
    hits = dv.find(wc + 0.5, wc - 0.5, wc)
    bear = [h for h in hits if h["side"] == "bear"]
    assert len(bear) == 1 and bear[0]["px2"] > bear[0]["px1"] and bear[0]["rsi2"] < bear[0]["rsi1"]


def test_no_hit_when_momentum_confirms() -> None:
    wc = np.concatenate([np.linspace(100, 80, 60), np.linspace(81, 85, 5), np.linspace(84, 50, 12),
                         np.array([52.0, 53.0])])  # the second low comes on a harder drop
    assert not [h for h in dv.find(wc + 0.5, wc - 0.5, wc) if h["side"] == "bull"]


def test_too_short_and_flat() -> None:
    wc = _bull_weeks()[:50]
    assert dv.find(wc + 0.5, wc - 0.5, wc) == []
    assert dv.flat(np.full(30, 13.9) + np.linspace(0, 0.3, 30))
    assert not dv.flat(_bull_weeks())


def _daily_from_weeks(wc: np.ndarray, end: date) -> tuple[list[date], np.ndarray, np.ndarray, np.ndarray]:
    fri = dv.week_end(end)
    days, c = [], []
    for k, v in enumerate(wc):
        f = fri - timedelta(weeks=len(wc) - 1 - k)
        for back in range(4, -1, -1):
            days.append(f - timedelta(days=back))
            c.append(v)
    c = np.array(c)
    return days, c + 0.5, c - 0.5, c


def test_scan_rows_filters_and_chart() -> None:
    asof = date(2026, 12, 4)
    wc = _bull_weeks()
    uni = [{"sym": "AAA", "name": "A", "sector": "Tech", "industry": "x", "last": 63, "avgvol": 2e6, "dvol": 9e7},
           {"sym": "ETN1", "name": "fund", "sector": None, "industry": None, "last": 20, "avgvol": 2e6, "dvol": 9e7},
           {"sym": "PIN", "name": "deal", "sector": "Health", "industry": "y", "last": 14, "avgvol": 2e6, "dvol": 9e7}]
    bars = {"AAA": _daily_from_weeks(wc, asof), "ETN1": _daily_from_weeks(wc, asof),
            "PIN": _daily_from_weeks(np.full(80, 14.0) + np.linspace(0, 0.2, 80), asof)}
    o = dv.scan(uni, bars, asof)
    assert o["hits"] == 1 and o["skipped"]["no_sector"] == 1 and o["skipped"]["flat"] == 1
    row = o["rows"][0]
    assert row["sym"] == "AAA" and row["side"] == "bull" and row["status"] == "confirmed"
    ch = row["chart"]
    assert len(ch["c"]) == dv.CHART_WEEKS == len(ch["rsi"]) == len(ch["hist"])
    assert ch["c"][row["c2"]] == 58.0 and ch["c"][row["c1"]] == 60.0
    assert o["count"]["bull_confirmed"] == 1 and o["week_partial"] is False


def test_mcp_scan_filters() -> None:
    from trading_intel.mcp import divergence_tools as dt

    o = {"asof": "2026-12-03", "rows": [
        {"sym": "AAA", "side": "bull", "status": "confirmed", "grade": "A", "to_trigger": -3.0, "dvol": 50, "chart": {"c": [1]}},
        {"sym": "BBB", "side": "bull", "status": "waiting", "grade": "B", "to_trigger": 1.0, "dvol": 90, "chart": {}},
        {"sym": "CCC", "side": "bear", "status": "waiting", "grade": "A", "to_trigger": -0.5, "dvol": 10, "chart": {}}]}
    assert [r["sym"] for r in dt.scan(o, side="bull")["rows"]] == ["AAA", "BBB"]
    assert [r["sym"] for r in dt.scan(o, status="waiting", sort="near")["rows"]] == ["CCC", "BBB"]
    assert [r["sym"] for r in dt.scan(o, grade="a", sort="dvol")["rows"]] == ["AAA", "CCC"]
    one = dt.scan(o, name="aaa")
    assert one["rows"][0]["chart"] == {"c": [1]} and "chart" not in dt.scan(o)["rows"][0]
    assert "note" in dt.scan(o, name="zzz")


def test_spike_week_is_not_a_bearish_divergence() -> None:
    """PFE 2026-11-06: the price high came from a one-week spike that closed lower; RSI had peaked the week before
    ABOVE the earlier high's RSI, so there is no divergence (2026-12-04 fix: RSI read within +-1 week)."""
    c = np.array([25.85, 25.19, 25.09, 25.18, 25.48, 25.65, 25.65, 26.44, 27.22, 27.58, 26.65, 27.65, 27.05, 26.58,
                  26.97, 27.04, 28.32, 26.92, 27.56, 27.0, 26.33, 25.68, 25.33, 25.9, 26.18, 26.04, 26.21, 25.21,
                  24.29, 24.32, 24.17, 25.05, 24.54, 25.01, 26.76, 26.79, 28.07, 27.96, 28.45, 27.72, 27.66, 28.67,
                  27.8, 28.28, 29.58, 30.03, 30.52, 29.39, 28.89, 27.4, 28.52, 28.32])
    h = np.array([26.19, 26.65, 25.4, 25.3, 26.01, 25.89, 26.31, 26.83, 27.37, 27.94, 27.87, 27.67, 27.61, 27.41,
                  27.76, 27.81, 28.75, 28.23, 27.67, 27.85, 27.58, 26.75, 26.18, 26.15, 26.54, 26.21, 26.49, 26.42,
                  25.31, 24.57, 24.41, 25.65, 25.19, 25.5, 26.76, 27.2, 28.44, 28.58, 29.21, 28.15, 28.19, 28.85,
                  28.95, 28.29, 29.88, 30.44, 30.67, 31.44, 29.77, 29.28, 28.67, 28.92])
    lead = np.linspace(22.0, 25.8, 30)  # warm-up weeks so MIN_WEEKS is met
    wc, wh = np.concatenate([lead, c]), np.concatenate([lead + 0.3, h])
    assert not [x for x in dv.find(wh, wc - 0.3, wc) if x["side"] == "bear"]
