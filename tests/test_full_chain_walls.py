"""A stock's walls, open interest and volume from its full closing chain, per DTE window (2026-12-23)."""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.api import wall_conviction as WC
from trading_intel.chain_bank import closing, daily
from trading_intel.mcp.extra_tools import get_walls
from trading_intel.memory.models import EarningsEvent, GreeksChain, GreeksSnapshot, OiChainDaily, OiChainEod, WallLevel
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar
from trading_intel.scheduler.jobs import wall_levels as wl

DAY, PREV = date(2026, 12, 22), date(2026, 12, 21)
T, T0 = datetime(2026, 12, 22, 16, 5), datetime(2026, 12, 21, 16, 5)
WEEK, JAN, FAR = date(2026, 12, 24), date(2027, 1, 15), date(2027, 6, 17)


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    for m in (GreeksChain, GreeksSnapshot, OiChainEod, OiChainDaily, WallLevel, EquityBar, EarningsEvent, CompassDaily):
        m.__table__.create(eng)
    with Session(eng) as s:
        def c(ts, exp, k, cp, oi, g, root="NVDA"):
            s.add(GreeksChain(symbol="NVDA", root=root, ts=ts, expiry=exp, strike=k, cp=cp, oi=oi, volume=10, gxoi=g, dxoi=1.0,
                              vxoi=0.5, gamma=0.02, iv=0.5, spot=134.8, source="cvforge_bank"))
        c(T, WEEK, 136, "C", 9000, 300.0); c(T, WEEK, 133, "P", 9000, 300.0)
        c(T, JAN, 135, "C", 35651, 814.0); c(T, JAN, 140, "C", 170854, 5199.0); c(T, JAN, 130, "P", 114328, 2479.0)
        c(T, FAR, 200, "C", 900000, 9000.0)
        c(T, DAY, 134, "C", 5, 99999.0)                                     # expired at that close
        c(T, JAN, 150, "C", 5, 99999.0, root="NVDA1")                       # another deliverable
        c(T0, JAN, 140, "C", 170000, 5000.0); c(T0, JAN, 130, "P", 114000, 2400.0); c(T0, DAY, 134, "C", 777, 1.0)
        for ts in (T, T0):
            s.add(GreeksSnapshot(symbol="NVDA", ts=ts, spot=134.8, gex_total=1.0, call_volume=1000.0, put_volume=500.0,
                                 call_oi=1_115_505, put_oi=123_328, source="cvforge_bank"))
        # the evening pull: near strikes only, and one broken IV that made 135 the wall
        s.add(OiChainEod(symbol="NVDA", ts=datetime(2026, 12, 22), expiry=JAN, strike=135, cp="C", dte=24, oi=35651, gxoi=9999.0,
                         source="convex_eod"))
        s.add(CompassDaily(symbol="NVDA", date=DAY, call_wall=135.0, put_wall=130.0))
        s.add(EquityBar(symbol="NVDA", date=DAY, close=134.93))
        s.add(OiChainDaily(symbol="NVDA", ts=DAY, source="convex_eod", spot=134.93, call_oi=1_344_934, put_oi=900_000,
                           call_wall=135.0, call_oi_change=139060, atm_iv_30d=0.49))
        s.commit()
        yield s


def test_the_window_you_pick_decides_the_wall(db):
    got = {w: get_walls(db, "NVDA", dte_max=w, spot_override=134.8) for w in (7, 60, 365)}
    assert (got[7]["call_wall"], got[7]["put_wall"]) == (136, 133)
    assert (got[60]["call_wall"], got[60]["put_wall"]) == (140, 130)        # not the broken 135
    assert got[365]["call_wall"] == 200 and got[60]["as_of"].startswith("2026-12-22")


def test_the_evening_pull_is_used_only_when_the_full_chain_missed_the_day(db):
    db.add(OiChainEod(symbol="NVDA", ts=datetime(2026, 12, 23), expiry=JAN, strike=137, cp="C", dte=23, oi=9, gxoi=5.0,
                      source="convex_eod"))
    db.commit()
    assert get_walls(db, "NVDA", spot_override=134.8)["call_wall"] == 137
    assert closing.full_stamps(db, "SPX") == [] and closing.full_stamps(db, "NVDA", 5) == [T, T0]


