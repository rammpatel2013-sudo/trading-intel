"""Skew tab tilt maths + nightly job (rule tilt-v0, 2026-11-25)."""
from __future__ import annotations

import json
import math
from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.market import skew_tilt as T
from trading_intel.memory.models import TiltEvent
from trading_intel.scheduler.jobs import skew_tilt as job


def _line(t, S, call_rich=0.0, sym="SPX", step=5.0, buys=0.0):
    ks = [S - 20 * step + i * step for i in range(41)]
    ks = [round(k / step) * step for k in ks]
    ci, pi = [], []
    for k in ks:
        m = (k - S) / S
        ci.append(0.20 - 0.5 * m + (call_rich if k > S else 0.0))     # put-side skew, calls flat-ish
        pi.append(0.20 - 0.5 * m)
    h, mi = divmod(t, 60)
    return {"t": f"{h:02d}:{mi:02d}", "s": sym, "x": S, "k": ks, "ci": ci, "pi": pi,
            "cvb": [buys] * 41, "pvb": [buys] * 41}


def test_tilt_point_signs():
    p = T.tilt_point(_line(600, 7200.0), 5.0)
    assert p and p["tp"] < 0 < p["atm"]                     # puts richer than ATM -> negative put tilt (gexbot sign)
    q = T.tilt_point(_line(600, 7200.0, call_rich=0.02), 5.0)
    assert q["tc"] > p["tc"]                                # richer calls -> call tilt up
    assert T.tilt_point(_line(570, 7200.0), 5.0) is None     # 09:30 carries the pre-open price


def test_events_calls_rich_at_high_with_forward():
    days = []
    for d in range(10):                                     # 10 quiet days
        days.append(T.day_series([_line(m, 7200.0 + (d % 3)) for m in range(571, 946)], 5.0))
    base = T.baseline(days)
    path = []
    for m in range(571, 946):
        S = 7200.0 + (m - 571) * 0.2 if m <= 600 else 7206.0 - (m - 600) * 0.5     # rally to 10:00, then fall
        path.append(_line(m, S, call_rich=0.03 if 598 <= m <= 606 else 0.0))
    scored = T.score_day(T.day_series(path, 5.0), base)
    ev = T.events(scored, spikes=[(600, 5.8)])
    kinds = {e["kind"] for e in ev}
    assert "calls_rich_high" in kinds and "spike" in kinds
    e = next(e for e in ev if e["kind"] == "calls_rich_high")
    assert e["chg_30m"] < 0 and e["z_call"] >= T.RICH_Z
    assert T.quadrant(2, -2) == "calls_rich_puts_cheap" and T.quadrant(0.5, 3) == "normal"
    tl = T.tally([{"kind": "x", "chg_30m": -3}, {"kind": "x", "chg_30m": 1}, {"kind": "x", "chg_30m": None}])
    assert tl["x"] == {"n": 2, "down": 1, "up": 1, "avg": -1.0}


@pytest.fixture
def session() -> Session:
    eng = create_engine("sqlite://")
    TiltEvent.__table__.create(eng)
    with Session(eng) as s:
        yield s


def test_job_files_events_and_norm(tmp_path, session):
    for i, d in enumerate(["20261110", "20261111", "20261112", "20261113", "20261116", "20261117"]):
        with (tmp_path / f"flow_{d}.ndjson").open("w", encoding="utf-8") as fh:
            for m in range(571, 946):
                fh.write(json.dumps(_line(m, 7200.0 + i)) + "\n")
                fh.write(json.dumps(_line(m, 720.0 + i * 0.1, sym="SPY", step=1.0)) + "\n")
    with (tmp_path / "flow_20261118.ndjson").open("w", encoding="utf-8") as fh:
        for m in range(571, 946):
            S = 7200.0 + (m - 571) * 0.2 if m <= 600 else 7206.0 - (m - 600) * 0.5
            fh.write(json.dumps(_line(m, S, call_rich=0.03 if 598 <= m <= 606 else 0.0)) + "\n")
    (tmp_path / "reprice_20261118.json").write_text(json.dumps({"spike_x": 4, "b": [{"t": "10:00:10", "x": 5.8}]}))
    out = job.run(session, day=date(2026, 11, 18), dd=tmp_path)
    assert out["status"] == "done" and out["events"] >= 2
    kinds = {r.kind for r in session.execute(select(TiltEvent)).scalars()}
    assert {"calls_rich_high", "spike"} <= kinds
    norm = json.loads((tmp_path / "skew_norm.json").read_text())["sym"]["SPX"]
    assert len(norm["atm_mu"]) == len(norm["tc_mu"]) and all(v is None or v > 0 for v in norm["atm_mu"])
    again = job.run(session, day=date(2026, 11, 18), dd=tmp_path)          # re-run: upsert, nothing doubled
    assert again["events"] == out["events"]
    assert session.execute(select(TiltEvent)).scalars().all().__len__() == out["events"]
    norm = json.loads((tmp_path / "skew_norm.json").read_text())
    s = norm["sym"]["SPX"]
    assert s["m0"] == 571 and len(s["tc_mu"]) == s["m1"] - s["m0"] + 1 and not math.isnan(s["tc_sd"][100])
    assert norm["score"]["calls_rich_high"]["n"] >= 1 and norm["ndays"] == 7


