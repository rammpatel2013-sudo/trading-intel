"""Seven tests v2 (2026-12-03): projected-line levels, old-fly -$300/+$600 exit, $1.20/contract/side costs."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("cvx_replay_v2t", ROOT / "scripts" / "cvx_replay.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cvx_replay_v2t"] = mod
    spec.loader.exec_module(mod)
    return mod


def _day(cr):
    F, Q = {}, {}
    for m in range(570, 961):
        t = cr.hh(m)
        F[t] = {"x": 6000.0, "k": [6000.0], "cm": [10.0], "pm": [10.0]}
        atm = 15.0 if m < 600 else 10.0
        Q[t] = {"6000": (atm, atm + 0.2, atm, atm + 0.2), "6025": (5.0, 5.0, 0.1, 0.2), "5975": (0.1, 0.2, 5.0, 5.0)}
    return F, Q


def test_old_fly_v2_take_profit_and_fees():
    cr = _load()
    F, Q = _day(cr)
    proj = {571: {"gz": [6001.0], "vz": [], "gpk": None}}
    out = cr.seven_tests([], Q, F, "vol", proj=proj, v2=True)
    t7 = [t for t in out["trades"] if t["test"] == "7 Old fly" and "pl" in t]
    assert t7, out["trades"]
    first = t7[0]
    assert first["why"] == "take +$600"
    assert first["fees"] == round(2 * cr.V2_COST * 4, 2)
    assert first["pl"] == round((first["close"] - first["open"]) * 100 - first["fees"], 0)
    assert out["version"] == 2


def test_v2_no_projected_line_no_trade():
    cr = _load()
    F, Q = _day(cr)
    out = cr.seven_tests([], Q, F, "vol", proj={}, v2=True)
    assert out["total"]["n"] == 0


def test_proj_levels_reads_steps():
    cr = _load()
    pl = cr.proj_levels({"09:31": {"vol": {"gz": [1.0], "vz": [2.0, 3.0], "gpk": 4.0}}, "09:35": {"vol": None}}, "vol")
    assert pl == {571: {"gz": [1.0], "vz": [2.0, 3.0], "gpk": 4.0}}


def test_v2_variants_fly_at_spot_and_spread_filter():
    """2026-12-05: 2s = test-2 fly centred on spot; F = tests 1-4 kept only when the magnet spread <= 40."""
    cr = _load()
    F, Q = _day(cr)
    for t in list(Q):
        Q[t].update({"6050": (0.5, 0.6, 30.0, 30.5), "5950": (30.0, 30.5, 0.5, 0.6)})
    proj = {600: {"gz": [6000.0], "vz": [], "gpk": None}}
    near = cr.seven_tests([], Q, F, "vol", proj=proj, v2=True, spread={600: 12.0})
    names = [s["test"] for s in near["summary"]]
    assert names[-2:] == cr.V2_EXTRA
    s = {x["test"]: x for x in near["summary"]}
    assert s["2s Fly @ spot"]["n"] == s["2 Fly @ gamma zero"]["n"] >= 1
    kept = sum(s[n]["n"] for n in cr.TEST_NAMES[:4])
    assert s["F Flies 1-4, spread <= 40"]["n"] == kept
    assert near["total"]["n"] == sum(s[n]["n"] for n in cr.TEST_NAMES)      # variants never in the total
    wide = cr.seven_tests([], Q, F, "vol", proj=proj, v2=True, spread={600: 55.0})
    assert {x["test"]: x for x in wide["summary"]}["F Flies 1-4, spread <= 40"]["n"] == 0
    v1 = cr.seven_tests([], Q, F, "vol", proj=proj, v2=False)
    assert [x["test"] for x in v1["summary"]] == cr.TEST_NAMES
    html = cr.tests_table({x["test"]: (x["n"], x["risk"], x["pl"]) for x in near["summary"]})
    assert "variant: 2s Fly @ spot" in html


def test_magnet_spread_three_indexes():
    cr = _load()
    flow, oi = {}, {}
    for s, S, step in (("SPX", 6000.0, 5.0), ("SPY", 600.0, 1.0), ("QQQ", 500.0, 1.0)):
        ks = [S - step, S, S + step]
        flow[s] = {"12:00": {"x": S, "k": ks, "ci": [0.2] * 3, "pi": [0.2] * 3, "cv": [0, 0, 0], "pv": [0, 0, 0]}}
        oi[s] = {"oi": {"%.1f" % ks[0]: [100, 0], "%.1f" % ks[1]: [5000, 0], "%.1f" % ks[2]: [100, 0]}}
    oi["QQQ"]["oi"]["%.1f" % 501.0] = [99999, 0]          # QQQ magnet one strike up = +12 SPX pts
    out = cr.magnet_spread(flow, oi, [720])
    assert out[720] == 12.0
    del flow["SPY"]
    assert cr.magnet_spread(flow, oi, [720])[720] is None
