"""gex_transition banks a day only once its closing SPX snapshot is stored (2026-12-21: net GEX 0 from the 09:45 pull)."""
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import GreeksSnapshot
from trading_intel.scheduler.jobs.gex_transition import _closed_days

ROWS = [{"date": "2026-12-18"}, {"date": "2026-12-21"}]


@pytest.mark.parametrize("hour,kept", [(9, 1), (18, 2)])
def test_a_day_waits_for_its_closing_snapshot(hour, kept):
    eng = create_engine("sqlite://")
    GreeksSnapshot.__table__.create(eng)
    with Session(eng) as s:
        s.add(GreeksSnapshot(symbol="SPX", ts=datetime(2026, 12, 21, hour, 45), spot=1.0, gex_total=0.0, source="convex"))
        s.commit()
        assert len(_closed_days(s, ROWS)) == kept
