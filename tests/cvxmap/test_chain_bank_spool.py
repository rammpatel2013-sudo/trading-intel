"""Minute chain bank retry file (2026-12-13): a dropped / failed minute is spooled and filed later, not lost."""
import datetime
import os
import sys

from sqlalchemy import create_engine

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "cvxmap"))
import chain_bank_min as CB  # noqa: E402


def _rows():
    ts = datetime.datetime(2026, 12, 14, 10, 15)
    return [{"symbol": "SPX", "ts": ts, "source": CB.SOURCE, "root": "SPXW", "expiry": datetime.date(2026, 12, 14),
             "strike": 7000.0 + i * 5, "cp": "C", "oi": 10, "volume": 1, "ingested_at": ts} for i in range(3)]


def test_spool_then_drain(tmp_path):
    from trading_intel.memory.models import Base, GreeksChain

    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[GreeksChain.__table__])
    path = CB.spool(_rows(), str(tmp_path))
    assert path and os.path.exists(path)
    back = CB.read_spool(path)
    assert back[0]["expiry"] == datetime.date(2026, 12, 14) and back[0]["ts"].hour == 10
    assert CB.drain_spool(eng, str(tmp_path)) == 3
    assert not os.listdir(tmp_path)
    with eng.connect() as c:
        assert c.execute(GreeksChain.__table__.select()).fetchall().__len__() == 3
