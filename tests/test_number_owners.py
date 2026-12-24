"""Every number has one owner, and every other column that holds it is known (2026-12-23, hard rule 8)."""
import importlib
import pkgutil

import pytest

import trading_intel.memory as mm
from trading_intel.memory import number_owners as N

COPIES_MAX = 12         # the same number stored twice; lower it when one is removed, never raise it


def _meta():
    for x in pkgutil.iter_modules(mm.__path__):
        if x.name.startswith("models"):
            importlib.import_module(f"trading_intel.memory.{x.name}")
    from trading_intel.memory.models import Base

    return Base.metadata


@pytest.mark.parametrize("n", N.NUMBERS, ids=lambda n: n.label)
def test_every_place_a_number_is_stored_is_listed(n):
    found, known = N.candidates(_meta(), n), {n.owner, *n.others}
    new = sorted(found - known)
    assert not new, (f"{n.label}: {new} may be a second copy. The owner is {n.owner}: read it from there. If this really is "
                     "a stamp, raw feed or another book, list it with the reason in trading_intel/memory/number_owners.py")
    gone = sorted(known - found)
    assert not gone, f"{n.label}: {gone} no longer exist, delete them from number_owners.py"
    assert set(n.others.values()) <= set(N.KINDS) and n.owner not in n.others


def test_the_copies_only_get_fewer():
    assert len(N.copies()) == COPIES_MAX, f"{len(N.copies())} copies listed; set COPIES_MAX when one is removed"


def _mirror_db():
    from datetime import date

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    _meta()
    from trading_intel.memory.models import OiChainDaily, SkewSnapshot, SwingFeature, VolRichness, WallLevel
    from trading_intel.memory.models_compass import CompassDaily

    eng = create_engine("sqlite://")
    for m in (OiChainDaily, SkewSnapshot, SwingFeature, VolRichness, WallLevel, CompassDaily):
        m.__table__.create(eng)
    with eng.begin() as c:
        c.exec_driver_sql("create table quotes_daily (symbol text, date date, rv20 float)")
    return Session(eng), date(2026, 12, 22), SkewSnapshot, SwingFeature, CompassDaily


def test_the_nightly_check_names_a_mirror_that_drifted_and_reads_the_30_day_row_only():
    s, day, Skew, Swing, Compass = _mirror_db()
    s.add(Compass(symbol="NVDA", date=day, iv30=0.494, skew25=0.032, gex=5768.0))
    s.add(Skew(id=1, symbol="NVDA", ts=day, horizon_dte=30, atm_iv=0.494, rr_25d=0.032))
    s.add(Skew(id=2, symbol="NVDA", ts=day, horizon_dte=180, atm_iv=0.4939, rr_25d=0.0486))     # another horizon, not a drift
    s.add(Swing(id=1, symbol="NVDA", ts=day, atm_iv=0.494, skew_25d=0.032, gex=7660.0))
    from trading_intel.memory.models import WallLevel

    for w, k in ((7, 136.0), (60, 140.0)):
        s.add(WallLevel(symbol="NVDA", ts=day, book="eod", dte_max=w, call_wall=k, put_wall=130.0))
    s.query(Compass).update({"call_wall": 140.0, "put_wall": 130.0})                            # the 60-day wall, not the 7-day one
    s.commit()
    assert N.mirror_check(s, day) == ["swing_features.gex shows something else than its owner compass_daily.gex on 1 of 1 names"]
