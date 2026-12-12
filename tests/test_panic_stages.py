"""Panic stage ladder (scripts/panic_stages.py + scripts/risk_page_panic.py) - 2026-12-11. Pure functions, no network."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import panic_stages as ps  # noqa: E402
import risk_page_panic as rpp  # noqa: E402


def _panel(n=420, at=330):
    """Calm, then near-term correlation jumps (Spreading), 3-month catches up (Broad), then everything eases (Fading)."""
    ds, d = [], date(2024, 1, 2)
    while len(ds) < n:
        if d.weekday() < 5:
            ds.append(d.isoformat())
        d += timedelta(days=1)
    X = {k: [] for k in ("COR1M", "COR3M", "VIXEQ", "VIX", "SPX")}
    spx = 5000.0
    for i in range(n):
        k = i - at
        if k < 0:
            c1, c3, vix = 10.0, 12.0, 14.0
        elif k < 6:          # spreading: 1M jumps over 3M
            c1, c3, vix = 10 + 5 * (k + 1), 12.0 + 0.2 * k, 14 + 3 * (k + 1)
        elif k < 15:         # broad: 3M catches up
            c1, c3, vix = 40.0, 13 + 2 * (k - 5), 32.0
        else:                # fading
            c1, c3, vix = max(14.0, 40 - 3 * (k - 14)), 31.0 - 0.3 * (k - 14), max(15.0, 32 - 1.5 * (k - 14))
        spx *= 0.99 if 0 <= k < 12 else 1.002
        X["COR1M"].append(c1)
        X["COR3M"].append(c3)
        X["VIX"].append(vix)
        X["VIXEQ"].append(34.0 + (6 if 0 <= k < 20 else 0))
        X["SPX"].append(spx)
    return ds, X


def test_sequence_runs_in_order():
    ds, X = _panel()
    lab, _ = ps.label(X)
    seen = []
    for s in lab[330:]:
        if not seen or seen[-1] != s:
            seen.append(s)
    i3 = seen.index(3)
    assert seen[i3:i3 + 3] == [3, 4, 5]
    assert set(lab[:300]) <= {1, 2}


def test_build_shape_and_watch_lists():
    ds, X = _panel()
    o = ps.build(ds, X)
    assert o["stage"] in ps.NAMES and o["name"] == ps.NAMES[o["stage"]]
    assert len(o["band"]["date"]) == ps.BAND == len(o["band"]["stage"]) == len(o["band"]["spx"])
    assert len(o["worse"]) == 5 and len(o["better"]) == 4
    assert all({"text", "on", "now", "need"} <= set(r) for r in o["worse"] + o["better"])
    assert o["days_in"] >= 1 and 0 <= o["held"] <= o["days_in"]


def test_fading_held_counter():
    ds, X = _panel()
    o = ps.build(ds, X)
    if o["stage"] == 5:
        assert o["held"] == o["days_in"]
        assert o["better"][-1]["on"] == (o["held"] >= ps.HOLD)


def test_short_history_returns_empty():
    ds, X = _panel(n=200, at=150)
    assert ps.build(ds, X) == {}


def test_risk_page_box_renders():
    ds, X = _panel()
    p = ps.build(ds, X)
    import json
    p = json.loads(json.dumps(p))          # keys become strings, as in fusetab.json
    h = rpp.panic_box({"fuse": {"panic": p}})
    assert h.count('class="stp') == 5 and "NOW" in h and "Signs it is easing" in h and "<svg" in h
    assert rpp.panic_box({"fuse": {}}) == ""
