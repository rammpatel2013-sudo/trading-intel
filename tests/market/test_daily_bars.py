"""Finished sessions filled from the 15-minute bars (2026-12-21): the averages must not stand a day behind."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from trading_intel.api import confluence as cf
from trading_intel.market.confluence_layers import Bar, price_levels
from trading_intel.market.daily_bars import finished_sessions

MON = date(2026, 12, 21)


def day15(d, n=26, close=7348.56):
    t = datetime(d.year, d.month, d.day, 9, 30)
    return [{"ts": t + timedelta(minutes=15 * i), "open": 7345.0, "high": 7350.0 + (i == 0) * 16, "low": 7330.0, "close": close} for i in range(n)]


def test_full_day_half_day_and_running_day():
    assert finished_sessions(day15(MON), date(2026, 12, 18), MON)[0]["high"] == 7366.0
    assert finished_sessions(day15(MON, 12), date(2026, 12, 18), MON) == []                    # still trading
    assert len(finished_sessions(day15(date(2026, 12, 24), 14), MON, date(2026, 12, 24))) == 1  # 1 PM close
    assert finished_sessions(day15(MON), MON, MON) == []                                        # already stored


def test_confluence_bars_get_the_missing_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.memory.models import QuoteDaily
    from trading_intel.memory.models_flow import Bars15m

    eng = create_engine("sqlite://")
    QuoteDaily.__table__.create(eng)
    Bars15m.__table__.create(eng)
    with Session(eng) as s:
        for i in range(30):
            s.add(QuoteDaily(symbol="SPX", date=date(2026, 12, 18) - timedelta(days=i), open=7200, high=7210, low=7190, close=7200, volume=0))
        for b in day15(MON):
            s.add(Bars15m(symbol="SPX", source="fmp", volume=1.0, **b))
        s.commit()
        got = cf._bars(s, "SPX", MON)
        assert got[-1].d == MON and got[-1].close == 7348.56 and got[-2].d == date(2026, 12, 18)
        assert cf._bars(s, "SPX", date(2026, 12, 18))[-1].d == date(2026, 12, 18)
    lv, _ = price_levels(got, as_of=MON, spot=7348.56)
    sma20 = next(x["level"] for x in lv if x["label"] == "SMA20")
    assert sma20 == pytest.approx((19 * 7200 + 7348.56) / 20, abs=0.1)


def test_anchored_vwap_survives_a_late_spy_day():
    d0 = date(2026, 9, 1)
    px = [7000 + 5 * abs(20 - i % 40) for i in range(80)]
    spx = [Bar(d0 + timedelta(days=i), p, p + 5, p - 5, p, None) for i, p in enumerate(px)]
    spy = [Bar(b.d, b.open / 10, b.high / 10, b.low / 10, b.close / 10, 1e6) for b in spx]
    full, _ = price_levels(spx, as_of=spx[-1].d, spot=7050, spy=spy)
    late, gaps = price_levels(spx, as_of=spx[-1].d, spot=7050, spy=spy[:-1])
    n = lambda q: sum("anchored" in x["label"] for x in q)  # noqa: E731
    assert n(full) and n(late) == n(full) and any("runs to" in g for g in gaps)
