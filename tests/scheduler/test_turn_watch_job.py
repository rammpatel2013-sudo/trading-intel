"""The evening job on a small database: one saved row, posts once, no old close as news."""
from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from tests.market.test_turn_checks import days, falling
from trading_intel.memory.models import BreadthSnapshot, Signal, VixData
from trading_intel.memory.models_equity import EquityBar
from trading_intel.scheduler.jobs import turn_watch as job

LAST = date(2026, 12, 23)


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setattr(job, "is_trading_session", lambda d=None: d.weekday() < 5)
    eng = create_engine("sqlite://")
    for t in (BreadthSnapshot, Signal, VixData, EquityBar):
        t.__table__.create(eng)
    with Session(eng) as s:
        close = [*falling(300), 104.0, 105.0, 105.5, 106.0]
        for i, (d, c) in enumerate(zip(days(len(close), LAST), close, strict=True)):
            for sym in ("SPX", "RSP", "QQEW", "SPY"):
                s.add(EquityBar(symbol=sym, date=d, high=c, low=c, close=c, open=c, volume=1))
            s.add(VixData(date=d, vix=25.0, vvix=100.0, vix9d=24.0 + 3 * (i < 300), vix3m=26.0))
        s.commit()
        yield s


def test_saves_one_row_and_posts_once(session, monkeypatch):
    from trading_intel.posts import deliver
    from trading_intel.report_pages import fear_kit

    sent = []
    monkeypatch.setattr(deliver, "send", lambda post, text, files=(), settings=None: sent.append((post, text)) or True)
    monkeypatch.setattr(fear_kit, "shoot", lambda pages, out: ([], []))
    p = job.run(session, upto=LAST)
    job.run(session, upto=LAST)
    rows = session.execute(select(Signal).where(Signal.signal_type == "TURN_WATCH")).scalars().all()
    assert len(rows) == 1 and rows[0].payload["posted"] is True and p["day"] == "2026-12-23"
    assert [x[0] for x in sent] == ["turn_watch"] and "Big-day hold" in sent[0][1]


def test_an_old_close_is_not_news(session, monkeypatch):
    from trading_intel.posts import deliver

    session.add(Signal(ts=datetime(2026, 12, 1, 18), symbol="SPX", signal_type="TURN_WATCH", payload={"day": "2026-12-01"}))
    session.commit()
    monkeypatch.setattr(deliver, "send", lambda *a, **k: pytest.fail("posted an old close"))
    assert job.run(session, upto=date(2026, 12, 24))["day"] == "2026-12-23"


def test_the_post_carries_the_card_of_the_sign_that_fired(session, monkeypatch):
    from trading_intel.posts import deliver
    from trading_intel.report_pages import fear_kit

    session.add(Signal(ts=datetime(2026, 12, 1, 18), symbol="SPX", signal_type="TURN_WATCH", payload={"day": "2026-12-01"}))
    session.commit()
    pages, texts = [], []
    monkeypatch.setattr(deliver, "send", lambda post, text, files=(), settings=None: texts.append(text) or True)
    monkeypatch.setattr(fear_kit, "shoot", lambda p, out: (pages.extend(n for n, _ in p), ([], []))[1])
    job.run(session, upto=LAST)
    assert pages == ["turn_b_big", "turn_watch"] and "What proves it wrong" in texts[0]


def test_value_shift_is_kept_on_its_session(session):
    from trading_intel.strategies import turn_watch as tw

    job.run(session, upto=LAST, discord=False)
    es = {"moves": [{"day": "2026-12-23", "pts": 45.0}], "word": "turned up"}
    assert tw.keep_shift(session, {"ES": es}) == 1 and tw.keep_shift(session, {"NQ": {"moves": [{"day": "2026-12-01", "pts": 1.0}]}}) == 0
    job.run(session, upto=LAST, discord=False)                      # a re-run of the evening job keeps it
    r = session.execute(select(Signal).where(Signal.signal_type == "TURN_WATCH")).scalars().one()
    assert r.payload["value_shift"]["ES"]["word"] == "turned up"


def test_no_closes_returns_none(session):
    assert job.run(session, upto=date(2025, 11, 3), discord=False) is None
    assert np.isfinite(1.0)
