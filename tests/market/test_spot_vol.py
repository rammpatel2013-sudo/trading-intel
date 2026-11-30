"""monday1 #23 (2026-11-25): spot-vol regime label (McElligott gap G5)."""
from __future__ import annotations

from datetime import date, timedelta

from trading_intel.market import spot_vol as sv


def test_quadrant_names() -> None:
    assert sv.label(0.01, -1.0, None)["name"] == "carry rally"
    assert sv.label(0.01, 1.0, 0.01)["name"] == "upside chase"
    assert sv.label(-0.01, 2.0, 0.02)["name"] == "hedged sell-off"
    assert sv.label(-0.01, 2.0, -0.02)["name"] == "de-grossing"
    assert sv.label(-0.01, -0.5, -0.02)["name"] == "controlled demolition"
    assert sv.label(-0.01, -0.5, 0.02)["name"] == "orderly dip"
    assert sv.label(0.0001, 1.0, None)["name"] == "mixed"


def test_streak_and_reader_on_sqlite() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from trading_intel.memory.models import Base, IndexSkewDaily, QuoteDaily, VixData

    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables[t] for t in ("quotes_daily", "vix_data",
                                                                           "index_skew_daily")])
    s = sessionmaker(bind=eng)()
    d0 = date(2026, 11, 16)
    px, vx, sk = 7000.0, 20.0, 1.30
    for i in range(6):
        d = d0 + timedelta(days=i)
        s.add(QuoteDaily(symbol="SPX", date=d, open=px, high=px, low=px, close=px, volume=0))
        s.add(VixData(date=d, vix=vx))
        s.add(IndexSkewDaily(date=d, spx_skew_ratio_30d=sk))
        px *= 0.99
        vx += 1.5
        sk += 0.02
    s.commit()
    out = sv.read_regime(s)
    assert out["found"] and out["today"]["name"] == "hedged sell-off" and out["streak"] == 5
    assert out["three_day"]["name"] == "hedged sell-off"