def test_calls_rich_late_scored_to_close():
    """2026-12-02: calls rich after 15:00 near the high (Fredy Sarmiento 12/01) -> once a day, scored by the close."""
    days = [T.day_series([_line(m, 7200.0 + (d % 3)) for m in range(571, 961)], 5.0) for d in range(10)]
    base = T.baseline(days)
    assert max(base) == T.LAST_MIN                           # the normal now runs to 16:00
    path = []
    for m in range(571, 961):
        S = 7200.0 + (m - 571) * 0.05 if m <= 950 else 7218.95 - (m - 950) * 1.5    # grind up, drop from 15:50
        path.append(_line(m, S, call_rich=0.03 if m >= 905 else 0.0))
    ev = T.events(T.score_day(T.day_series(path, 5.0), base))
    late = [e for e in ev if e["kind"] == "calls_rich_late"]
    assert len(late) == 1 and late[0]["minute"] >= T.LATE_FROM and late[0]["chg_close"] < 0
    assert all(e["minute"] <= T.EVENT_TO for e in ev)
    tl = T.tally([{"kind": "calls_rich_late", "chg_30m": None, "chg_close": -9.0},
                  {"kind": "calls_rich_late", "chg_30m": 5.0, "chg_close": 2.0}])
    assert tl["calls_rich_late"] == {"n": 2, "down": 1, "up": 1, "avg": -3.5}


def test_cheap_calls_rich_puts_from_935():
    """2026-12-02 17:05: calls <= -1.5 sigma and puts >= +1 sigma fires from 9:35 (before the 9:45 window), once per
    30 min, tagged by place in the range; tally reports how often SPX was higher."""
    def pt(m, S, zc, pr, pos):
        return {"m": m, "S": S, "zc": zc, "zp": -pr, "pr": pr, "pos": pos}
    sc = [pt(m, 7400.0, 0.0, 0.0, 0.5) for m in range(571, 576)]
    sc += [pt(m, 7389.0, -1.6, 1.3, 0.2) for m in range(576, 600)]          # 9:36-9:59 setup near the low
    sc += [pt(m, 7389.0 + (m - 600), 0.0, 0.0, 0.9) for m in range(600, 640)]
    ev = [e for e in T.events(sc) if e["kind"].startswith("cheap_calls_rich_puts")]
    assert len(ev) == 1 and ev[0]["minute"] == 576 and ev[0]["kind"] == "cheap_calls_rich_puts_low"
    assert ev[0]["minute"] < T.EVENT_FROM and ev[0]["chg_30m"] > 0
    early = [pt(m, 7400.0, -2.0, 2.0, 0.5) for m in range(571, 575)]       # before 9:35 -> nothing
    assert not [e for e in T.events(early) if e["kind"].startswith("cheap_calls")]
    tl = T.tally([{"kind": "cheap_calls_rich_puts_low", "chg_30m": 18.3, "chg_close": None},
                  {"kind": "cheap_calls_rich_puts_low", "chg_30m": -4.0, "chg_close": None}])
    assert tl["cheap_calls_rich_puts_low"] == {"n": 2, "down": 1, "up": 1, "avg": 7.2}
