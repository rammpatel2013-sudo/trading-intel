"""jobs/index_close (2026-12-22): today's index closes minutes after the bell; the official bar always wins."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.memory.models_equity import EquityBar
from trading_intel.scheduler.jobs import index_close as IC

D = date(2026, 12, 22)
ET = ZoneInfo("America/New_York")


def ms(h: int, m: int, day: date = D) -> float:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=ET).timestamp() * 1000


def q(last: float, t: float, close: float = 7349.16) -> dict:
    return {"last": last, "open": 7313.2, "high": 7322.46, "low": 7277.4, "close": close, "vol": 1.0, "t": t}


@pytest.fixture
def s() -> Session:
    e = create_engine("sqlite://")
    EquityBar.__table__.create(e)
    with Session(e) as x:
        x.add(EquityBar(symbol="SPX", date=date(2026, 12, 21), close=7349.16))
        x.commit()
        yield x


def row(s: Session, sym: str) -> tuple:
    return s.execute(select(EquityBar.close, EquityBar.close_src).where(EquityBar.symbol == sym, EquityBar.date == D)).one()


class Fmp:
    def today_bar(self, sym: str, day: date) -> dict | None:
        return {"open": 1.0, "high": 3.0, "low": 1.0, "close": 2.0, "date": str(day)} if sym == "NYA" else None


def test_nothing_before_the_bell_vix_waits_for_its_own_close_half_day_and_weekend():
    assert IC.due(D, datetime(2026, 12, 22, 16, 4)) == []
    assert IC.due(D, datetime(2026, 12, 22, 16, 5)) == ["SPX", "NDX", "IXIC", "NYA"]
    assert "VIX" in IC.due(D, datetime(2026, 12, 22, 16, 20))
    assert "SPX" in IC.due(date(2026, 12, 24), datetime(2026, 12, 24, 13, 5))      # closes 13:00
    assert IC.due(date(2026, 12, 26), datetime(2026, 12, 26, 17, 0)) == []


def test_schwab_first_then_fmp_then_named_as_missing(s):
    quotes = {"$SPX": q(7318.07, ms(16, 1)), "$NDX": q(27521.0, ms(15, 40), 27900.0)}      # NDX print is from before the bell
    out = IC.run(s, now=datetime(2026, 12, 22, 16, 6), market=lambda k: quotes, prices=Fmp())
    assert row(s, "SPX") == (7318.07, "schwab") and row(s, "NYA") == (2.0, "fmp_quote")
    assert out["missing"] == ["NDX", "IXIC"]


def test_yesterdays_print_or_a_wild_print_is_never_todays_close():
    assert IC.bar_from_quote("SPX", q(7349.16, ms(16, 0, date(2026, 12, 21))), D) is None
    assert IC.bar_from_quote("SPX", q(731.8, ms(16, 1)), D) is None
    assert IC.bar_from_quote("VIX", q(35.0, ms(16, 15), 20.0), D)["close"] == 35.0


def test_vendor_down_does_not_raise(s):
    def boom(keys):
        raise RuntimeError("login expired")

    out = IC.run(s, now=datetime(2026, 12, 22, 16, 6), market=boom, prices=None)
    assert out["saved"] == {} and "SPX" in out["missing"]


def test_official_row_is_not_touched_and_official_replaces_provisional(s):
    s.add(EquityBar(symbol="NDX", date=D, close=27520.0))
    s.commit()
    IC.save(s, [{"symbol": "NDX", "date": D, "open": 1, "high": 1, "low": 1, "close": 1.0, "volume": None, "close_src": "schwab"},
                {"symbol": "SPX", "date": D, "open": 1, "high": 1, "low": 1, "close": 7317.0, "volume": None, "close_src": "schwab"}])
    assert row(s, "NDX") == (27520.0, None) and row(s, "SPX") == (7317.0, "schwab")
    from trading_intel.desk.store import save_bars

    save_bars(s, [{"symbol": "SPX", "date": D, "open": 7313.2, "high": 7322.5, "low": 7277.4, "close": 7318.07, "volume": 5}])
    s.expire_all()
    assert row(s, "SPX") == (7318.07, None)


def test_gaps_name_the_missing_and_the_provisional_days(s):
    s.add(EquityBar(symbol="SPX", date=D, close=7318.0, close_src="schwab"))
    s.commit()
    assert IC.gaps(s, 2, date(2026, 12, 23)) == {"SPX": [D]}
