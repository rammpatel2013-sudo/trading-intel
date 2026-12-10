"""macro_series: FRED recession series -> macro_series (2026-12-10)."""
from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.errors import DataSourceError
from trading_intel.memory.models import MacroSeries
from trading_intel.scheduler.jobs import macro_series as ms


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    MacroSeries.__table__.create(eng)
    with Session(eng) as s:
        yield s


class FakeFred:
    def __init__(self, value=1.0, fail=()):
        self.value, self.fail, self.calls = value, set(fail), []

    def observations(self, sid, start):
        self.calls.append((sid, start))
        if sid in self.fail:
            raise DataSourceError("down")
        return [{"date": date(2026, 12, 1), "value": self.value, "available_date": date(2026, 12, 2)},
                {"date": date(2026, 12, 1), "value": self.value, "available_date": date(2026, 12, 2)},
                {"date": date(2026, 12, 2), "value": self.value, "available_date": None}]


def test_bank_upserts_and_revisions_overwrite(session):
    ms.bank(session, FakeFred(1.0), "2025-01-01", series=("T10Y3M", "ICSA"))
    ms.bank(session, FakeFred(2.0), "2025-01-01", series=("T10Y3M", "ICSA"))
    rows = session.execute(select(MacroSeries)).scalars().all()
    assert len(rows) == 4 and {r.value for r in rows} == {2.0} and {r.source for r in rows} == {"fred"}


def test_one_failed_series_does_not_stop_the_rest(session):
    got = ms.bank(session, FakeFred(fail={"NFCI"}), "2025-01-01", series=("NFCI", "BAA10Y"))
    assert got == {"NFCI": 0, "BAA10Y": 2}


def test_series_list_covers_every_check():
    from trading_intel.market import swing_gate_data  # noqa: F401 - imports SERIES from the job
    for sid in ("T10Y3M", "SAHMREALTIME", "ICSA", "NFCI", "BAA10Y", "DGS10", "DTB3", "UNRATE", "IC4WSA", "STLFSI4"):
        assert sid in ms.SERIES
