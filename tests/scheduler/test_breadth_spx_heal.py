"""Breadth job (2026-12-20): banked provisional SPY-scaled SPX closes are swapped for the real close."""

from __future__ import annotations

from datetime import date

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.market import norseman as nm
from trading_intel.memory.models import BreadthSnapshot
from trading_intel.scheduler.jobs import breadth as job
from trading_intel.strategies import norseman_regime as nr

FRI, THU, WED = date(2026, 12, 18), date(2026, 12, 17), date(2026, 12, 16)


def _session() -> Session:
    engine = create_engine("sqlite://")
    BreadthSnapshot.__table__.create(engine)
    s = Session(engine)
    s.add_all([
        BreadthSnapshot(id=1, ts=WED, source="fmp_sp500", spx_close=6974.08, bull_bear_line=7060.07, above_bbl=False),
        BreadthSnapshot(id=2, ts=THU, source="fmp_sp500", spx_close=7204.40, bull_bear_line=7060.07, above_bbl=True),
        BreadthSnapshot(id=3, ts=FRI, source="fmp_sp500", spx_close=7279.16, bull_bear_line=7300.00, above_bbl=False),
    ])
    s.commit()
    return s


def test_heal_swaps_provisional_closes(monkeypatch):
    real = [nm.Bar(WED, 7000, 6900, 6974.08), nm.Bar(THU, 7210, 7000, 7196.60), nm.Bar(FRI, 7310, 7200, 7301.33)]
    monkeypatch.setattr(nr, "_bars", lambda s, sym, as_of: real)
    s = _session()
    assert job.heal_spx_closes(s, FRI) == 2  # Wed already right
    got = {r.ts: (r.spx_close, r.above_bbl) for r in s.execute(select(BreadthSnapshot)).scalars()}
    assert got[THU][0] == 7196.60 and got[FRI] == (7301.33, True)  # above_bbl re-derived
    assert job.heal_spx_closes(s, FRI) == 0  # idempotent


def test_heal_leaves_rows_without_a_real_bar(monkeypatch):
    monkeypatch.setattr(nr, "_bars", lambda s, sym, as_of: [nm.Bar(WED, 7000, 6900, 6974.08)])
    s = _session()
    assert job.heal_spx_closes(s, FRI) == 0
    fri = s.execute(select(BreadthSnapshot).where(BreadthSnapshot.ts == FRI)).scalar_one()
    assert fri.spx_close == 7279.16  # provisional kept until the SPX bar lands
