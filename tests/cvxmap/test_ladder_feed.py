"""TEST LAD strike ladder feed (2026-12-03, rule lad-v2): pure-logic checks on constructed prints."""
import datetime
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_P = os.path.join(HERE, "..", "..", "scripts", "cvxmap", "test_cockpit", "ladder_feed.py")
_spec = importlib.util.spec_from_file_location("ladder_feed", _P)
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

DAY = datetime.date(2026, 12, 3)


def P(h, m, s, ms, k, cp, size, loc, side="", leg=False, fin=False):
    return {"ts": datetime.datetime(2026, 12, 3, h, m, s, ms * 1000), "strike": k, "cp": cp, "size": size,
            "quote_loc": loc, "side": side, "spread_leg": leg, "is_financing": fin}


def test_single_side_rule():
    assert L.single_side({"quote_loc": "at_ask"}) == 1
    assert L.single_side({"quote_loc": "in_hi"}) == 1
    assert L.single_side({"quote_loc": "at_bid"}) == -1
    assert L.single_side({"quote_loc": "in_lo"}) == -1
    assert L.single_side({"quote_loc": "mid"}) == 0
    assert L.single_side({"quote_loc": "at_ask", "spread_leg": True}) == 0
    assert L.single_side({"quote_loc": "at_ask", "is_financing": True}) == 0


def test_classify_shapes():
    c = L.classify
    assert c({(7400.0, "C"): 10, (7410.0, "C"): 10})[0] == "vertical"
    assert c({(7400.0, "C"): 10, (7410.0, "C"): 20})[0] == "ratio"
    assert c({(7400.0, "C"): 10, (7410.0, "C"): 7}) is None
    assert c({(7390.0, "P"): 5, (7400.0, "P"): 10, (7420.0, "P"): 5})[0] == "fly"      # broken wing still a fly
    assert c({(7390.0, "C"): 5, (7400.0, "C"): 5, (7410.0, "C"): 5, (7420.0, "C"): 5})[0] == "condor"
    assert c({(7380.0, "P"): 3, (7390.0, "P"): 3, (7410.0, "C"): 3, (7420.0, "C"): 3})[0] == "iron_condor"
    assert c({(7380.0, "P"): 3, (7400.0, "P"): 3, (7400.0, "C"): 3, (7420.0, "C"): 3})[0] == "iron_fly"
    # call vertical: the dear leg is the LOWER strike; put vertical: the HIGHER strike
    assert c({(7400.0, "C"): 1, (7410.0, "C"): 1})[1] == {(7400.0, "C"): 1, (7410.0, "C"): -1}
    assert c({(7400.0, "P"): 1, (7410.0, "P"): 1})[1] == {(7410.0, "P"): 1, (7400.0, "P"): -1}


def test_credit_call_spread_sold_makes_dealer_long_the_short_strike():
    # customer sells the 7430/7435 call spread: dear leg (7430) at the bid, cheap leg (7435) at the ask
    pr = [P(10, 0, 0, 1, 7430.0, "C", 20, "in_lo", "sell", leg=True), P(10, 0, 0, 1, 7435.0, "C", 20, "in_hi", "buy", leg=True)]
    pk, stats = L.packages(pr)
    assert len(pk) == 1 and pk[0][1] == "vertical"
    assert pk[0][2] == {(7430.0, "C"): -20, (7435.0, "C"): 20}          # customer short 7430, long 7435
    T, C, Pp = L.frames(L.events(pr)[0], DAY, 10 * 60 + 5, [7430.0, 7435.0])
    assert C[-1] == [20, -20]                                            # dealer long 7430, short 7435 (v2 signs each leg by its own quote: same answer here)


def test_v2_counts_spread_legs_by_their_own_quote_and_skips_financing_and_mid():
    pr = [P(10, 0, 0, 1, 7430.0, "C", 20, "in_lo", "sell", leg=True), P(10, 0, 0, 2, 7435.0, "C", 5, "at_ask", "buy", leg=True),
          P(10, 0, 0, 3, 7440.0, "C", 9, "mid", "buy", leg=True), P(10, 0, 0, 4, 7445.0, "C", 9, "at_ask", "buy", leg=True)]
    pr[3]["is_financing"] = True
    ev, st = L.events(pr)
    assert [e[1] for e in ev] == [{(7430.0, "C"): -20}, {(7435.0, "C"): 5}] and st["spread_legs"] == 25


def test_fly_bought_and_undecided():
    fly = [P(11, 0, 0, 5, 7390.0, "P", 2, "in_hi", "buy", leg=True), P(11, 0, 0, 5, 7400.0, "P", 4, "in_lo", "sell", leg=True),
           P(11, 0, 0, 5, 7410.0, "P", 2, "in_hi", "buy", leg=True)]
    pk, _ = L.packages(fly)
    assert pk[0][1] == "fly" and pk[0][2] == {(7390.0, "P"): 2, (7400.0, "P"): -4, (7410.0, "P"): 2}
    mid = [P(11, 1, 0, 5, 7400.0, "C", 5, "mid", leg=True), P(11, 1, 0, 5, 7405.0, "C", 5, "mid", leg=True)]
    pk2, st2 = L.packages(mid)
    assert pk2 == [] and st2["undecided"] == 10


def test_busy_second_is_split():
    # two verticals printed in the same second but different milliseconds and mixed: same-second pass groups them
    pr = [P(12, 0, 1, 100, 7400.0, "C", 10, "in_lo", "sell", leg=True), P(12, 0, 1, 300, 7405.0, "C", 10, "in_hi", "buy", leg=True),
          P(12, 0, 1, 500, 7350.0, "P", 4, "in_lo", "sell", leg=True), P(12, 0, 1, 700, 7345.0, "P", 4, "in_hi", "buy", leg=True)]
    pk, _ = L.packages(pr)
    got = sorted((nm, tuple(sorted(pos.items()))) for _, nm, pos in pk)
    assert len(got) == 2 and all(nm == "vertical" for nm, _ in got)


def test_build_shape_and_open():
    pr = [P(9, 31, 0, 0, 7400.0, "C", 7, "at_ask"), P(9, 40, 0, 0, 7400.0, "P", 3, "at_bid")]
    out = L.build(DAY, 9 * 60 + 41, 7401.0, {DAY: pr}, {DAY: {(7400.0, "C"): 100.0}})
    assert out["rule"] == "lad-v2" and out["k"] == [7400.0] and out["t"][0] == "09:30" and out["t"][-1] == "09:41"
    b = out["books"][0]
    assert b["c"][-1] == [-7] and b["p"][-1] == [3] and b["open_c"] == [-100] and b["c"][0] == [0]
