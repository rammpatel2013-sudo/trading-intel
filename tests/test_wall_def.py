"""ONE wall definition (greeks/wall_def.py) - every feed must agree on the same book (2026-12-11 audit).

The SPX case: 7000 held on BOTH the call and the put at one expiry (box financing, 437k C / 471k P) used to win
both walls (call wall = put wall = 7000 with spot 7,044). Fixed: matched OI out, call >= spot, put <= spot.
"""
from datetime import date

import pandas as pd

from trading_intel.focus.card import walls as focus_walls
from trading_intel.greeks import wall_def
from trading_intel.greeks.skew_walls import _prep, gamma_walls
from trading_intel.greeks.walls import compute_walls

DAY = date(2026, 12, 10)
EXP = date(2026, 12, 18)
FAR = date(2027, 3, 19)
SPOT = 7044.38

# (expiry, strike, cp, oi, gxoi)
BOOK = [
    (EXP, 7000, "C", 437126, 500.0), (EXP, 7000, "P", 471608, 600.0),   # box: matched 437,126 each side
    (EXP, 7100, "C", 50000, 150.0), (EXP, 6900, "P", 40000, 120.0),
    (EXP, 7300, "C", 30000, 100.0),
    (FAR, 7500, "C", 90000, 400.0), (FAR, 6500, "P", 80000, 380.0),     # long-dated piles
]


def _raw(book=BOOK):
    return [wall_def.Raw(e, k, cp, g, oi) for e, k, cp, oi, g in book]


def test_boxed_strike_does_not_win_either_wall():
    res = wall_def.walls_from_rows(_raw(), spot=SPOT)
    assert res["call_wall"] != res["put_wall"]
    assert res["call_wall"] >= SPOT and res["put_wall"] <= SPOT
    assert res["matched_oi_removed"] == 2 * 437126


def test_without_the_rules_the_old_bug_comes_back():
    res = wall_def.walls_from_rows(_raw(), spot=None, drop_matched=False)
    assert res["call_wall"] == 7500 or res["call_wall"] == 7000  # raw max, wherever it sits
    legacy = wall_def.walls_from_rows(_raw()[:2], spot=None, drop_matched=False)
    assert legacy["call_wall"] == legacy["put_wall"] == 7000     # the bug the audit found


def test_dte_window_changes_the_wall():
    near = wall_def.filter_dte(_raw(), DAY, 30)
    far = wall_def.filter_dte(_raw(), DAY, 120)
    assert wall_def.walls_from_rows(near, spot=SPOT)["call_wall"] == 7100
    assert wall_def.walls_from_rows(far, spot=SPOT)["call_wall"] == 7500   # 7500 gamma beats 7100 in 120 days
    assert wall_def.filter_dte(_raw(), DAY, 3) == []


def _frame():
    return pd.DataFrame([
        {"strike": k, "opt_kind": "call" if cp == "C" else "put", "gxoi": g, "oi": oi, "expiry": e,
         "cp": cp, "expiration": e, "iv": 0.2, "delta": 0.5}
        for e, k, cp, oi, g in BOOK
    ])


def test_every_feed_agrees_on_the_same_book():
    want = wall_def.walls_from_rows(wall_def.filter_dte(_raw(), DAY, 60), spot=SPOT)
    cw, pw = want["call_wall"], want["put_wall"]
    df = _frame()
    cw2 = compute_walls(df, spot=SPOT, dte_max=60, as_of=DAY)
    assert (cw2["call_wall"], cw2["put_wall"]) == (cw, pw)
    f = focus_walls(df, SPOT, 60, DAY)
    assert (f["call_wall"], f["put_wall"]) == (cw, pw)
    sk = gamma_walls(_prep(df, DAY), 60, SPOT)
    assert sk == (cw, pw)


def test_compute_walls_old_frames_still_work():
    df = _frame().drop(columns=["oi", "expiry", "expiration"])
    out = compute_walls(df)
    assert out["matched_removed"] is False and out["call_wall"] is not None
