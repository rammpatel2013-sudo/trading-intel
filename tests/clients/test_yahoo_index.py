"""Yahoo is a backup: only today's closing quote counts, and only when FMP has nothing."""
from __future__ import annotations

from datetime import date, datetime

from trading_intel.clients import yahoo_index as y
from trading_intel.timeutils import EASTERN

DAY = date(2026, 12, 23)


def answer(at: datetime, price: float = 15.68) -> dict:
    return {"chart": {"result": [{"meta": {"regularMarketPrice": price, "regularMarketTime": at.replace(tzinfo=EASTERN).timestamp()}}]}}


def test_only_the_closing_quote_of_that_day():
    assert y.closing_quote(answer(datetime(2026, 12, 23, 16, 15, 1)), DAY) == 15.68
    assert y.closing_quote(answer(datetime(2026, 12, 22, 16, 15, 1)), DAY) is None     # yesterday's
    assert y.closing_quote(answer(datetime(2026, 12, 23, 15, 40)), DAY) is None        # still trading
    assert y.closing_quote(answer(datetime(2026, 12, 23, 20, 30)), DAY) is None        # night session
    assert y.closing_quote({"chart": {"result": None}}, DAY) is None


def test_half_day_close():
    d = date(2026, 12, 24)
    assert y.closing_quote(answer(datetime(2026, 12, 24, 13, 15)), d) == 15.68
    assert y.closing_quote(answer(datetime(2026, 12, 24, 12, 50)), d) is None


def test_yahoo_is_asked_only_when_fmp_has_nothing():
    asked = []

    def yahoo(name, day):
        asked.append(name)
        return 2.0

    def broken(name, day):
        raise RuntimeError("down")

    assert y.behind(lambda n, d: 1.0, yahoo)("VIX", DAY) == 1.0 and not asked
    assert y.behind(lambda n, d: None, yahoo)("VIX", DAY) == 2.0
    assert y.behind(broken, yahoo)("VVIX", DAY) == 2.0
    assert y.behind(None, yahoo)("VIX9D", DAY) == 2.0 and asked == ["VIX", "VVIX", "VIX9D"]


def test_a_dead_yahoo_is_none():
    class Dead:
        @staticmethod
        def get(*a, **k):
            raise OSError("no route")

    assert y.close("VIX", DAY, client=Dead) is None
