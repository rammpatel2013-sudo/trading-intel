"""bottom_watch job helpers (2026-12-19): expiries, tickers, holiday Thursday, the throttled puller."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from trading_intel.scheduler.jobs import bottom_watch as job


def test_expiries_and_ticker():
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(0, 110) if (date(2026, 9, 1) + timedelta(days=i)).weekday() < 5]
    ex = job.expiries_for(days)
    assert ex[0] == date(2026, 9, 18) and date(2027, 1, 15) in ex and date(2027, 2, 19) in ex
    assert job.ticker(date(2026, 12, 18), "P", 6850) == "O:SPX261218P06850000"


class FakeClient:
    """Friday expiry has no bars (holiday) -> the job must use the Thursday ticker."""

    def __init__(self) -> None:
        self.asked = []

    def aggs(self, tk, frm, to, adjusted=None):
        self.asked.append(tk)
        if "SPX260619" in tk:
            return pd.DataFrame(columns=["t", "c", "v"])
        t = int(pd.Timestamp("2026-06-01 04:00", tz="UTC").timestamp() * 1000)
        return pd.DataFrame([{"t": t, "c": 12.5, "v": 3}])


def test_puller_holiday_thursday(monkeypatch):
    monkeypatch.setattr(job, "RATE_S", 0.0)
    cli = FakeClient()
    p = job.Puller(cli, workers=2)
    days = [date(2026, 6, 1)]
    used, rows = p.expiry(date(2026, 6, 19), days, {date(2026, 6, 1): 7000.0})
    assert used == date(2026, 6, 18)
    assert rows and rows[0]["day"] == date(2026, 6, 1) and rows[0]["close"] == 12.5
    assert {r["cp"] for r in rows} == {"C", "P"}


def test_puller_gives_up(monkeypatch):
    monkeypatch.setattr(job, "RATE_S", 0.0)
    monkeypatch.setattr(job._time, "sleep", lambda s: None)

    class Bad:
        def aggs(self, *a, **k):
            raise RuntimeError("502")

    p = job.Puller(Bad())
    assert p.bars("O:SPX261218P06850000", date(2026, 12, 1), date(2026, 12, 2)) is None and p.failed == 1
