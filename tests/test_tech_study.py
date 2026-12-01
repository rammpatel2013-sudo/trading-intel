"""batch5 (2026-12-01): all-stock technical study - clouds, slopes, Fib, breakouts, setup label."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.market import tech_study as T


def _bars(closes, vol=1000.0, start=date(2025, 6, 2)):
    d, days = start, []
    while len(days) < len(closes):
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    c = np.asarray(closes, float)
    v = np.full(len(c), vol)
    return pd.DataFrame({"date": days, "high": c * 1.005, "low": c * 0.995, "close": c, "volume": v})


def test_steady_uptrend_reads_trend_up():
    r = T.study(_bars(np.linspace(50, 100, 300)))
    assert r["c512_d"] == 1 and r["c3450_d"] == 1 and r["c3450_w"] == 1 and r["slope50"] > 0
    assert r["above200"] and r["setup"] in ("trend_up", "bo20")
    assert r["swing_up"] and r["fib_pos"] > 0.9


def test_breakout_on_volume():
    c = list(np.full(250, 100.0)) + [104.0]
    b = _bars(c)
    b.loc[b.index[-1], "volume"] = 5000.0
    r = T.study(b)
    assert r["bo20"] and r["relvol"] >= 4.9 and r["setup"] == "bo20"


def test_pullback_to_cloud_in_uptrend():
    up = list(np.linspace(50, 100, 260))
    dip = list(np.linspace(100, 98.0, 6))          # short dip toward the 34/50 cloud
    r = T.study(_bars(up + dip))
    assert r["c3450_d"] == 1 and r["c512_d"] == -1
    assert abs(r["cloud_dist"]) <= 2 and r["setup"] == "pullback_up"


def test_fib_levels_measured_back_from_swing_high():
    up = list(np.linspace(50, 150, 126))
    back = list(np.linspace(150, 112, 20))          # ~0.38 retracement of a 100-pt swing
    r = T.study(_bars(up + back))
    assert r["swing_up"] and r["fib_near"] in (0.382, 0.5)
    assert abs(r["fib_near_px"] - (r["swing_hi"] - r["fib_near"] * (r["swing_hi"] - r["swing_lo"]))) < 1e-6


def test_too_short_returns_none():
    assert T.study(_bars(np.linspace(10, 11, 30))) is None


def test_job_writes_tech_daily():
    from trading_intel.memory.models import Base
    from trading_intel.memory.models_compass import CompassDaily as TechDaily
    from trading_intel.memory.models_equity import EquityBar
    from trading_intel.scheduler.jobs import tech_study as J

    b = _bars(np.linspace(50, 100, 300))
    day = b["date"].iloc[-1]
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[EquityBar.__table__, TechDaily.__table__])
    with Session(eng) as s:
        for sym in ("AAA", "BBB"):
            s.add_all([EquityBar(symbol=sym, date=r.date, high=r.high, low=r.low, close=r.close, volume=int(r.volume))
                       for r in b.itertuples()])
        s.commit()
        res = J.run(s, day=day)
        assert res["written"] == 2
        row = s.execute(select(TechDaily).where(TechDaily.symbol == "AAA")).scalar_one()
        assert row.tc_c3450_d == 1 and row.date == day and row.grp is None and row.tc_setup in ("trend_up", "bo20", None)
