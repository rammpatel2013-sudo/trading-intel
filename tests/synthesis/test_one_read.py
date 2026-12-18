"""One-page market read (2026-12-16): assembler on the real 12/15 close inputs, page renders with scripts off,
surface reaction maths, house-flip fixes, beta wording, weather flat band, ES VWAP + opening range."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from trading_intel.market.es_tape import opening_range, vwap
from trading_intel.mcp.vol_tools import _beta_interpretation
from trading_intel.synthesis import one_read as orr
from trading_intel.synthesis import one_read_html as oh
from trading_intel.synthesis.market_read import _weather_pillar
from trading_intel.vol import surface_reaction as sr

FIX = json.loads((Path(__file__).parent / "fixtures" / "one_read_20261215.json").read_text(encoding="utf-8"))


def test_bottom_line_1215_is_slow_bleed():
    d = orr.assemble(FIX)
    assert d["bottom"]["state"] == "bleed"
    assert "6,858" in d["bottom"]["text"] and "6,925" in d["bottom"]["text"]
    assert [p["n"] for p in d["panels"]] == [1, 2, 3, 4, 5]
    assert d["panels"][0]["short"] is True                       # 6,894 close under the 6,925 house flip
    assert d["live"]["line"] == 6858.0 and abs(d["live"]["vwap_prior"] - 6955.05) < 0.1


def test_ladder_sorted_and_merged():
    lad = orr.assemble(FIX)["ladder"]
    ps = [x["p"] for x in lad]
    assert ps == sorted(ps, reverse=True)
    assert all(abs(a - b) > 3 for a, b in zip(ps, ps[1:]))
    assert {"flip", "line", "vwap", "wall"} <= {x["kind"] for x in lad}


def test_conflicts_name_the_old_flip():
    cs = orr.assemble(FIX)["conflicts"]
    assert any("gex_rolling" in c["what"] for c in cs)


def test_panic_when_put_wing_bid():
    f = json.loads(json.dumps(FIX))
    f["reaction"]["wing"] = "put wing bid"
    assert orr.assemble(f)["bottom"]["state"] == "panic"


def test_calm_over_flip_low_corr():
    f = json.loads(json.dumps(FIX))
    f["spot"] = 6950.0
    f["skew"]["cor1m_pctile_252d"] = 0.3
    f["reaction"]["move_pct"] = 0.2
    f["regime"]["history"] = [{"name": "carry rally"}]
    assert orr.assemble(f)["bottom"]["state"] == "calm"


def test_page_reads_without_scripts():
    html = oh.render(orr.assemble(FIX))
    for s in ("Slow bleed, not panic.", "Dealers + vanna", "Vol internals", "Safe to trade?", "Risk story",
              "Next-day call", "6,858", "lv-head", 'name="viewport"'):
        assert s in html
    assert "<script src" not in html                               # no outside scripts


def _rows(spot, ivs):
    out = []
    for dl in (5.0, 7.5, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 45.0, 47.5, 50.0):
        out.append({"dte": 30, "delta": dl, "side": "put", "iv": ivs(-1, dl), "spot": spot})
        out.append({"dte": 30, "delta": dl, "side": "call", "iv": ivs(1, dl), "spot": spot})
    return out


def test_same_strike_zero_when_sticky_strike():
    # a smile fixed in strike: moving spot changes each delta's IV but not the IV at a given strike
    import math

    def smile_k(k):
        return 0.20 - 0.6 * math.log(k / 7000.0)

    def make(spot):
        rows = []
        for dl in (10.0, 25.0, 50.0):
            for side in ("put", "call"):
                iv = 0.2
                for _ in range(30):                                    # solve iv = smile(strike(iv))
                    k = sr.strike_of(dl, side, iv, spot, 30)
                    iv = smile_k(k)
                rows.append({"dte": 30, "delta": dl, "side": side, "iv": iv, "spot": spot})
        return rows

    p = sr.day_pair(make(7000.0), make(6900.0))
    assert p is not None and abs(p["chg"]["atm"]) < 0.15
    assert p["atm_moving"] > 0.5                                      # the sticky-delta view would call it vol up


def test_fit_beta_and_ratio():
    pairs = [{"move_pct": m, "chg": {"atm": -0.8 * m}} for m in (-2, -1.5, -1, -0.6, -0.5, 0.5, 1, 1.5, 2, 0.3,
                                                                  -0.3, 0.8, -0.8, 1.2, -1.2, 0.1)]
    b = sr.fit_beta(pairs)
    assert abs(b["beta"] + 0.8) < 1e-6 and b["n"] == 16
    r = sr.reaction({"move_pct": -1.35, "chg": {"atm": 0.5, "put10": -0.2, "call25": 0.9}, "strikes": {}}, b)
    assert r["ratio"] is not None and r["ratio"] < 0.85 and r["wing"] == "put wing offered" and r["call_wing_bid"]


def test_beta_wording_uses_own_history():
    hist = [-5.0 - i * 0.05 for i in range(100)]
    w = _beta_interpretation(-7.97, hist, -0.0131, 0.0316)
    assert "extreme" not in w and "under-reaction" in w


def test_weather_flat_band():
    assert _weather_pillar({"term_9d_3m": 0.14})["state"] == "flat-curve"
    assert _weather_pillar({"term_9d_3m": 1.2})["state"] == "stress-backwardation"
    assert _weather_pillar({"term_9d_3m": -2.0})["state"] == "calm-contango"


def test_vwap_and_opening_range():
    t0 = datetime(2026, 12, 16, 9, 30)
    from datetime import timedelta

    bars = [{"ts": t0 + timedelta(minutes=i), "high": 101 + i, "low": 99 + i, "close": 100 + i, "volume": 10}
            for i in range(40)]
    assert vwap(bars) == 119.5
    o = opening_range(bars, t0, 30)
    assert o["hi"] == 130 and o["lo"] == 99 and o["done"] is True
