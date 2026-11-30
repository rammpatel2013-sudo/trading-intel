"""McElligott round 2, Q3 (2026-11-30): sector implied correlation."""
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.etf_board import under
from trading_intel.etf_board.impl_corr import implied_corr
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_etf import EtfHolding


def test_formula_limits():
    h = {f"S{i}": 10.0 for i in range(10)}
    iv = {s: 0.30 for s in h}
    assert implied_corr(0.30, h, iv)["rho"] == pytest.approx(1.0)                 # ETF vol = stock vol -> move as one
    assert implied_corr(0.30 / 10 ** 0.5, h, iv)["rho"] == pytest.approx(0.0, abs=1e-9)   # fully diversified
    mid = implied_corr(0.20, h, iv)
    assert 0 < mid["rho"] < 1 and mid["cover"] == 1.0 and mid["n"] == 10
    assert implied_corr(0.20, h, {s: 0.3 for s in list(h)[:4]}) is None           # too few names / cover
    assert implied_corr(None, h, iv) is None


def test_rows_get_the_number_from_owner_tables():
    eng = create_engine("sqlite://")
    CompassDaily.__table__.create(eng)
    EtfHolding.__table__.create(eng)
    day = date(2026, 11, 27)
    with Session(eng) as s:
        s.add(CompassDaily(symbol="XLK", date=day, iv30=0.22))
        for i in range(8):
            s.add(EtfHolding(etf="XLK", symbol=f"T{i}", as_of=day - timedelta(days=3), weight=10.0))
            s.add(CompassDaily(symbol=f"T{i}", date=day - timedelta(days=i % 3), iv30=0.35))
        s.add(EtfHolding(etf="XLK", symbol="NOIV", as_of=day - timedelta(days=3), weight=20.0))
        s.commit()
        rows = [{"symbol": "XLK"}, {"symbol": "GLD"}]
        under.add_impl_corr(rows, s, day)
    assert 0 < rows[0]["impl_corr_30d"] < 1 and rows[0]["impl_corr_cover"] == 0.8 and rows[0]["impl_corr_n"] == 8
    assert "impl_corr_30d" not in rows[1]
