"""Option levels (trading_intel/auction/levels.py) - 2026-12-05."""

from datetime import date

from trading_intel.auction import levels as lv
from tests.auction.fakes import chain

ASOF = date(2026, 12, 3)


def test_read_has_every_level_near_spot():
    r = lv.read(chain(ASOF, 7406.0), 7406.0, ASOF)
    assert set(r["flips"]) == {"book", "0DTE", "0-2DTE"}
    assert all(abs(v - 7406) < 0.06 * 7406 for v in r["flips"].values() if v)
    assert r["front"] == "2026-12-04"                  # the as-of day's own expiry has settled
    assert 40 < r["sigma"] < 120                        # 15% IV over one session ~ 70 SPX points
    assert r["atm"]["straddle"] > 0 and r["max_pain"] is not None
    assert r["call_wall"] >= 7406 >= r["put_wall"]
    assert r["regime"] in ("long", "short", "at the flip")
    assert isinstance(r["net_bn"], float)


def test_settled_expiry_dropped_and_flip_crosses_zero():
    rows = chain(ASOF, 7406.0)
    rows.append({**rows[0], "expiry": ASOF})            # junk same-day row must never be priced
    alive = lv.live(rows, ASOF)
    assert all(r["expiry"] > ASOF for r in alive)
    f = lv.flip(lv.scope(alive, ASOF, "book"), 7406.0, ASOF)
    if f is not None:
        import numpy as np

        ys = lv.net_at(lv.scope(alive, ASOF, "book"), np.array([f - 20, f + 20]), ASOF)
        assert (ys[0] < 0) != (ys[1] < 0)


def test_max_pain_simple_case():
    e = date(2026, 12, 4)
    rows = [{"expiry": e, "strike": 100.0, "cp": "C", "oi": 10}, {"expiry": e, "strike": 110.0, "cp": "P", "oi": 10},
            {"expiry": e, "strike": 105.0, "cp": "C", "oi": 0}]
    assert lv.max_pain(rows) == 100.0          # all three tie at 100 contracts x points; first strike wins


def test_term_has_forward_and_risk_reversal():
    t = lv.term(chain(ASOF, 7406.0), 7406.0, ASOF)
    assert t[0]["dte"] == 1 and t[0]["atm"] > 0
    assert any(x["fwd"] for x in t[1:])
    assert all(x["rr25"] is None or x["rr25"] < 0 for x in t)   # put skew in the fake smile
