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


def test_official_keeps_matched_oi_and_the_matched_view_sits_beside_it():
    # 2026-12-12 (plan v4 D7): official = raw OI (2026-12-21: no volume); the 12/11 matched-OI rule is the side view.
    res = wall_def.walls_from_rows(wall_def.filter_dte(_raw(), DAY, 60), spot=SPOT)
    assert res["call_wall"] != res["put_wall"]
    assert res["call_wall"] >= SPOT and res["put_wall"] <= SPOT       # spot-side rule still on
    assert res["put_wall"] == 7000 and res["matched_oi_removed"] == 0 # 7000 P pile counts now
    mv = res["matched_view"]
    assert mv["put_wall"] == 6900 and mv["matched_oi_removed"] == 2 * 437126
    assert res["basis"] == "raw open interest"


def test_volume_moves_only_the_live_0dte_wall():
    """2026-12-21 (Mithil): walls follow OI; today's volume counts only when the 0DTE caller asks for it."""
    raw = [wall_def.Raw(EXP, 7100, "C", 100.0, 10000), wall_def.Raw(EXP, 7200, "C", 90.0, 10000, volume=3000),
           wall_def.Raw(EXP, 7300, "C", 0.0, 0, volume=5000, gamma=0.02)]
    assert wall_def.walls_from_rows(raw, spot=SPOT)["call_wall"] == 7100
    assert wall_def.walls_from_rows(raw, spot=SPOT, basis="vol")["call_wall"] == 7300
    res = wall_def.walls_from_rows(raw, spot=SPOT, basis="oiv")
    assert res["call_wall"] == 7200                                   # 90 x 13k/10k = 117 beats 100
    assert {r["strike"]: r["gxoi"] for r in res["call_top_strikes"]}[7300] == 100.0   # no OI: own gamma x volume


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


def test_the_put_wall_is_always_below_the_call_wall():
    """Mithil 2026-12-23. Price exactly on 100 and both sides biggest there: more gamma keeps it, the other side moves on."""
    def raw(call100, put100):
        return [wall_def.Raw(DAY, 100, "C", call100, 10), wall_def.Raw(DAY, 105, "C", 3.0, 10),
                wall_def.Raw(DAY, 100, "P", put100, 10), wall_def.Raw(DAY, 95, "P", 3.0, 10)]
    for c, p, want in ((9.0, 5.0, (100, 95)), (5.0, 9.0, (105, 100)), (9.0, 9.0, (100, 95))):
        w = wall_def.walls_from_rows(raw(c, p), spot=100.0)
        assert (w["call_wall"], w["put_wall"]) == want
    only = wall_def.walls_from_rows([wall_def.Raw(DAY, 100, "C", 9.0, 10), wall_def.Raw(DAY, 100, "P", 5.0, 10)], spot=100.0)
    assert (only["call_wall"], only["put_wall"]) == (100, None)              # no second strike: blank, not the same one twice
