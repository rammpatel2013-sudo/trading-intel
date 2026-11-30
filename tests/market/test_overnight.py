"""Tests for the overnight read (monday1 #9, 2026-11-22): window, drift, bars job, tape summary."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.market import overnight as ov
from trading_intel.memory.models import TasPrint
from trading_intel.memory.models_equity import EquityBar
from trading_intel.memory.models_flow import Bars1m
from trading_intel.scheduler.jobs import overnight_bars as job


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite://")
    for tbl in (Bars1m, EquityBar, TasPrint):
        tbl.__table__.create(engine)
    with Session(engine) as s:
        yield s


def _ms(y, mo, d, h, mi):   # Eastern wall time (EST, UTC-5 in late November) -> UTC epoch ms
    return int(datetime(y, mo, d, h + 5, mi, tzinfo=timezone.utc).timestamp() * 1000)


def test_window_spans_weekend_and_early_close():
    lo, hi = ov.window(date(2026, 11, 23))           # Monday -> from Friday 16:00
    assert lo == datetime(2026, 11, 20, 16, 0) and hi == datetime(2026, 11, 23, 9, 30)
    lo, _ = ov.window(date(2026, 11, 30))            # after the Fri 11/27 13:00 early close
    assert lo == datetime(2026, 11, 27, 13, 0)
    assert ov.prev_session(date(2026, 11, 27)) == date(2026, 11, 25)   # Thanksgiving skipped


def test_drift_math():
    r = ov.drift(100.0, [(101.0, 99.5, 100.5), (100.8, 98.0, 99.0)])
    assert r["drift_pct"] == -1.0 and r["high_pct"] == 1.0 and r["low_pct"] == -2.0 and r["bars"] == 2
    assert ov.drift(None, [(1, 1, 1)]) is None and ov.drift(100.0, []) is None


class _Fake:
    def __init__(self):
        self.calls = []

    def aggs(self, sym, **kw):
        self.calls.append((sym, kw["frm"], kw["to"]))
        rows = [{"t": _ms(2026, 11, 19, 15, 59), "o": 1, "h": 1, "l": 1, "c": 1, "v": 1},    # RTH: dropped
                {"t": _ms(2026, 11, 19, 16, 30), "o": 100, "h": 101, "l": 99, "c": 100.5, "v": 5},
                {"t": _ms(2026, 11, 20, 4, 0), "o": 100.5, "h": 102, "l": 100, "c": 101, "v": 5},
                {"t": _ms(2026, 11, 20, 9, 29), "o": 101, "h": 101.2, "l": 100.8, "c": 101.0, "v": 5},
                {"t": _ms(2026, 11, 20, 9, 30), "o": 1, "h": 1, "l": 1, "c": 1, "v": 1}]     # open: dropped
        return pd.DataFrame(rows)


def test_job_banks_only_overnight_minutes_and_summary_reads_them(session):
    fake = _Fake()
    out = job.run(session, day=date(2026, 11, 20), client=fake)
    assert out["rows"] == 9 and len(fake.calls) == 3          # 3 minutes x SPY/QQQ/IWM, one call each
    assert fake.calls[0] == ("SPY", "2026-11-19", "2026-11-20")
    job.run(session, day=date(2026, 11, 20), client=_Fake())   # idempotent upsert
    assert session.query(Bars1m).count() == 9
    session.add(EquityBar(symbol="SPY", date=date(2026, 11, 19), close=100.0))
    session.commit()
    s = ov.summary(session, date(2026, 11, 20))
    spy = s["etfs"]["SPY"]
    assert spy["drift_pct"] == 1.0 and spy["high_pct"] == 2.0 and spy["low_pct"] == -1.0
    assert "QQQ" not in s["etfs"]                             # no prior close -> no row (not a guess)


def test_job_skips_weekend(session):
    assert job.run(session, day=date(2026, 11, 22), client=_Fake())["status"] == "skipped"


def test_tape_overnight_counts_gth_and_pre_on_the_0dte_expiry(session):
    d = date(2026, 11, 20)
    def p(sess, cp, side, size, exp=d):
        session.add(TasPrint(captured_at=datetime(2026, 11, 20, 8), ts=datetime(2026, 11, 20, 3), trade_date=d,
                             symbol="x", root="SPXW", expiry=exp, cp=cp, side=side, size=size,
                             notional=size * 1000.0, session=sess))
    p("gth", "C", "buy", 30); p("pre", "P", "sell", 10); p("rth", "C", "buy", 999); p("gth", "C", "buy", 50,
                                                                                    exp=date(2026, 11, 23))
    session.commit()
    t = ov.tape_overnight(session, d)
    assert t["contracts"] == 40 and t["call_pct"] == 75.0 and t["bought_pct"] == 75.0
    assert t["by_session"] == {"gth": 1, "pre": 1}
    assert ov.tape_overnight(session, date(2026, 11, 19)) is None
