"""2026-11-24: an index's history without today's bar gets it from the FMP quote after the close."""
from datetime import datetime

import pandas as pd

from trading_intel.clients import fmp_prices
from trading_intel.clients.fmp_prices import FmpPriceSource, quote_bar

ET = fmp_prices._ET


class _CV:
    def __init__(self, hist, quote):
        self.hist, self.quote, self.calls = hist, quote, []

    def fmp(self, ep, params):
        self.calls.append(ep)
        return self.quote if ep == "quote" else self.hist


class _Now(datetime):
    fixed = datetime(2026, 11, 23, 16, 40, tzinfo=ET)

    @classmethod
    def now(cls, tz=None):
        return cls.fixed


HIST = [{"date": "2026-11-20", "open": 7100, "high": 7120, "low": 6890, "close": 6910.39, "volume": 1}]


def _ts(y, m, d, h=16, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=ET).timestamp()


def test_spx_gets_today_from_quote_after_close(monkeypatch):
    monkeypatch.setattr(fmp_prices, "datetime", _Now)
    q = [{"price": 7238.1, "open": 6950, "dayHigh": 7250, "dayLow": 6940, "timestamp": _ts(2026, 11, 23)}]
    df = FmpPriceSource(_CV(HIST, q)).daily_history("SPX", period="5d")
    assert [d.date().isoformat() for d in df["date"]] == ["2026-11-20", "2026-11-23"]
    assert df["close"].iloc[-1] == 7238.1 and df["high"].iloc[-1] == 7250


def test_stale_quote_never_filed_under_today(monkeypatch):
    monkeypatch.setattr(fmp_prices, "datetime", _Now)
    q = [{"price": 6910.39, "timestamp": _ts(2026, 11, 20)}]
    df = FmpPriceSource(_CV(HIST, q)).daily_history("SPX", period="5d")
    assert len(df) == 1


def test_before_close_and_non_index_skip_quote(monkeypatch):
    class _Early(_Now):
        fixed = datetime(2026, 11, 23, 15, 30, tzinfo=ET)

    monkeypatch.setattr(fmp_prices, "datetime", _Early)
    cv = _CV(HIST, [])
    FmpPriceSource(cv).daily_history("SPX", period="5d")
    monkeypatch.setattr(fmp_prices, "datetime", _Now)
    FmpPriceSource(cv).daily_history("SPY", period="5d")
    assert "quote" not in cv.calls


def test_history_already_has_today_no_quote(monkeypatch):
    monkeypatch.setattr(fmp_prices, "datetime", _Now)
    cv = _CV(HIST + [{"date": "2026-11-23", "open": 1, "high": 1, "low": 1, "close": 7238, "volume": 1}], [])
    df = FmpPriceSource(cv).daily_history("SPX", period="5d")
    assert "quote" not in cv.calls and len(df) == 2


def test_quote_bar_guards():
    from datetime import date

    assert quote_bar({"price": 0, "timestamp": _ts(2026, 11, 23)}, date(2026, 11, 23)) is None
    assert quote_bar({"price": 5}, date(2026, 11, 23)) is None
    b = quote_bar({"price": 5.0, "timestamp": _ts(2026, 11, 23)}, date(2026, 11, 23))
    assert b["open"] == 5.0 and b["low"] == 5.0 and isinstance(pd.Timestamp(b["date"]), pd.Timestamp)


def test_partial_today_row_dropped_during_session(monkeypatch):
    """2026-12-10: a 13:40 ET run got today's live bar from the history endpoint and filed it as settled."""

    class _Mid(_Now):
        fixed = datetime(2026, 12, 10, 13, 40, tzinfo=ET)

    monkeypatch.setattr(fmp_prices, "datetime", _Mid)
    hist = [{"date": "2026-12-09", "open": 1, "high": 1, "low": 1, "close": 23819.49, "volume": 1},
            {"date": "2026-12-10", "open": 1, "high": 1, "low": 1, "close": 23323.44, "volume": 0}]
    for sym in ("NYA", "SMH"):
        df = FmpPriceSource(_CV(hist, [])).daily_history(sym, period="5d")
        assert [d.date().isoformat() for d in df["date"]] == ["2026-12-09"]


def test_today_row_kept_after_close(monkeypatch):
    monkeypatch.setattr(fmp_prices, "datetime", _Now)  # 16:40 ET on 11/23
    hist = HIST + [{"date": "2026-11-23", "open": 1, "high": 1, "low": 1, "close": 7238.1, "volume": 1}]
    df = FmpPriceSource(_CV(hist, [])).daily_history("SMH", period="5d")
    assert [d.date().isoformat() for d in df["date"]] == ["2026-11-20", "2026-11-23"]
