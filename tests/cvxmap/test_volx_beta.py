# ruff: noqa: N812  (house style: short module aliases, as in test_volx.py)
"""Live intraday VIX beta (scripts/cvxmap/vbeta.py, 2026-11-22 monday1 #6) - the slopes, the guards, and that the
volx snapshot carries the block."""

import datetime
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "cvxmap"))
import vbeta as B  # noqa: E402
import volx as X  # noqa: E402


def _intra(n=90, spx_step=-0.01, vix_beta=7.0, vvix_beta=4.0):
    """n minutes; SPX falls spx_step % a minute (from its open), VIX/VVIX move beta x that (sign: down -> up)."""
    t, spx, vix, vvix = [], [], [], []
    for i in range(n):
        t.append(f"{9 + (30 + i) // 60:02d}:{(30 + i) % 60:02d}")
        p = spx_step * i
        spx.append(7000 * (1 + p / 100))
        vix.append(16 * (1 - vix_beta * p / 100))
        vvix.append(90 * (1 - vvix_beta * p / 100))
    return {"t": t, "SPX": spx, "VIX": vix, "VVIX": vvix}


def test_vvix_is_quoted_every_minute():
    assert "VVIX" in X.IDX and "VVIX" in X.INTRA and "VVIX" not in X.B_IDX


def test_window_slope_recovers_the_beta():
    b = B.vix_beta(_intra(vix_beta=7.0, vvix_beta=4.0), {})
    assert b["win"]["VIX"]["30"]["beta"] == pytest.approx(7.0, abs=0.05)
    assert b["win"]["VVIX"]["60"]["beta"] == pytest.approx(4.0, abs=0.05)
    assert b["win"]["VIX"]["30"]["level"] == "normal"
    assert b["roll30"]["VIX"][-1] == pytest.approx(7.0, abs=0.05)
    assert b["spx"][0] == 0 and b["vix"][-1] > 0 and len(b["t"]) == 90


def test_hot_and_extreme_levels():
    assert (
        B.vix_beta(_intra(vix_beta=15.0), {})["win"]["VIX"]["30"]["level"] == "hot"
    )  # 2.2x normal
    b = B.vix_beta(_intra(vix_beta=50.0), {})  # the 10/16 shape
    assert b["win"]["VIX"]["30"]["level"] == "extreme" and b["peak30"]["beta"] == pytest.approx(
        50, abs=0.5
    )


def test_spot_up_vol_up():
    b = B.vix_beta(_intra(spx_step=0.01, vix_beta=-20.0), {})  # SPX up, VIX up
    assert b["spot_up_vol_up"] is True
    assert b["win"]["VIX"]["30"]["level"] == "same way"


def test_tiny_spx_move_shows_no_beta():
    b = B.vix_beta(_intra(spx_step=0.001), {})  # SPX range ~0.03% in 30 min
    assert b["win"]["VIX"]["30"]["beta"] is None and b["win"]["VIX"]["30"]["level"] == "quiet"


def test_day_beta_vs_prior_close_and_gaps():
    q = {
        "SPX": {"v": 6930.0, "prev": 7000.0},
        "VIX": {"v": 17.6, "prev": 16.0},
        "VVIX": {"v": 90.0, "prev": 90.0},
    }
    it = _intra()
    it["VIX"][5] = None  # a missed minute does not break it
    b = B.vix_beta(it, q)
    assert b["now"]["VIX"]["beta"] == pytest.approx(10.0, abs=0.1)  # +10% VIX on -1% SPX
    assert b["now"]["VIX"]["level"] == "firm"
    assert b["now"]["VVIX"]["beta"] == 0.0
    assert (
        B.vix_beta({"t": []}, q) is None and B.vix_beta({"t": ["09:30"], "SPX": [None]}, q) is None
    )


def test_normal_beta_from_history():
    d0 = datetime.date(2025, 1, 1)
    spx, vix, s, v = [], [], 7000.0, 16.0
    for i in range(300):
        r = 0.5 if i % 2 else -0.5
        s *= 1 + r / 100
        v *= 1 - 6.0 * r / 100
        d = d0 + datetime.timedelta(days=i)
        spx.append((d, s))
        vix.append((d, v))
    assert B.normal_beta({"SPX": spx, "VIX": vix}, "VIX") == pytest.approx(6.0, abs=0.05)
    assert (
        B.normal_beta({"SPX": spx[:20], "VIX": vix[:20]}, "VIX") is None
    )  # too short -> fixed 6.8 used
    b = B.vix_beta(_intra(), {}, {"SPX": spx, "VIX": vix})
    assert b["normal"]["VIX"]["src"] == "last 250 closes" and b["normal"]["VVIX"]["v"] == 3.9


def test_snapshot_carries_vbeta(tmp_path):
    v = X.VolX(str(tmp_path), lambda: datetime.datetime(2026, 11, 23, 11, 0))
    v.intra = _intra()
    snap = v.snapshot(datetime.datetime(2026, 11, 23, 11, 0))
    assert snap["vbeta"]["win"]["VIX"]["30"]["beta"] == pytest.approx(7.0, abs=0.05)
    v.intra = {"t": ["09:30"], "SPX": ["bad"]}
    assert (
        v.snapshot(datetime.datetime(2026, 11, 23, 11, 0))["vbeta"] is None
    )  # never stops the poller
