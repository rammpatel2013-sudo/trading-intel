"""wall_levels job + reader: walls stored per DTE window from the one definition (2026-12-11)."""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import GreeksSnapshot, OiChainDaily, OiChainEod, WallLevel
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.scheduler.jobs import wall_levels as wl

TS = datetime(2026, 12, 10, 16, 0)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    for t in (OiChainEod, OiChainDaily, GreeksSnapshot, WallLevel, CompassDaily):
        t.__table__.create(engine)
    with Session(engine) as s:
        yield s


def _add(s, k, cp, oi, g, exp, dte):
    s.add(OiChainEod(symbol="SPX", ts=TS, expiry=exp, strike=k, cp=cp, dte=dte, oi=oi, oi_change=0, gxoi=g,
                     source="convex_eod"))


def test_walls_stored_per_window_and_boxed_strike_ignored(session):
    near, far = date(2026, 12, 18), date(2027, 3, 19)
    _add(session, 7000, "C", 437126, 500.0, near, 8); _add(session, 7000, "P", 471608, 600.0, near, 8)
    _add(session, 7100, "C", 50000, 150.0, near, 8); _add(session, 6900, "P", 40000, 120.0, near, 8)
    _add(session, 7500, "C", 90000, 400.0, far, 99); _add(session, 6500, "P", 80000, 380.0, far, 99)
    session.add(GreeksSnapshot(symbol="SPX", ts=TS, spot=7044.38, gex_total=1.0, source="convex"))
    session.add(OiChainDaily(symbol="SPX", ts=TS.date(), call_oi=600000, put_oi=600000))
    session.commit()

    assert wl.run(session) == 2          # no expiry inside 7 days -> no 0 / 7 rows (never a made-up wall)
    by = {r.dte_max: r for r in session.query(WallLevel).all()}
    assert set(by) == {30, 60}
    # 2026-12-12: official = raw OI: the 7000 put pile is the put wall; the matched view keeps 6900
    assert by[30].call_wall == 7100 and by[30].put_wall == 7000
    assert by[30].call_wall != by[30].put_wall
    assert by[30].matched_call_wall == 7100 and by[30].matched_put_wall == 6900
    assert by[30].matched_oi_removed == 2 * 437126 and by[30].basis == "raw open interest"
    assert all(r.book == "eod" and r.spot == 7044.38 for r in by.values())

    got = wl.load_walls(session, "spx", dte_max=30)
    assert got and got[0]["call_wall"] == 7100
    assert wl.run(session) == 2 and session.query(WallLevel).count() == 2   # upsert, not duplicate
