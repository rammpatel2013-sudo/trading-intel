"""Volume levels + breadth stretch maths (2026-11-22). Stored via compass_daily (Compass build) and stagetab.json."""

from datetime import date, timedelta

import numpy as np
import pytest

from trading_intel.equity import volume_levels as vl


def _days(n, start=date(2024, 1, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_profile_poc_and_value_area():
    n = 63
    hi = np.full(n, 101.0)
    lo = np.full(n, 99.0)
    vol = np.full(n, 1e6)
    hi[:5], lo[:5] = 121.0, 119.0                 # a few days far away, little weight
    p = vl.profile(hi, lo, (hi + lo) / 2, vol)
    assert 99 <= p["poc"] <= 101 and p["val"] <= 100 <= p["vah"]
    assert abs(sum(p["bars"]) - 1) < 1e-3 and p["lo"] == 99.0 and p["hi"] == 121.0
    assert vl.profile(hi[:5], lo[:5], hi[:5], vol[:5]) is None           # too short


def test_dv_rank_and_last_comp():
    d = _days(30)
    c = np.full(30, 10.0)
    v = np.full(30, 1e6)
    v[10] = 5e6
    v[-1] = 4e6
    r = vl.dv_rank(d, c, v)
    assert r["rank"] == 2 and r["last_comp"] == d[10].isoformat() and r["n"] == 30
    v[-1] = 9e6
    assert vl.dv_rank(d, c, v)["last_comp"] is None


def test_levels_for_where():
    d = _days(300)
    c = np.linspace(100, 130, 300)
    lv = vl.levels_for(d, c + 1, c - 1, c, np.full(300, 1e6))
    assert lv["m3"] and lv["y1"] and lv["where"] in ("above value", "in value", "below value") and lv["dv"]["n"] == 300


def test_breadth_washout_and_events():
    d = _days(400)
    rng = np.random.default_rng(1)
    steps = np.where(np.arange(400)[:, None] < 385, 1.0, 0.985) * np.ones((1, 50))
    close = 100 * np.cumprod(steps + rng.normal(0, 0.005, (400, 50)), axis=0)   # flat noise, then 3 weeks down
    member = np.ones_like(close, bool)
    spy = close.mean(axis=1)
    b = vl.breadth_stretch(d, close, member, spy)
    assert b["read"].startswith("washed") and b["events"][-1]["kind"] == "below"
    assert b["today"]["down"] > b["today"]["up"] and len(b["weeks"]["ad"]) == len(b["weeks"]["dates"])
