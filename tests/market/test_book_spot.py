"""book_spot (2026-11-14): the spot that belongs to a 00:00-stamped options book."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.market.book_spot import book_kind, book_spot, latest_price
from trading_intel.memory.models import GreeksSnapshot, OiChainEod, QuoteDaily, SdLevel

DAY = datetime(2026, 11, 13)


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite://")
    for tbl in (GreeksSnapshot, OiChainEod, QuoteDaily, SdLevel):
        tbl.__table__.create(engine)
    with Session(engine) as s:
        yield s


def _row(s: Session, source: str) -> None:
    s.add(OiChainEod(symbol="SPX", ts=DAY, expiry=date(2026, 11, 16), strike=7550.0, cp="C", dte=3, oi=1,
                     iv=0.15, source=source))


def _snap(s: Session, when: datetime, spot: float) -> None:
    s.add(GreeksSnapshot(symbol="SPX", ts=when, spot=spot, gex_total=0.0, source="convex"))


def test_eod_book_takes_its_own_days_last_spot(session: Session):
    _row(session, "convex_eod")
    _snap(session, datetime(2026, 11, 12, 15, 59), 7592.06)
    _snap(session, datetime(2026, 11, 13, 15, 59), 7560.97)
    session.commit()
    b = book_spot(session, "SPX", DAY)
    assert b["kind"] == "eod" and b["spot"] == 7560.97 and b["matches_book"]


def test_am_book_takes_the_prior_close_not_a_later_intraday_spot(session: Session):
    _row(session, "convex_am")
    _snap(session, datetime(2026, 11, 12, 15, 59), 7592.06)
    _snap(session, datetime(2026, 11, 13, 10, 5), 7575.0)
    session.commit()
    b = book_spot(session, "SPX", DAY)
    assert b["kind"] == "am" and b["spot"] == 7592.06 and b["matches_book"]


def test_eod_wins_when_both_books_share_the_stamp(session: Session):
    _row(session, "convex_am")
    _row(session, "convex_eod_set")
    session.commit()
    assert book_kind(session, "SPX", DAY) == "eod"


def test_missing_day_spot_is_flagged_not_hidden(session: Session):
    _row(session, "convex_eod")
    _snap(session, datetime(2026, 11, 12, 15, 59), 7592.06)        # collector gap on 11/13
    session.commit()
    b = book_spot(session, "SPX", DAY)
    assert b["spot"] == 7592.06 and not b["matches_book"] and "NO spot" in b["rule"]


# ------------------------------------------------------------ 2026-12-21 audit: one price rule for stored options
def _at(sym: str, s: Session, when: datetime, spot: float) -> None:
    s.add(GreeksSnapshot(symbol=sym, ts=when, spot=spot, gex_total=0.0, source="convex"))


def _close(sym: str, s: Session, d: date, px: float) -> None:
    s.add(QuoteDaily(symbol=sym, date=d, open=px, high=px, low=px, close=px, volume=1))


def test_stock_before_its_evening_snapshot_uses_todays_close_not_yesterdays_price(session: Session):
    _at("AAPL", session, datetime(2026, 12, 18, 19, 5), 337.82)
    _close("AAPL", session, date(2026, 12, 18), 337.76)
    _close("AAPL", session, date(2026, 12, 21), 342.01)
    session.commit()
    assert latest_price(session, "AAPL") == (342.01, datetime(2026, 12, 21, 16))


def test_after_hours_print_never_replaces_the_close(session: Session):
    _at("QQQ", session, datetime(2026, 12, 17, 9, 45), 654.63)
    _at("QQQ", session, datetime(2026, 12, 17, 19, 5), 661.06)
    _close("QQQ", session, date(2026, 12, 17), 667.39)
    session.commit()
    assert latest_price(session, "QQQ")[0] == 667.39
    assert latest_price(session, "QQQ", before=datetime(2026, 12, 18, 9, 30))[0] == 667.39
    session.add(SdLevel(ts=datetime(2026, 12, 17, 16, 14), symbol="QQQ", book="all", spot=664.46))   # with the quotes
    session.commit()
    assert latest_price(session, "QQQ")[0] == 664.46


def test_inside_a_session_the_newest_minute_wins(session: Session):
    _at("SPX", session, datetime(2026, 12, 21, 9, 45), 7337.85)
    _close("SPX", session, date(2026, 12, 18), 7301.33)
    session.add(SdLevel(ts=datetime(2026, 12, 21, 12, 30), symbol="SPX", book="all", spot=7320.0))
    session.commit()
    assert latest_price(session, "SPX") == (7320.0, datetime(2026, 12, 21, 12, 30))
    assert latest_price(session, "SPX", date(2026, 12, 18))[0] == 7301.33


def test_a_morning_pull_is_not_called_that_days_close(session: Session):
    _row(session, "convex_eod")
    _snap(session, datetime(2026, 11, 13, 9, 45), 7575.0)
    session.commit()
    assert book_spot(session, "SPX", DAY)["matches_book"] is False


def test_a_pre_market_minute_is_not_the_prior_close(session: Session):
    _at("SPY", session, datetime(2026, 12, 18, 19, 5), 727.33)
    _close("SPY", session, date(2026, 12, 18), 727.39)
    session.add(SdLevel(ts=datetime(2026, 12, 21, 9, 29), symbol="SPY", book="all", spot=731.27))
    session.commit()
    assert latest_price(session, "SPY", before=datetime(2026, 12, 21, 9, 30))[0] == 727.39
    assert latest_price(session, "SPY")[0] == 727.39


def test_a_missing_snapshot_does_not_skip_back_to_an_older_day(session: Session):
    _at("TSLA", session, datetime(2026, 10, 27, 19, 5), 407.0)
    for d, px in ((27, 407.46), (28, 404.22), (29, 403.30)):
        _close("TSLA", session, date(2026, 10, d), px)
    session.commit()
    assert latest_price(session, "TSLA", date(2026, 10, 28))[0] == 404.22
    assert latest_price(session, "TSLA", before=datetime(2026, 10, 29, 9, 30))[0] == 404.22
