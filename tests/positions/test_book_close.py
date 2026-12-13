"""book_data.close_on (2026-12-11 fix): the book row of session d is priced at d's own close - never an older session's."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from trading_intel.positions import book_data as D

D10, D9 = date(2026, 12, 10), date(2026, 12, 9)


@pytest.fixture
def session():
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE quotes_daily (symbol TEXT, date DATE, close FLOAT)"))
        c.execute(text("CREATE TABLE bars_1m (symbol TEXT, ts TIMESTAMP, open FLOAT, high FLOAT, low FLOAT, close FLOAT, "
                       "volume FLOAT, source TEXT)"))   # 2026-12-13: read through prices.minute_bars
        c.execute(text("CREATE TABLE oi_chain_daily (symbol TEXT, ts TIMESTAMP, spot FLOAT)"))
        c.execute(text("CREATE TABLE equity_bars (symbol TEXT, date DATE, close FLOAT)"))
        c.execute(text("INSERT INTO quotes_daily VALUES ('SPX', '2026-12-09', 7258.07)"))
        c.execute(text("INSERT INTO equity_bars VALUES ('^SPX', '2026-12-09', 7258.07)"))
    with Session(eng) as s:
        yield s


def test_morning_run_before_daily_rows_uses_the_last_minute_bar(session):
    session.execute(text("INSERT INTO bars_1m (symbol, ts, close, source) VALUES ('SPX', '2026-12-10 15:59:00', 7048.43, 'fmp')"))
    session.execute(text("INSERT INTO bars_1m (symbol, ts, close, source) VALUES ('SPX', '2026-12-10 16:10:00', 7050.00, 'fmp')"))   # after-hours print: ignored
    assert D.close_on(session, D10) == pytest.approx(7048.43)


def test_never_an_older_sessions_close(session):
    assert D.close_on(session, D10) is None                    # the 12/10 row once took 12/09's 7,258.07
    assert D.close_on(session, D9) == pytest.approx(7258.07)


def test_official_close_wins(session):
    session.execute(text("INSERT INTO quotes_daily VALUES ('SPX', '2026-12-10', 7046.57)"))
    session.execute(text("INSERT INTO bars_1m (symbol, ts, close, source) VALUES ('SPX', '2026-12-10 15:59:00', 7048.43, 'fmp')"))
    assert D.close_on(session, D10) == pytest.approx(7046.57)
