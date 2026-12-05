"""futures_bars: FMP 15-minute bars -> bars_15m (2026-12-05)."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.memory.models_flow import Bars15m
from trading_intel.scheduler.jobs import futures_bars as fb


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    Bars15m.__table__.create(eng)
    with Session(eng) as s:
        yield s


class FakeCV:
    def __init__(self):
        self.calls = []

    def fmp(self, ep, params):
        self.calls.append((ep, params))
        return [{"date": f"{params['from']} 09:30:00", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10},
                {"date": f"{params['from']} 09:30:00", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10},
                {"date": "junk", "high": 1, "low": 1}]


def test_parse_dedupes_and_skips_junk():
    rows = fb.parse("ES", FakeCV().fmp("x", {"from": "2026-12-04"}), datetime(2026, 12, 5))
    assert len(rows) == 1 and rows[0]["ts"] == datetime(2026, 12, 4, 9, 30) and rows[0]["source"] == "fmp"


def test_fetch_walks_week_chunks_with_fmp_symbol():
    cv = FakeCV()
    fb.fetch(cv, "ES", date(2026, 11, 1), date(2026, 11, 20), datetime(2026, 12, 5))
    assert [c[1]["symbol"] for c in cv.calls] == ["ESUSD"] * 3
    assert cv.calls[0][0] == "historical-chart/15min"


def test_bank_is_idempotent(session, monkeypatch):
    monkeypatch.setattr(fb, "eastern_today", lambda: date(2026, 12, 5))
    fb.bank(session, FakeCV(), days=3)
    fb.bank(session, FakeCV(), days=3)
    n = session.execute(select(Bars15m)).all()
    assert len(n) == 4   # one bar per symbol (same start day); the re-run adds nothing
