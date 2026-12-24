"""The sector report reads skew and walls from compass_daily, the strike grid from sector_snapshots (2026-12-23)."""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.api import sector as A
from trading_intel.memory.models import SectorSnapshot
from trading_intel.memory.models_compass import CompassDaily


def test_sector_reads_the_owner():
    eng = create_engine("sqlite://")
    for m in (SectorSnapshot, CompassDaily):
        m.__table__.create(eng)
    with Session(eng) as s:
        s.add(CompassDaily(symbol="XLK", date=date(2026, 12, 21), skew25=0.05, call_wall=170.0, put_wall=160.0))
        s.add(CompassDaily(symbol="XLK", date=date(2026, 12, 22), skew25=0.04, call_wall=165.0, put_wall=160.0))
        s.add(SectorSnapshot(id=1, symbol="XLK", as_of=date(2026, 12, 22), rr25=0.9, call_wall=1.0, strike_iv={"160": 0.2}))
        s.commit()
        r = A._skew_and_walls(s, "XLK")
        assert (r["rr25"], r["call_wall"], r["put_wall"], r["rr25_dte"]) == (0.04, 165.0, 160.0, 30)
        assert r["rr25_shift"] == pytest.approx(-0.01) and r["rr25_trend"] == [0.05, 0.04]
        assert A._footprint(s, "XLK")["footprint"]["pending"] is True
        s.add(CompassDaily(symbol="XLK", date=date(2026, 12, 23)))          # a day without a trusted skew
        s.commit()
        assert A._skew_and_walls(s, "XLK")["rr25"] is None and A._skew_and_walls(s, "XLK")["rr25_shift"] is None
        assert A._skew_and_walls(s, "XLC")["rr25_trend"] == [] and A._footprint(s, "XLC")["footprint"]["pending"] is True


def test_the_strike_grid_comes_from_the_stored_closing_chain():
    from datetime import datetime

    from trading_intel.memory.models import GreeksChain, GreeksSnapshot
    from trading_intel.scheduler.jobs import sector_greeks as J

    eng, day, ts = create_engine("sqlite://"), date(2026, 12, 22), datetime(2026, 12, 22, 16, 5)
    for m in (SectorSnapshot, GreeksChain, GreeksSnapshot):
        m.__table__.create(eng)
    with Session(eng) as s:
        assert J.run(s, day, symbols=["XLK"]) == 0 and s.query(SectorSnapshot).count() == 0       # no closing pull yet
        s.add(GreeksSnapshot(symbol="XLK", ts=ts, spot=160.0, source="cvforge_bank"))
        for exp, k, cp, iv in ((date(2027, 1, 22), 160, "C", .20), (date(2027, 1, 22), 160, "P", .22), (date(2027, 1, 22), 165, "C", .19),
                               (date(2027, 1, 22), 170, "C", 0.0), (date(2027, 1, 22), 300, "C", .9), (date(2027, 6, 18), 160, "C", .5)):
            s.add(GreeksChain(symbol="XLK", root="XLK", ts=ts, expiry=exp, strike=k, cp=cp, iv=iv, spot=160.0, source="cvforge_bank"))
        s.commit()
        assert J.run(s, day, symbols=["XLK", "XLF"]) == 1 and J.run(s, day, symbols=["XLK"]) == 1  # run twice: still one row
        r = s.query(SectorSnapshot).one()
        assert r.strike_iv == {"160": 0.21, "165": 0.19} and r.spot == 160.0


def test_an_older_part_is_named():
    d = date(2026, 12, 23)
    rows = [{"skew_day": d, "grid_day": d}, {"skew_day": date(2026, 12, 22), "grid_day": d}, {"skew_day": None, "grid_day": None}]
    assert A.late_parts(rows, d) == ["skew and walls of 1 of 3 sectors are from 12/22, the 12/23 numbers are not in yet"]
