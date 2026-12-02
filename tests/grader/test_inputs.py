"""Trade grader inputs (2026-12-02): reads the chain snapshot + daily bars from the database (SQLite here),
picks the expiry, prices legs from quote mid / last; vendor bars come from an injected fake."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.grader import inputs as gi
from trading_intel.grader import run_find, run_grade
from trading_intel.memory.models import (
    Base,
    EarningsEvent,
    GreeksChain,
    GreeksSnapshot,
    OiChainEod,
    SkewSnapshot,
)
from trading_intel.memory.models_equity import EquityBar

TABLES = [GreeksChain.__table__, EquityBar.__table__, OiChainEod.__table__, GreeksSnapshot.__table__,
          EarningsEvent.__table__, SkewSnapshot.__table__]
NOW = datetime(2026, 12, 2, 11, 0)


class FakeCV:
    def fmp(self, endpoint, params):
        hours = 4 if "4hour" in endpoint else 1
        out, px = [], 345.0
        for i in range(160):
            t = NOW - timedelta(hours=hours * (160 - i))
            px += np.sin(i / 7)
            out.append({"date": t.strftime("%Y-%m-%d %H:%M:%S"), "open": px - 0.3, "high": px + 1, "low": px - 1,
                        "close": px, "volume": 1e6})
        return out[::-1]


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(gi, "eastern_now", lambda: NOW)
    eng = create_engine(f"sqlite:///{tmp_path / 'g.db'}")
    Base.metadata.create_all(eng, tables=TABLES)
    with Session(eng) as s:
        px = 300.0
        for i in range(260):
            px *= 1 + 0.002 * np.sin(i / 9) + 0.0006
            s.add(EquityBar(symbol="AAPL", date=date(2025, 12, 1) + timedelta(days=i), open=px - 1, high=px + 2,
                            low=px - 2, close=px, volume=40_000_000))
        exp = date(2027, 1, 8)
        for k in range(300, 405, 5):
            iv = 0.22 + 0.4 * abs(np.log(k / 350.0))
            for cp in ("C", "P"):
                intrinsic = max(350 - k, 0) if cp == "P" else max(k - 350, 0)
                s.add(GreeksChain(symbol="AAPL", ts=NOW.replace(minute=5), expiry=exp, strike=float(k), cp=cp,
                                  iv=iv, px_close=round(intrinsic + 6 * np.exp(-((k - 350) / 25) ** 2) + 0.4, 2),
                                  bid=None, ask=None, oi=200, spot=350.0, source="cvforge_bank", root=""))
        s.commit()
        yield s


def test_pick_expiry_prefers_35_days():
    t = date(2026, 12, 2)
    exps = [date(2026, 12, 18), date(2027, 1, 8), date(2027, 1, 15), date(2027, 3, 19)]
    assert gi.pick_expiry(exps, t) == date(2027, 1, 8)


def test_leg_price_mid_then_last():
    assert gi.leg_price({"bid": 1.0, "ask": 1.2, "px_close": 5.0}) == (pytest.approx(1.1), "mid")
    assert gi.leg_price({"bid": None, "ask": None, "px_close": 2.5}) == (2.5, "last")


def test_sessions_skip_weekends_and_holidays():
    assert gi.sessions_between(date(2026, 12, 2), date(2027, 1, 8)) == 25


def test_gather_and_run_end_to_end(db):
    mi = gi.gather(db, FakeCV(), "aapl")
    assert mi.symbol == "AAPL" and mi.expiry == date(2027, 1, 8) and not mi.h4.empty
    assert set(mi.chain["px_src"]) == {"last"}
    res, page = run_grade(db, FakeCV(), "AAPL", "+1 P350 -2 P340 +1 P330")
    assert res["trade"]["letter"] in "ABCDF" and "<script" not in page
    res2, page2 = run_find(db, FakeCV(), "AAPL", top=5)
    assert len(res2["ranked"]) <= 5 and "Best trades" in page2


def test_gather_without_vendor_still_grades(db):
    res, _ = run_grade(db, None, "AAPL", "+1 P350 -1 P340")
    assert "4h" not in res["summary"]["lean"]


def test_gather_keeps_the_row_with_data_when_strikes_repeat(db):
    for k in (340, 345, 350):
        for cp in ("C", "P"):
            db.add(GreeksChain(symbol="AAPL", ts=NOW.replace(minute=5), expiry=date(2027, 1, 8), strike=float(k),
                               cp=cp, iv=None, px_close=None, bid=None, ask=None, oi=0, spot=350.0,
                               source="cvforge_bank", root="AAPL1"))
    db.commit()
    mi = gi.gather(db, None, "AAPL")
    assert not mi.chain.duplicated(["strike", "cp"]).any()
    assert mi.chain["iv"].notna().all()


def test_vendor_outage_still_grades_from_daily(db, monkeypatch):
    from trading_intel.errors import DataSourceError

    class DownCV:
        def fmp(self, endpoint, params):
            raise DataSourceError("502")

    monkeypatch.setattr(gi.time, "sleep", lambda s: None)
    res, _ = run_grade(db, DownCV(), "AAPL", "+1 P350 -1 P340")
    assert "4h" not in res["summary"]["lean"] and res["trade"]["letter"] in "ABCDF"
