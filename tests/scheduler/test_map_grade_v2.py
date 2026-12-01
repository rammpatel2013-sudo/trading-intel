"""0u (2026-12-01): card sigma from the AM straddle, fragility recompute, grade v2 on the filtered minute path."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.market import grading_v2 as G
from trading_intel.market.minute_filter import clean_bars, clean_path
from trading_intel.memory.models import MapDaily, QuoteDaily, StraddleSnapshot
from trading_intel.memory.models_flow import Bars1m
from trading_intel.scheduler.jobs import map_grade as job
from trading_intel.synthesis.map_store import recent_rows

D = date(2026, 11, 24)


def _s() -> Session:
    e = create_engine("sqlite://")
    for t in (MapDaily, QuoteDaily, StraddleSnapshot, Bars1m):
        t.__table__.create(e)
    return Session(e)


def test_clean_path_drops_stale_tick_and_prior_close():
    p = [(780, 6800.0), (781, 6801.0), (782, 7237.17), (783, 6802.0), (784, 6900.0), (785, 6901.0)]
    out = clean_path(p)
    assert (782, 7237.17) not in out and (784, 6900.0) in out   # a real move that stays is kept
    p2 = [(780, 6800.0), (781, 6770.0), (782, 6801.0)]
    assert (781, 6770.0) not in clean_path(p2, prior_close=6770.0)


def test_clean_bars_cuts_stale_high():
    b = [(780, 6800, 6801, 6799, 6800), (781, 6800, 7237.17, 6799, 6801), (782, 6801, 6802, 6800, 6801)]
    assert clean_bars(b)[1][2] == 6801


def test_sigma_band_fragility():
    assert G.sigma_from_straddle(79.79) == 100.0
    assert G.band_for(100.0) == 20.0 and G.band_for(20.0) == 8.0
    f = G.fragility(100.0, wall_move=20.0, flip_move=30.0)
    assert f["frag_tol"] == 25.0 and f["walls_firm"] is True and f["flip_firm"] is False and f["levels_firm"] is False


def test_grade_level_held_and_broke():
    up = [(571 + i, 6850.0 - i) for i in range(40)] + [(611 + i, 6811.0 + i) for i in range(40)]
    held = G.grade_level(up, 6815.0, 8.0)
    assert held["touched"] and held["held"] and not held["broke"]
    down = [(571 + i, 6850.0 - 2 * i) for i in range(60)]
    broke = G.grade_level(down, 6800.0, 8.0)
    assert broke["touched"] and broke["broke"] and not broke["held"]
    assert G.grade_level(down, 6000.0, 8.0)["touched"] is False


def test_run_v2_writes_sigma_fragility_grade_and_overlay():
    s = _s()
    s.add(MapDaily(symbol="SPX", date=D, spot=6850.0, floor=6800.0, cap=6900.0, range70_lo=6780.0, range70_hi=6920.0,
                   frag_wall_move=20.0, frag_flip_move=5.0, close=6830.0, bucket="between", floor_touched=False))
    s.add(QuoteDaily(symbol="SPX", date=D - timedelta(days=1), open=6840, high=6860, low=6830, close=6845, volume=0))
    s.add(StraddleSnapshot(symbol="SPX", date=D, straddle=79.79, source="replay"))
    t0 = datetime(2026, 11, 24, 9, 31)
    for i in range(390):
        px = 6850.0 - min(i, 45) + max(0, i - 45) * 0.0
        if i == 200:
            px = 7237.17                          # the 13:03-style stale tick
        s.add(Bars1m(symbol="SPX", ts=t0 + timedelta(minutes=i), source="fmp", open=px, high=px, low=px, close=px))
    s.commit()
    out = job.run_v2(s, since=D, today=D + timedelta(days=1))
    assert out["graded_v2"] == 1
    row = s.query(MapDaily).one()
    assert row.sigma_pts == 100.0 and row.frag_tol == 25.0 and row.walls_firm is True
    g = row.grade_v2
    assert g["band"] == 20.0 and g["levels"]["floor"]["touched"] is True and g["path_src"] == "bars_1m"
    assert "cap" in g["levels"] and g["levels"]["cap"]["touched"] is False   # stale 7237 tick never "touched" 6900
    d = recent_rows(s, "SPX", days=1)[0]
    assert d["floor_touched"] is True                                       # the brief reads the v2 grade


def test_waits_without_a_measured_straddle():
    s = _s()
    s.add(MapDaily(symbol="SPX", date=D, floor=6800.0, cap=6900.0, close=6830.0))
    s.add(StraddleSnapshot(symbol="SPX", date=D, straddle=80.0, source="map_iv"))
    s.commit()
    out = job.run_v2(s, since=D, today=D + timedelta(days=1))
    assert out["graded_v2"] == 0 and out["waiting_on_sigma"] == [D.isoformat()]
