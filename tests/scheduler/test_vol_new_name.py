"""A watchlist name that is not in ``tickers`` yet must not stop the skew / vol tables (12/22: CRDO, LEN)."""

from datetime import date

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from trading_intel.memory.models import SkewSnapshot, Ticker, VolRichness
from trading_intel.scheduler.jobs import skew_snapshots, vol_richness


@pytest.mark.parametrize(("job", "model"), [(skew_snapshots, SkewSnapshot), (vol_richness, VolRichness)])
def test_new_name_is_added_first(job, model):
    eng = create_engine("sqlite://")
    event.listen(eng, "connect", lambda c, _r: c.execute("PRAGMA foreign_keys=ON"))
    for t in (Ticker, model):
        t.__table__.create(eng)
    with Session(eng) as s:
        s.add(Ticker(symbol="AAPL", is_active=True))
        s.commit()
        rows = [{c: None for c in job._UPDATE_COLS} | {"symbol": x, "ts": date(2026, 12, 22), "horizon_dte": 30}
                for x in ("AAPL", "CRDO")]
        for _ in range(2):
            job._upsert(s, rows)
            s.commit()
        assert sorted(s.execute(select(model.symbol)).scalars()) == ["AAPL", "CRDO"]
        assert sorted(s.execute(select(Ticker.symbol)).scalars()) == ["AAPL", "CRDO"]
