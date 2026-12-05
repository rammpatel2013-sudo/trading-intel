"""2026-12-05: books stamped at/after 16:00 never price the settled same-day expiry."""

from __future__ import annotations

from datetime import date, datetime

from trading_intel.market.expiry_floor import first_live_expiry


def test_morning_book_keeps_today():
    assert first_live_expiry(datetime(2026, 12, 4, 0, 0)) == date(2026, 12, 4)
    assert first_live_expiry(datetime(2026, 12, 4, 15, 59)) == date(2026, 12, 4)


def test_closing_book_starts_tomorrow():
    assert first_live_expiry(datetime(2026, 12, 4, 16, 0)) == date(2026, 12, 5)


def test_plain_date_passes_through():
    assert first_live_expiry(date(2026, 12, 4)) == date(2026, 12, 4)


def test_tenor_load_book_drops_settled_rows():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.market.tenor_data import load_book
    from trading_intel.memory.models import OiChainEod

    eng = create_engine("sqlite://")
    OiChainEod.__table__.create(eng)
    ts = datetime(2026, 12, 4, 16, 0)
    with Session(eng) as s:
        for exp, iv in ((date(2026, 12, 4), 19.07), (date(2026, 12, 7), 0.18)):
            s.add(OiChainEod(symbol="SPX", ts=ts, source="convex_eod", expiry=exp, strike=7300.0, cp="P",
                             iv=iv, oi=100))
        s.commit()
        df = load_book(s, "SPX", ts)
    assert list(df["iv"]) == [0.18]
