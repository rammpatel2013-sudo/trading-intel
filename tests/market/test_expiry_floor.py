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


# 2026-12-18: AM-settled contracts settling at the open of the session the book serves are dead
def test_am_dead_through_close_book_is_next_session():
    from trading_intel.market.expiry_floor import am_dead_through

    assert am_dead_through(datetime(2026, 12, 17, 16, 0)) == date(2026, 12, 18)  # Thu close -> Fri
    assert am_dead_through(datetime(2026, 12, 18, 16, 0)) == date(2026, 12, 21)  # Fri close -> Mon


def test_am_dead_through_morning_book_is_its_own_day():
    from trading_intel.market.expiry_floor import am_dead_through

    assert am_dead_through(datetime(2026, 12, 18, 0, 0)) == date(2026, 12, 18)


def test_is_dead_am_only_hits_set_rows():
    from trading_intel.market.expiry_floor import is_dead_am

    ts = datetime(2026, 12, 17, 16, 0)
    assert is_dead_am("convex_eod_set", date(2026, 12, 18), ts)
    assert not is_dead_am("convex_eod", date(2026, 12, 18), ts)       # SPXW PM 0DTE stays
    assert not is_dead_am("convex_eod_set", date(2027, 1, 15), ts)    # Jan monthly stays
    assert not is_dead_am(None, date(2026, 12, 18), ts)


def test_tenor_load_book_drops_am_monthly_settling_next_open():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.market.tenor_data import load_book
    from trading_intel.memory.models import OiChainEod

    eng = create_engine("sqlite://")
    OiChainEod.__table__.create(eng)
    ts = datetime(2026, 12, 17, 16, 0)
    with Session(eng) as s:
        for src, exp, k in (("convex_eod_set", date(2026, 12, 18), 7000.0),   # Dec quarterly AM: dead
                            ("convex_eod", date(2026, 12, 18), 7100.0),       # SPXW PM 0DTE: live
                            ("convex_eod_set", date(2027, 1, 15), 7200.0)):   # Jan AM monthly: live
            s.add(OiChainEod(symbol="SPX", ts=ts, source=src, expiry=exp, strike=k, cp="P", iv=0.2, oi=100))
        s.commit()
        df = load_book(s, "SPX", ts)
    assert sorted(df["strike"]) == [7100.0, 7200.0]
    assert list(df.columns) == ["strike", "cp", "iv", "oi", "expiry"]
