"""Exposure snapshot if / then (2026-12-22): levels, flow, what became of the last call - pure, no browser, no database."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))

import exposure_snap_plan as P  # noqa: E402

# the day plan's own answer for 2026-12-22 14:00
PLAN = {"found": True, "regime": "pos", "rails": [7274, 7351], "rails15": [7255, 7370],
        "roles": {"lid": {"lo": 7320.0, "hi": 7320.0}, "anchor": {"lo": 7320.0, "hi": 7320.0},
                  "gate": {"lo": 7299, "hi": 7299}, "big": {"lo": 7300.0, "hi": 7300.0}}}


def test_two_lines_from_the_plan_levels():
    c = P.calls(PLAN, 7313.3)
    assert (c["up"]["level"], c["up"]["target"], c["up"]["target_role"]) == (7320, 7351, "top")
    assert (c["down"]["level"], c["down"]["target"], c["down"]["roles"]) == (7299, 7274, ["gate"])
    assert P.call_words(c["up"], True)[0] == "IF 7,320 breaks (lid) → THEN 7,351 (top of today's range)"
    assert "speed moves up" in c["down"]["why"]


def test_levels_on_top_of_each_other_become_one_and_a_zone_breaks_at_its_far_edge():
    p = dict(PLAN, regime="neg", roles={"gate": {"lo": 7303, "hi": 7303}, "lid": {"lo": 7305.0, "hi": 7310.0}})
    c = P.calls(p, 7290.0)
    assert c["up"]["level"] == 7310 and c["up"]["roles"] == ["gate", "lid"] and "slow moves down" in c["up"]["why"]
    assert c["down"]["roles"] == ["bottom"] and c["down"]["target"] == 7255        # nothing mapped below: the range


def test_no_plan_and_price_outside_every_level():
    assert P.calls({"found": False}, 7300.0) == {"up": None, "down": None}
    c = P.calls(PLAN, 7400.0)
    assert c["up"] is None and c["down"]["level"] == 7320


def _ln(t, x, cvb, cvs, pvb, pvs, k=(100.0, 101.0)):
    n = len(k)
    return {"t": t, "x": x, "k": list(k), "cvb": [cvb] * n, "cvs": [cvs] * n, "pvb": [pvb] * n, "pvs": [pvs] * n,
            "cd": [0.5] * n, "pd": [-0.5] * n}


def test_flow_counts_only_the_window_and_wants_a_second_index():
    up = [_ln("13:29", 100, 0, 9e5, 0, 0), _ln("13:30", 100, 0, 9e5, 0, 0), _ln("14:00", 100, 2000, 9e5, 100, 1500)]
    flat = [_ln("13:30", 100, 0, 0, 0, 0), _ln("14:00", 100, 1000, 1000, 1000, 1000)]
    f = P.flow({"SPX": up, "SPY": up, "QQQ": flat}, "13:30", "14:00")
    assert (f["side"], f["n"], f["of"]) == ("up", 2, 3)
    assert P.flow_words(f) == "Flow (last 30 min): calls bought, puts sold = leans UP, 2 of 3 indexes agree."
    assert P.flow_tag(f, "up") == "flow with it" and P.flow_tag(f, "down") == "flow against it"
    alone = P.flow({"SPX": up, "SPY": flat, "QQQ": flat}, "13:30", "14:00")
    assert "only on SPX" in P.flow_words(alone) and P.flow_tag(alone, "up") == ""
    assert P.flow({"SPX": flat}, "13:30", "14:00")["side"] == "even"
    assert P.flow({}, "13:30", "14:00")["side"] == "none"


def test_flow_skips_a_strike_that_just_joined_the_window():
    a = _ln("13:30", 100, 0, 0, 0, 0)
    b = _ln("14:00", 100, 1000, 1000, 1000, 1000, k=(100.0, 101.0, 102.0))
    b["cvb"][2] = 5e6
    assert P.flow_one([a, b], "13:30", "14:00")["lean"] == pytest.approx(0)


def _px(*xs):
    return [{"t": "14:%02d" % (i + 1), "x": x} for i, x in enumerate(xs)]


def test_follow_up_states():
    prev = {"up": {"level": 7320, "target": 7351, "eq": {"SPX": 7320, "SPY": 729.0, "QQQ": 669.0}}, "down": None}
    go = lambda spx, spy, qqq: P.follow_up(prev, {"SPX": _px(*spx), "SPY": _px(*spy), "QQQ": _px(*qqq)}, "14:00", "14:30")  # noqa: E731
    r = go((7318, 7322, 7323), (728, 730, 730), (668, 668, 668))
    assert r["up"]["state"] == "broke" and r["up"]["n"] == 2 and "down" not in r
    assert "SPX ✓ SPY ✓ QQQ ✗: 2 of 3, not confirmed" in P.follow_words("14:00", r)
    r = go((7322, 7352, 7340), (730, 731, 731), (670, 670, 670))
    assert "all 3, it counts), reached 7,351" in P.follow_words("14:00", r)
    flat = ((728, 728), (668, 668))
    assert go((7322, 7315), *flat)["up"]["state"] == "came back"
    assert go((7318, 7310), *flat)["up"]["state"] == "held"
    assert go((7305, 7310), *flat)["up"]["state"] == "not tested"
    assert P.follow_words("", {}) == "Last call: first post of the day."
