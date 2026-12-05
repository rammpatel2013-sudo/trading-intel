"""tape_sign (2026-12-05): same answers as the test ladder's copy; leg vs pkg nets on a known package."""

from __future__ import annotations

import importlib.util
from datetime import date, datetime
from pathlib import Path

from trading_intel.positions import tape_sign as T

ROOT = Path(__file__).resolve().parents[2]
EXP = date(2026, 12, 18)
EK = ("PM", EXP)


def _ladder():
    spec = importlib.util.spec_from_file_location("ladder_feed", ROOT / "scripts/cvxmap/test_cockpit/ladder_feed.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _p(k, cp, size, ql, side="", leg=True, ms=0, fin=False):
    return {"key": ("PM", EXP, float(k), cp), "expiry_key": EK, "strike": float(k), "cp": cp,
            "ts": datetime(2026, 12, 4, 10, 0, 0, ms), "size": size, "quote_loc": ql, "side": side,
            "spread_leg": leg, "is_financing": fin}


# a put vertical BOUGHT for a debit: buy 6800P at the ask, sell 6700P at the bid (same ms)
VERT = [_p(6800, "P", 100, "at_ask", "buy"), _p(6700, "P", 100, "at_bid", "sell")]
# a fly whose wings print at mid: the leg rule loses the wings, the package rule keeps all three
FLY = [_p(7000, "C", 50, "mid", ms=5000), _p(7050, "C", 100, "at_bid", "sell", ms=5000),
       _p(7100, "C", 50, "mid", ms=5000)]


def test_same_logic_as_the_ladder_copy():
    lf = _ladder()
    for name in ("single_side", "leg_side"):
        for p in VERT + FLY:
            assert getattr(T, name)(p) == getattr(lf, name)(p)
    for legs in (VERT, FLY, VERT + FLY):
        assert T.packages(legs) == lf.packages(legs)


def test_leg_rule_signs_each_print():
    n = T.nets(VERT + FLY, "leg")
    assert n == {("PM", EXP, 6800.0, "P"): 100, ("PM", EXP, 6700.0, "P"): -100, ("PM", EXP, 7050.0, "C"): -100}


def test_pkg_rule_one_side_per_package():
    n = T.nets(VERT + FLY, "pkg")
    assert n[("PM", EXP, 6800.0, "P")] == 100 and n[("PM", EXP, 6700.0, "P")] == -100
    # fly: body sold at the bid -> package bought (long wings, short body)
    assert n[("PM", EXP, 7000.0, "C")] == 50 and n[("PM", EXP, 7050.0, "C")] == -100
    assert n[("PM", EXP, 7100.0, "C")] == 50


def test_singles_and_financing():
    ps = [_p(7000, "C", 10, "at_ask", leg=False), _p(7000, "C", 4, "at_bid", leg=False),
          _p(7000, "C", 99, "at_ask", leg=False, fin=True)]
    for rule in ("leg", "pkg"):
        assert T.nets(ps, rule) == {("PM", EXP, 7000.0, "C"): 6}
