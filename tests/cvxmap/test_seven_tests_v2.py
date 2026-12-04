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