def test_the_job_writes_the_owner_and_the_days_row(db):
    assert wl.run(db) == 3                                                  # 7, 30, 60; nothing expires inside 0 days
    by = {r.dte_max: r for r in db.query(WallLevel)}
    assert set(by) == {7, 30, 60} and by[60].call_wall == 140 and by[7].call_wall == 136
    assert by[60].source == "cvforge_bank" and by[60].spot == 134.93
    assert db.query(CompassDaily).one().call_wall == 140
    r = db.query(OiChainDaily).one()
    assert (r.source, r.call_wall, r.put_wall, r.atm_iv_30d) == ("cvforge_bank", 140, 130, 0.49)
    assert r.call_oi == 9000 + 35651 + 170854 + 900000 and (r.call_volume, r.put_volume) == (1000, 500)
    assert r.call_oi_change == r.call_oi - 170000 and r.put_oi_change == 9000 + 328     # the 777 that expired is no closing
    assert r.net_gxoi == pytest.approx(300 + 814 + 5199 + 9000 - 300 - 2479)
    assert wl.run(db) == 3 and db.query(WallLevel).count() == 3


def test_no_session_before_keeps_the_evening_pulls_change(db):
    db.query(GreeksSnapshot).filter_by(ts=T0).delete()
    db.commit()
    wl.run(db)
    assert db.query(OiChainDaily).one().call_oi_change == 139060


def test_wall_conviction_reads_the_same_chain(db):
    d = WC.build_wall_conviction(db, "NVDA", today=DAY)
    assert d["walls"]["call"]["strike"] == 140 and d["walls"]["call"]["wall_oi"] == 170854


def test_wall_conviction_shows_the_owners_wall(db):
    db.add(WallLevel(symbol="NVDA", ts=DAY, book="eod", dte_max=60, call_wall=145.0, put_wall=125.0))
    db.commit()
    d = WC.build_wall_conviction(db, "NVDA", today=DAY)
    assert (d["walls"]["call"]["strike"], d["walls"]["put"]["strike"]) == (145.0, 125.0)
    assert d["walls"]["call"]["history"] == [None, 145.0]                   # 12/21: no owner row and no close = blank


def test_the_compass_build_shows_the_owners_wall(db):
    from trading_intel.scheduler.jobs import compass

    db.add(WallLevel(symbol="NVDA", ts=DAY, book="eod", dte_max=60, call_wall=145.0, put_wall=125.0))
    db.commit()
    assert compass._owner_walls(db, DAY)["NVDA"] == {"call_wall": 145.0, "put_wall": 125.0}
    assert compass._owner_walls(db, DAY, ["AAPL"]) == {} and compass._owner_walls(db, PREV) == {}


def test_the_stock_tabs_wall_per_expiry_is_the_one_definition():
    """scripts/stock_feed.py picks the wall of each expiry in SQL; same answer as greeks/wall_def.py on random chains, ties too."""
    import importlib.util
    import random
    import sqlite3
    from pathlib import Path

    from trading_intel.greeks import wall_def

    spec = importlib.util.spec_from_file_location("stock_feed", Path(__file__).parents[1] / "scripts" / "stock_feed.py")
    sf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sf)
    rnd, con = random.Random(5), sqlite3.connect(":memory:")
    con.execute("create table ch (symbol, expiry, cp, strike, gxoi, oi, dte)")
    con.execute("create table compass_daily (symbol, date, close)")
    want = {}
    for i in range(60):
        px = 100 + rnd.random() * 4 if i % 3 else 102.0                     # every third one sits exactly on a strike
        con.execute("insert into compass_daily values (?, 'd', ?)", (f"S{i}", px))
        for exp, dte in (("e1", 5), ("e2", 60), ("far", 200)):
            raw = [wall_def.Raw(exp, float(k), cp, float(rnd.randint(1, 6)), 10) for k in range(90, 115) for cp in "CP"]
            con.executemany("insert into ch values (?, ?, ?, ?, ?, 10, ?)", [(f"S{i}", exp, r.cp, r.strike, r.gxoi, dte) for r in raw])
            if dte <= 120:
                w = wall_def.walls_from_rows(raw, spot=px)
                want[(f"S{i}", exp, "C")], want[(f"S{i}", exp, "P")] = w["call_wall"], w["put_wall"]
    got = con.execute(sf._FW.format(src="ch c WHERE c.oi > 0", dte="c.dte"), {"day": "d"}).fetchall()
    assert {(s, e, cp): k for s, e, cp, k in sf.one_wall_each(got)} == want
    assert all(want[(s, e, "P")] < want[(s, e, "C")] for s, e, _ in want)


def test_totals_without_a_day_before():
    c = daily.C(JAN, 140.0, "C", 10.0, 1.0, 2.0, 3.0, 0.5, 0.02)
    r = daily.totals([c], None)
    assert r["call_oi"] == 10 and r["call_oi_change"] is None and r["net_vxoi"] == 50.0
