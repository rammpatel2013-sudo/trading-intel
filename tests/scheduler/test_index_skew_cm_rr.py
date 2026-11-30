"""2026-11-22: SPX 25d RR falls back to vol_surface_cm (30d rung) + one-shot history backfill."""
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import IndexSkewDaily, VolSurfaceCM
from trading_intel.scheduler.jobs import index_skew


def _session() -> Session:
    eng = create_engine("sqlite://")
    IndexSkewDaily.__table__.create(eng)
    VolSurfaceCM.__table__.create(eng)
    return Session(eng)


def _cm(s: Session, day: date, put: float, call: float) -> None:
    s.add(VolSurfaceCM(symbol="SPX", ts=day, dte=30, delta=25.0, side="put", iv=put))
    s.add(VolSurfaceCM(symbol="SPX", ts=day, dte=30, delta=25.0, side="call", iv=call))
    s.add(VolSurfaceCM(symbol="SPX", ts=day, dte=7, delta=25.0, side="put", iv=0.9))  # other rung ignored


def test_cm_rr_reads_put_minus_call_at_30d() -> None:
    s = _session()
    _cm(s, date(2026, 11, 20), 0.398, 0.266)
    s.flush()
    rr = index_skew._cm_rr_for(s, date(2026, 11, 20))
    assert abs(rr - 0.132) < 1e-9
    # Monday read still finds Friday (within 4 days); exact mode does not
    assert index_skew._cm_rr_for(s, date(2026, 11, 23)) is not None
    assert index_skew._cm_rr_for(s, date(2026, 11, 23), exact=True) is None
    # too old -> None
    assert index_skew._cm_rr_for(s, date(2026, 11, 30)) is None


def test_backfill_fills_nulls_and_percentiles() -> None:
    s = _session()
    days = [date(2026, 9, 1 + i) for i in range(25)]
    for i, d in enumerate(days):
        s.add(IndexSkewDaily(date=d))
        _cm(s, d, 0.20 + i * 0.001, 0.15)
    s.flush()
    n = index_skew.backfill_rr_from_cm(s)
    assert n == 25
    rows = s.query(IndexSkewDaily).order_by(IndexSkewDaily.date).all()
    assert all(r.spx_rr_25d_30d is not None for r in rows)
    assert rows[5].spx_rr_pctile_252d is None  # cold (< 20 prior rows)
    assert rows[-1].spx_rr_pctile_252d == 1.0  # rising series -> top of its own history


def test_skew_ratio_takes_the_vol_level_out() -> None:
    """2026-11-23: same shape at a higher vol level = same ratio, but a bigger put-minus-call gap."""
    s = _session()
    _cm(s, date(2026, 11, 13), 0.20, 0.15)       # calm: RR 5 pts, ratio 1.333
    _cm(s, date(2026, 11, 20), 0.40, 0.30)       # vol doubled: RR 10 pts, ratio still 1.333
    s.flush()
    assert abs(index_skew._cm_rr_for(s, date(2026, 11, 20)) - 2 * index_skew._cm_rr_for(s, date(2026, 11, 13))) < 1e-9
    assert abs(index_skew._cm_ratio_for(s, date(2026, 11, 20)) - index_skew._cm_ratio_for(s, date(2026, 11, 13))) < 1e-9
    assert index_skew._cm_ratio_for(s, date(2026, 12, 1)) is None


def test_backfill_fills_ratio_and_its_percentile() -> None:
    s = _session()
    days = [date(2026, 9, 1 + i) for i in range(25)]
    for i, d in enumerate(days):
        s.add(IndexSkewDaily(date=d))
        _cm(s, d, 0.20 + i * 0.01, 0.15 + i * 0.0075)      # vol rising, ratio flat at 1.333
    s.flush()
    index_skew.backfill_rr_from_cm(s)
    last = s.query(IndexSkewDaily).order_by(IndexSkewDaily.date).all()[-1]
    assert last.spx_rr_pctile_252d == 1.0                   # RR (vol points) says "highest ever"
    assert abs(last.spx_skew_ratio_30d - 4 / 3) < 1e-9
    assert last.spx_skew_ratio_pctile_252d < 1.0            # ratio: nothing unusual
