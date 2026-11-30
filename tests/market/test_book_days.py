"""D1 (2026-11-30): look back by DAY - SPX has two stored books a day."""
from datetime import date, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.market.book_days import book_days
from trading_intel.memory.models import OiChainEod


def test_two_books_a_day_count_once():
    eng = create_engine("sqlite://")
    OiChainEod.__table__.create(eng)
    with Session(eng) as s:
        for d in (24, 25, 27):
            for hh, src in ((0, "convex_am"), (0, "cvx_full"), (16, "convex_eod")):
                s.add(OiChainEod(symbol="SPX", ts=datetime(2026, 11, d, hh), source=src, expiry=date(2026, 12, 18),
                                 strike=7000.0, cp="C", oi=10))
        s.add(OiChainEod(symbol="SPX", ts=datetime(2026, 11, 28), source="cvx_full", expiry=date(2026, 12, 18),
                         strike=7000.0, cp="C", oi=10))     # ledger-only book: not a book day
        s.commit()
        assert book_days(s, "SPX", 2) == [date(2026, 11, 27), date(2026, 11, 25)]
        assert book_days(s, "SPX", 9) == [date(2026, 11, 27), date(2026, 11, 25), date(2026, 11, 24)]
