"""volpace (2026-12-04): projected day volume as % of normal for the cockpit banner."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "cvxmap"))

import volpace as vp  # noqa: E402


def test_share_curve_and_projection():
    flat = vp.cumulative({m: 10 for m in range(vp.MINUTES)})        # 3,900 a day, even through the day
    curve = vp.share_curve([flat, [x * 2 for x in flat]])
    assert abs(curve[194] - 0.5) < 1e-9 and curve[-1] == 1.0
    r = vp.read(975.0, 194, curve, 3900.0)                           # half the day done, half the normal so far
    assert r["proj"] == 1950 and r["pct"] == 50.0 and r["level"] == "a"
    assert vp.read(5.0, 0, curve, 3900.0)["proj"] is None           # under 2% of a day: no projection yet


def test_levels_and_labels():
    assert [vp.level(x) for x in (120, 80, 79.9, 50, 49)] == ["g", "g", "a", "a", "r"]
    assert [vp.label(x) for x in (160, 100, 60, 30, None)] == ["BUSY DAY", "NORMAL", "QUIET", "LIGHT DAY", "NO READ YET"]


def test_es_history_needs_five_full_days_and_fills_missed_ticks():
    n = vp.MINUTES // vp.SLOT + 1
    day = [i * 1000.0 for i in range(n)]
    hist = {f"2026-12-0{i}": list(day) for i in range(1, 5)}
    assert vp.es_slots(hist, "2026-12-09")[0] == []                  # 4 days: still building
    gap = list(day)
    gap[10] = None
    hist["2026-12-05"] = gap
    hist["2026-12-06"] = list(day[:-1]) + [None]                     # half day / no close reading: left out
    curve, normal, used = vp.es_slots(hist, "2026-12-09")
    assert used == 5 and normal == day[-1] and curve[-1] == 1.0


class _Res:
    def __init__(self, row):
        self.row = row

    def one(self):
        return self.row


class _Conn:
    def __init__(self, row):
        self.row = row

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, *a, **k):
        return _Res(self.row)


class _Engine:
    def __init__(self, row):
        self.row = row

    def connect(self):
        return _Conn(self.row)


def test_tick_writes_banner_and_flags_a_stopped_capture(tmp_path, monkeypatch):
    monkeypatch.setattr(vp, "DATA", str(tmp_path))
    flat = vp.cumulative({m: 10 for m in range(vp.MINUTES)})
    monkeypatch.setattr(vp, "spx_normal", lambda e, d: (vp.share_curve([flat]), 3900.0, 12))
    eng = _Engine((600, datetime(2026, 12, 4, 10, 30)))
    reads = iter([5_000_000.0, 5_100_000.0])
    out = vp.tick(eng, datetime(2026, 12, 4, 9, 30, 10), es_reader=lambda d: next(reads))   # 09:30: ES base
    assert out["es"]["so_far"] == 0
    out = vp.tick(eng, datetime(2026, 12, 4, 10, 30, 5), es_reader=lambda d: next(reads))
    assert out["spx"]["pct"] == 100.0 and out["spx"]["level"] == "g"   # 600 by 10:30 = exactly a normal pace
    assert out["es"]["so_far"] == 100_000 and "building" in out["es"]["note"]
    assert not out["capture"]["stopped"]
    saved = json.loads((tmp_path / "volpace.json").read_text(encoding="utf-8"))
    assert saved["asof"] == "10:30" and len(saved["trail"]) == 2
    eng2 = _Engine((600, datetime(2026, 12, 4, 10, 30)))
    out = vp.tick(eng2, datetime(2026, 12, 4, 10, 45), es_reader=lambda d: None)
    assert out["capture"]["stopped"] and out["label"] == "TAPE CAPTURE STOPPED" and out["level"] == "r"
    assert out["es"]["level"] == "n"


def test_due_every_five_minutes_and_after_the_close():
    assert vp.due(datetime(2026, 12, 4, 9, 30), None)
    assert not vp.due(datetime(2026, 12, 4, 9, 31), None)
    assert not vp.due(datetime(2026, 12, 4, 9, 35), "2026-12-04 09:35")
    assert vp.due(datetime(2026, 12, 4, 16, 2), None)
    assert not vp.due(datetime(2026, 12, 4, 16, 10), None)
    assert vp.due(datetime(2026, 12, 24, 13, 1), None)                   # half day closes at 13:00
    assert not vp.due(datetime(2026, 12, 4, 9, 25), None)


def test_half_day_projects_to_the_early_close():
    flat = vp.cumulative({m: 10 for m in range(vp.MINUTES)})
    curve = vp.share_curve([flat])
    full = vp.read(1800.0, 179, curve, 3900.0)                       # 12:30, normal pace
    half = vp.read(1800.0, 179, curve, 3900.0, close_step=209)       # same pace, closes 13:00
    assert full["pct"] == 100.0 and round(half["pct"]) == 54 and half["level"] == "a"
