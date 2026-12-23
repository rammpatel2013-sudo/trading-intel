"""desk_gamma_daily = the closing chain, same numbers as greeks_snapshots (2026-12-21)."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.desk import gamma
from trading_intel.memory.models import GreeksChain, GreeksSnapshot
from trading_intel.memory.models_desk import DeskGammaDaily
from trading_intel.scheduler.jobs import desk_brief

DAY = date(2026, 12, 18)


@pytest.fixture()
def s():
    eng = create_engine("sqlite://")
    for t in (GreeksSnapshot, GreeksChain, DeskGammaDaily):
        t.__table__.create(eng)
    with Session(eng) as x:
        yield x


def _pull(s, ts, rows, sym="SPY", spot=700.0, total=None):
    n = len(s.execute(select(GreeksChain.id)).all())
    for i, (exp, cp, gx, iv, root) in enumerate(rows):
        s.add(GreeksChain(id=n + i + 1, symbol=sym, ts=ts, expiry=exp, strike=100.0 + i, cp=cp, gxoi=gx, iv=iv,
                          source="cvforge_bank", root=root))
    s.add(GreeksSnapshot(symbol=sym, ts=ts, spot=spot, source="cvforge_bank", gex_total=total))
    s.commit()


def test_closing_pull_same_total_and_short_window(s):
    _pull(s, datetime(2026, 12, 18, 11, 5), [(DAY, "C", 999.0, 0.2, "SPY")], total=999.0)  # midday pull ignored
    _pull(s, datetime(2026, 12, 18, 16, 5), [
        (DAY, "C", 10.0, 0.2, "SPY"),              # expired at this close: out since 2026-12-23
        (date(2027, 1, 1), "P", 4.0, 0.2, "SPY"),  # day 14: still short-dated
        (date(2027, 1, 2), "P", 3.0, 0.2, "SPY"),  # day 15: total only
        (DAY, "C", 50.0, 0.0, "SPY"),              # no live IV
        (DAY, "C", 70.0, 0.2, "SPY1"),             # adjusted root
    ], total=3.0)
    (r,) = gamma.closing_rows(s, DAY, 14)
    assert r["spot"] == 700.0
    assert r["total_gex"] == pytest.approx(3.0 * 700**2)
    assert r["st_gex"] == pytest.approx(-4.0 * 700**2)


def test_no_closing_pull_keeps_old_rows(s):
    s.add(DeskGammaDaily(date=DAY, symbol="SPY", spot=1.0, st_gex=2.0, total_gex=3.0, st_days=14))
    _pull(s, datetime(2026, 12, 18, 13, 5), [(DAY, "C", 1.0, 0.2, "SPY")], total=1.0)
    assert gamma.closing_rows(s, DAY, 14) == [] and desk_brief.refresh_gamma(s, DAY) == 0
    assert s.execute(select(DeskGammaDaily)).scalar_one().total_gex == 3.0


def test_half_day_and_rebuild(s):
    half = date(2026, 11, 27)
    _pull(s, datetime(2026, 11, 27, 13, 5), [(half, "C", 2.0, 0.2, "SPY")], total=2.0)
    s.add(DeskGammaDaily(date=half, symbol="SPY", spot=1.0, st_gex=-9.0, total_gex=-9.0, st_days=14))
    s.commit()
    out = desk_brief.rebuild_gamma(s, date(2026, 11, 26), date(2026, 11, 29))  # holiday + weekend skipped
    assert out == {"2026-11-27": 1}
    s.expire_all()
    assert s.execute(select(DeskGammaDaily)).scalar_one().total_gex == pytest.approx(2.0 * 700**2)
