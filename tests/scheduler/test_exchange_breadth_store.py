"""batch5 fix 4 (2026-12-01): exchange_breadth stores bars in equity_bars and pulls only the tail next time."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from trading_intel.memory.models import Base
from trading_intel.memory.models_equity import EquityBar
from trading_intel.scheduler.jobs import exchange_breadth as J

END = date(2026, 11, 30)
START = END - timedelta(days=430)


def _days(a, b):
    d, out = a, []
    while d <= b:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


class FakeFMP:
    def __init__(self):
        self.calls = []

    def fmp(self, ep, p):
        self.calls.append((p["symbol"], p["from"]))
        a, b = date.fromisoformat(p["from"]), date.fromisoformat(p["to"])
        base = 100.0 if p["symbol"] == "AAA" else 50.0
        return [{"date": d.isoformat(), "open": base, "high": base + 1 + (d.toordinal() % 97) * 0.01, "low": base - 1,
                 "close": base + (d.toordinal() % 97) * 0.01, "volume": 1000} for d in _days(a, b)]


def test_first_run_full_second_run_tail_only_same_answer(monkeypatch):
    monkeypatch.setattr(J, "MAX_PER_MIN", 10**9)
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[EquityBar.__table__])
    uni = {"AAA": "nyse", "BBB": "nasdaq"}
    want = _days(END - timedelta(days=6), END)
    with Session(eng) as s:
        c1 = FakeFMP()
        agg1, got1, st1 = J.fetch_store_fold(s, c1, uni, START, END, want)
        assert st1["full"] == 2 and st1["tail"] == 0 and got1 == 2
        n = s.execute(select(func.count()).select_from(EquityBar)).scalar()
        assert n == 2 * len(_days(START, END))
        c2 = FakeFMP()
        agg2, got2, st2 = J.fetch_store_fold(s, c2, uni, START, END, want)
        assert st2["tail"] == 2 and st2["full"] == 0
        assert all(date.fromisoformat(f) >= END - timedelta(days=J.OVERLAP_DAYS) for _, f in c2.calls)
        assert s.execute(select(func.count()).select_from(EquityBar)).scalar() == n      # no duplicates
    assert agg1 == agg2 and got2 == 2


def test_since_backfill_fills_only_missing_history(monkeypatch):
    """2026-12-02 stage scan: --since pulls [since, first stored bar) once; a name already deep enough is skipped."""
    monkeypatch.setattr(J, "MAX_PER_MIN", 10**9)
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[EquityBar.__table__])
    uni = {"AAA": "nyse", "BBB": "nasdaq"}
    since = date(2023, 1, 2)
    with Session(eng) as s:
        J.fetch_store_fold(s, FakeFMP(), uni, START, END, [END])
        before = s.execute(select(func.count()).select_from(EquityBar)).scalar()
        c = FakeFMP()
        st = J.backfill_history(s, c, uni, since, END)
        assert st["pulled"] == 2 and st["failed"] == 0 and {x[1] for x in c.calls} == {since.isoformat()}
        first = s.execute(select(func.min(EquityBar.date))).scalar()
        assert first == since
        n = s.execute(select(func.count()).select_from(EquityBar)).scalar()
        assert n == 2 * len(_days(since, END)) and n > before
        st2 = J.backfill_history(s, FakeFMP(), uni, since, END)
        assert st2["pulled"] == 0 and st2["had_history"] == 2
