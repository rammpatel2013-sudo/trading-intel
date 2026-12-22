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
    assert out["books"]["SPX"]["week"] == out["books"]["SPX"]["0dte"]
    assert out["books"]["SPX"]["week_oi"] == out["books"]["SPX"]["0dte_oi"]        # 2026-12-21: one pair per basis button


def test_plan_points_made_once_at_945(tmp_path, monkeypatch):
    """2026-12-19 view 2: the 9:45 plan - 0DTE book held, clock forward, every 5 minutes to 15:50; made once a day."""
    _files(tmp_path, monkeypatch)
    curve = sd_live.D.RateCurve(((0.25, 0.037),), "test", ASOF.date(), False)
    monkeypatch.setattr(sd_live.DayTrack, "_reload", lambda self, day: None)
    tr = sd_live.DayTrack()
    t1 = dt.datetime(2026, 12, 14, 9, 40)
    res = sd_live.one_pass(t1, {}, curve)
    tr.reset(t1.date())
    assert tr.add(t1, res, res.pop("_legs0"), curve) == [] and "SPX" not in tr.proj      # before 9:45: path only
    t2 = dt.datetime(2026, 12, 14, 9, 46)
    res = sd_live.one_pass(t2, {}, curve)
    rows = tr.add(t2, res, res.pop("_legs0"), curve)
    pts = tr.proj["SPX"]["pts"]
    assert pts[0][0] == "09:50" and pts[-1][0] == "15:50" and len(pts) == len(rows) == 73
    assert all(r["book"] == sd_live.PROJ_BOOK and r["note"].endswith("09:46") for r in rows)
    assert any(x is not None for _, x in pts)
    assert len(tr.path["SPX"]) == 2
    res = sd_live.one_pass(dt.datetime(2026, 12, 14, 9, 47), {}, curve)
    assert tr.add(dt.datetime(2026, 12, 14, 9, 47), res, res.pop("_legs0"), curve) == []  # made once
    blk = tr.block()
    assert blk["proj"]["SPX"]["made"] == "09:46" and len(blk["path"]["SPX"]) == 3


def test_week_book_uses_convex_book30_when_od_near_is_empty(tmp_path, monkeypatch):
    """2026-12-19: od_near.json wrote nothing since 12/14 -> Week = 0DTE. The Convex minute book (book30_live.json,
    expiries to 31 days) is now the 1-31 day source; od_near only a fallback."""
    _files(tmp_path, monkeypatch)
    near = json.loads((tmp_path / "od_near.json").read_text())
    exps = []
    for r in near["SPX"]["rows"]:
        e = dt.date.fromisoformat(r["e"])
        if (e - ASOF.date()).days > 31:
            continue
        g = next((x for x in exps if x["e"] == r["e"]), None)
        if g is None:
            g = {"e": r["e"], "set": "PM", "dte": (e - ASOF.date()).days, "k": [], "cOI": [], "pOI": [], "cV": [],
                 "pV": [], "cIVv": [], "pIVv": []}
            exps.append(g)
        for a, b in (("k", "k"), ("cOI", "cOI"), ("pOI", "pOI"), ("cV", "cV"), ("pV", "pV"), ("cIVv", "cIV"), ("pIVv", "pIV")):
            g[a].append(r[b])
    (tmp_path / "book30_live.json").write_text(json.dumps({"syms": {"SPX": {"spot": 6800.0, "exps": exps}}}))
    (tmp_path / "od_near.json").write_text(json.dumps({"SPX": {"spot": 6800.0, "rows": []}}))
    curve = sd_live.D.RateCurve(((0.25, 0.037),), "test", ASOF.date(), False)
    b = sd_live.one_pass(ASOF, {}, curve)["books"]["SPX"]
    assert b["near_src"] == "convex book30"
    assert b["week"]["n_contracts"] > b["0dte"]["n_contracts"]
    assert b["all"]["n_contracts"] > b["week"]["n_contracts"]     # 12/18 is week end AND the Dec monthly
    (tmp_path / "book30_live.json").unlink()
    (tmp_path / "od_near.json").write_text(json.dumps(near))
    assert sd_live.one_pass(ASOF, {}, curve)["books"]["SPX"]["near_src"] == "optionsdata od_near"


def test_all_row_carries_the_vanna_regime_numbers(tmp_path, monkeypatch):
    """2026-12-20 (Mithil "store and pull data"): the All book's sd_levels row holds the vanna-regime columns
    (trading_intel/greeks/vanna_regime.py); the other books leave them empty."""
    _files(tmp_path, monkeypatch)
    curve = sd_live.D.RateCurve(((0.25, 0.037),), "test", ASOF.date(), False)
    res = sd_live.one_pass(ASOF, {}, curve)
    res.pop("_legs0", None)
    reg = res["books"]["SPX"]["regime"]
    assert reg["oi_all"] > 0 and reg["vex_all_bn"] is not None
    rows = sd_live.level_rows(res)
    allrow = [r for r in rows if r["symbol"] == "SPX" and r["book"] == "all"][0]
    assert all(c in allrow for c in sd_live.VR.COLS) and allrow["oi_all"] == reg["oi_all"]
    assert "oi_all" not in [r for r in rows if r["symbol"] == "SPX" and r["book"] == "0dte"][0]
