"""sd_live (2026-12-12, TEST cockpit only): the new engine per book from the map's own live pull + the optionsdata near
book. Week on its last day = 0DTE (one line); every book reports its window, flips and labels."""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import sd_live  # noqa: E402

ASOF = dt.datetime(2026, 12, 14, 11, 0)   # Monday


def _px(S, K, T, sig, call):
    d1 = (math.log(S / K) + 0.5 * sig * sig * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    return S * N(d1) - K * N(d2) if call else K * N(-d2) - S * N(-d1)


def _files(tmp_path, monkeypatch):
    S = 6800.0
    ks0 = [6700 + 5 * i for i in range(41)]
    T0 = 300 / 525600
    rows = [{"k": k, "cOI": 400 if k >= 6800 else 80, "pOI": 1200 if k < 6800 else 150, "cV": 50, "pV": 50,
             "cIV": 0.14, "pIV": 0.14, "cM": _px(S, k, T0, 0.14, True), "pM": _px(S, k, T0, 0.14, False)} for k in ks0]
    live = {"SPX": {"spot": S, "exp": "2026-12-14", "rows": rows}}
    near = {"SPX": {"spot": S, "expiries": 20, "rows": []}}
    for dd in (1, 2, 3, 4, 8, 11, 18, 25, 32, 46):
        e = ASOF.date() + dt.timedelta(days=dd)
        T = dd / 365
        for k in range(6120, 7481, 5):
            near["SPX"]["rows"].append({"e": e.isoformat(), "k": float(k), "root": "SPXW", "fam": "PM",
                                        "cOI": 300 if k >= 6800 else 100, "pOI": 900 if k < 6800 else 120,
                                        "cV": 5, "pV": 5, "cIV": 0.16, "pIV": 0.16,
                                        "cM": _px(S, k, T, 0.16, True), "pM": _px(S, k, T, 0.16, False)})
    (tmp_path / "live.json").write_text(json.dumps(live))
    (tmp_path / "od_near.json").write_text(json.dumps(near))
    monkeypatch.setattr(sd_live, "DATA", tmp_path)
    monkeypatch.setattr(sd_live, "far_legs", lambda d, s, c: [])


def test_books_and_labels(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch)
    curve = sd_live.D.RateCurve(((0.25, 0.037),), "test", ASOF.date(), False)
    t0 = time.time()
    out = sd_live.one_pass(ASOF, {}, curve)
    took = time.time() - t0
    b = out["books"]["SPX"]
    assert set(b) >= {"0dte", "week", "month", "all"}
    for bk in ("0dte", "week", "month", "all"):
        r = b[bk]
        assert r["em"] > 0 and r["window"][0] < 6800 < r["window"][1]
        assert r["gamma_flip"] is None or r["gamma_flip"]["price"] > 0
    assert b["0dte"]["em"] < b["week"]["em"] <= b["month"]["em"] <= b["all"]["em"]   # 12/18 = week end = Dec monthly
    assert out["basis"].startswith("activity")
    assert took < 20, took                                                   # one minute budget, all three symbols


def test_week_equals_0dte_on_its_last_day(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch)
    fri = dt.datetime(2026, 12, 18, 11, 0)
    live = json.loads((tmp_path / "live.json").read_text())
    live["SPX"]["exp"] = "2026-12-18"
    (tmp_path / "live.json").write_text(json.dumps(live))
    curve = sd_live.D.RateCurve(((0.25, 0.037),), "test", fri.date(), False)
    out = sd_live.one_pass(fri, {}, curve)
    assert out["books"]["SPX"]["week"] == {"same_as": "0dte"}
