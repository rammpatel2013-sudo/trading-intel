"""Levels page + the two Risk-page cards render (2026-11-22). Pure, no network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import levels_page as lp  # noqa: E402
import risk_page as rp  # noqa: E402


def _files(tmp_path, o):
    compass = {"date": o["asof"], "generated": "x", "levels": {"index": o["index"], "unusual": o["unusual"],
                                                               "n_unusual": o["n_unusual"]},
               "names": {"SPY": {"grp": "Indices", "close": 697.49, "vp_poc_3m": 690.3, "vp_val_3m": 682.8,
                                 "vp_vah_3m": 700.1, "vp_where": "in value", "dv_rank": 9, "tas_buy_pct": 0.48},
                         "NVDA": {"grp": "stock"}}}
    (tmp_path / "compass.json").write_text(json.dumps(compass), encoding="utf-8")
    (tmp_path / "stagetab.json").write_text(json.dumps({"asof": o["asof"], "adbb": o["breadth"]}), encoding="utf-8")


def _o():
    wk = [f"2026-{m:02d}-{d:02d}" for m in range(1, 12) for d in (2, 9, 16, 23)]
    n = len(wk)
    prof = {"poc": 690.3, "val": 682.8, "vah": 700.1, "nodes": [{"px": 660.0, "share": 0.05}],
            "bars": [1 / 60] * 60, "lo": 640.0, "hi": 760.0}
    spy = {"symbol": "SPY", "grp": "Indices", "close": 697.49, "ret1": -0.0245, "m3": prof, "y1": prof,
           "dv": {"dv": 1e11, "rank": 9, "n": 980, "pct": 0.99, "x_avg20": 2.1, "last_comp": "2026-03-20"},
           "where": "in value", "vs_poc": 0.01}
    return {"asof": "2026-11-20", "built": "x", "start": "2023-01-03", "n_symbols": 1600, "n_unusual": 1,
            "breadth": {"asof": "2026-11-20", "read": "washed out (below lower band)", "divergence": None, "ad": 100.0,
                        "lower": 120.0, "upper": 300.0, "today": {"up": 300, "down": 1200}, "start": "2023-01-03",
                        "weeks": {"dates": wk, "ad": [200.0] * (n - 1) + [100.0], "mid": [200.0] * n,
                                  "lo": [120.0] * n, "hi": [300.0] * n, "spy": [690.0] * n},
                        "events": [{"kind": "below", "date": wk[-1], "weeks": 1, "spy": 690.0, "fwd": {}}]},
            "index": [spy], "unusual": [{"symbol": "NVDA", "grp": "stock", "rank": 3, "n": 980, "dv": 9e10,
                                         "x_avg20": 3.0, "last_comp": None, "ret1": -0.05, "close": 150,
                                         "where": "below value", "poc": 170}]}


def test_page(tmp_path):
    _files(tmp_path, _o())
    lp.write(tmp_path)
    h = (tmp_path / "levels.html").read_text(encoding="utf-8")
    for want in ("Is market breadth washed out?", "washed out (below lower band)", "Price shelves", "busiest 690.30",
                 "NVDA", "#9 of the last 980 days", "inside its busy zone", "All ETFs we follow"):
        assert want in h, want
    assert "<script" not in h and lp.write(tmp_path / "nope") is None


def test_risk_cards(tmp_path):
    _files(tmp_path, _o())
    rp.write(tmp_path)
    h = (tmp_path / "risk.html").read_text(encoding="utf-8")
    b = (tmp_path / "breadth.html").read_text(encoding="utf-8")               # 2026-12-03: breadth cards moved
    assert "Is market breadth washed out?" in b and "Big volume and price shelves" in h and "levels.html" in h
