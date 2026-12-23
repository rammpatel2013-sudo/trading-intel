"""Every number has one owner, and every other column that holds it is known (2026-12-23, hard rule 8)."""
import importlib
import pkgutil

import pytest

import trading_intel.memory as mm
from trading_intel.memory import number_owners as N

COPIES_MAX = 32         # the same number stored twice; lower it when one is removed, never raise it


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
