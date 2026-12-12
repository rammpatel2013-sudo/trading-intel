"""flip_compare (Single Definition Plan stage 3, 2026-12-12): OLD page lines vs the NEW house engine, scored the same
way, verdict only after 10+ sessions. A synthetic day where the page's line equals the new engine's must score
100% agreement; a page line 20 pts away must not."""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import flip_compare as fc  # noqa: E402

DAY = dt.date(2026, 12, 9)   # a Wednesday


def _px(S, K, T, sig, call):
    d1 = (math.log(S / K) + 0.5 * sig * sig * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    return S * N(d1) - K * N(d2) if call else K * N(-d2) - S * N(-d1)


def _day(tmp_path, monkeypatch, old_shift=0.0):
    rep, data = tmp_path / "replay", tmp_path / "data"
    (rep / DAY.strftime("%Y%m%d")).mkdir(parents=True)
    data.mkdir()
    monkeypatch.setattr(fc, "REPLAY", rep)
    monkeypatch.setattr(fc, "DATA", data)
    monkeypatch.setattr(fc, "OUT", tmp_path / "out")
    monkeypatch.setattr(fc, "rate_curve", lambda d: fc.D.RateCurve(((0.25, 0.0),), "test", d, False))
    monkeypatch.setattr(fc, "vs_levels", lambda d: {"gamma_flip": 6790.0})
    ks = [6700 + 5 * i for i in range(41)]
    oi = {"%.1f" % k: [300 if k >= 6800 else 50, 900 if k < 6800 else 100] for k in ks}
    (rep / DAY.strftime("%Y%m%d") / "extract.json").write_text(json.dumps({"oi": {"SPX": {"oi": oi}}}))
    flow, levels = [], []
    for m in range(9 * 60 + 32, 15 * 60 + 59):
        t = "%02d:%02d" % (m // 60, m % 60)
        S = 6800.0 + 10 * math.sin(m / 50.0)
        T = (960 - m) / 525600.0
        cm = [_px(S, k, T, 0.15, True) for k in ks]
        pm = [_px(S, k, T, 0.15, False) for k in ks]
        flow.append({"s": "SPX", "d": DAY.isoformat(), "t": t, "x": S, "k": ks, "ci": [0.15] * 41, "pi": [0.15] * 41,
                     "cv": [10] * 41, "pv": [10] * 41, "cm": cm, "pm": pm})
    (data / f"flow_{DAY:%Y%m%d}.ndjson").write_text("\n".join(json.dumps(x) for x in flow))
    curve = fc.D.RateCurve(((0.25, 0.0),), "test", DAY, False)
    by_t = {x["t"]: x for x in flow}
    for m in range(9 * 60 + 32, 15 * 60 + 59, 2):
        t = "%02d:%02d" % (m // 60, m % 60)
        nl = fc.new_levels(DAY, t, by_t[t], oi, curve)
        levels.append({"t": t, "S": by_t[t]["x"], "gz": None if nl["gz"] is None else nl["gz"] + old_shift,
                       "vz": [nl["vz"]] if nl["vz"] is not None else [], "gpk": nl["new_pin"]})
    (rep / DAY.strftime("%Y%m%d") / f"levels_{DAY:%Y%m%d}.ndjson").write_text("\n".join(json.dumps(x) for x in levels))


def test_same_line_scores_full_agreement(tmp_path, monkeypatch):
    _day(tmp_path, monkeypatch)
    r = fc.compare_day(DAY)
    assert r and r["agree"] == pytest.approx(1.0) and r["gz_diff_median"] == 0.0
    assert r["volsignals"]["vs"] == 6790.0 and r["volsignals"]["old"] == r["volsignals"]["new"]
    assert r["rows"][0]["F_src"] == "parity"


def test_shifted_line_disagrees_and_verdict_waits(tmp_path, monkeypatch):
    _day(tmp_path, monkeypatch, old_shift=20.0)
    r = fc.compare_day(DAY)
    assert r["agree"] == 0.0 and r["gz_diff_median"] == pytest.approx(20.0)
    v = fc.verdict([r])
    assert v["status"] == "collecting" and "stays OLD" in v["text"]
    assert "stays OLD" in fc.html([r], v) or "OLD" in fc.html([r], v)


def test_verdict_not_worse_and_5_points_better():
    base = {"weekday": "Wed", "big_day": False, "agree": 0.95, "volsignals": {"old": 4.0, "new": 4.5},
            "reaction": {"old_gz": {"ratio": 1.3}, "new_gz": {"ratio": 1.32}},
            "close_pred": {"old_gz_14": 20, "new_gz_14": 14, "old_gz_15": 12, "new_gz_15": 12.5,
                           "old_pin_15": 9, "new_pin_15": 9},
            "held": {"old_gz": "held", "new_gz": "held"}}
    days = [dict(base, day=f"2026-12-{i:02d}") for i in range(1, 11)]
    days[0] = dict(days[0], big_day=True)
    v = fc.verdict(days)
    assert v["status"] == "new passes" and v["better"] == ["close at 14:00"]
    worse = [dict(d, close_pred=dict(d["close_pred"], new_pin_15=12)) for d in days]
    assert fc.verdict(worse)["status"] == "keep old" and "pin at 15:00" in fc.verdict(worse)["worse"]
    same = [dict(d, close_pred=dict(d["close_pred"], new_gz_14=18)) for d in days]
    assert fc.verdict(same)["status"] == "keep old" and "no score is better" in fc.verdict(same)["text"]


def test_close_and_pin_scored(tmp_path, monkeypatch):
    _day(tmp_path, monkeypatch)
    r = fc.compare_day(DAY)
    c = r["close_pred"]
    assert c["old_gz_15"] == c["new_gz_15"] and c["old_pin_15"] == c["new_pin_15"] and c["close"] > 0
    assert r["held"]["old_gz"] == r["held"]["new_gz"]
