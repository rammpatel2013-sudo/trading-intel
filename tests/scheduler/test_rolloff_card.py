"""scripts/rolloff_card.py (2026-12-19): gamma + vanna roll-off cards from the saved 12/18 SPY close book."""

from __future__ import annotations

import argparse
from pathlib import Path

from trading_intel.scheduler.jobs._script_report import load_script

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "rolloff_spy_20261218.json"


def _mod():
    return load_script("rolloff_card")


def _run(tmp_path, **kw):
    a = argparse.Namespace(
        as_of=None, symbols="SPY", no_push=True, fixture=str(FIX), out=str(tmp_path)
    )
    for k, v in kw.items():
        setattr(a, k, v)
    return _mod().run(a)


def test_spy_turns_short_after_christmas_eve(tmp_path):
    r = _run(tmp_path)
    p = r["paths"]["SPY"]
    assert p["book_day"] == "2026-12-18"
    assert p["gamma"]["now"] > 0
    assert (
        p["gamma"]["flip_after"] == "2026-12-24"
    )  # Alphatica: G+D+ -> G-D- after the Xmas Eve OpEx
    assert p["gamma"]["lowest_after"] == "2027-01-08"
    assert p["vanna"]["flip_after"] is None and 0 < p["vanna"]["end"] < p["vanna"]["now"]
    assert [s["label"] for s in p["steps"]][:2] == ["now", "2026-12-21"]


def test_story_and_one_card(tmp_path):
    r = _run(tmp_path)
    t = r["text"]
    assert len(t.splitlines()) <= 8 and len(t) < 800  # readable in ~20 s
    assert t.startswith("**Mon 12/21 · SPY: No clear edge**")
    assert "above the gamma line" in t and "Watch: a 15-min close through" in t
    assert "no trend warning" in t
    from PIL import Image

    assert len(r["pngs"]) == 2 and r["pngs"][0].name.endswith("_SPY_watch.png")
    assert Image.open(r["pngs"][0]).size == (1080, 1080)
    assert r["pngs"][1].name.endswith("_SPY_0dte_min.png")
    assert Image.open(r["pngs"][1]).size == (1080, 1200)
    assert "Fri 12/18 0DTE min by min (SPY)" in t
    assert len(r["detail"]) == 2 and all(
        p.exists() for p in r["detail"]
    )  # kept on disk, not posted
    assert r["sent"] is False


def test_missing_symbol_posts_nothing(tmp_path):
    r = _run(tmp_path, symbols="NDX")
    assert r == {"found": False}


def test_lines_cover_each_case():
    m = _mod()
    base = {
        "now": 1.0,
        "end": -1.0,
        "lowest": -2.0,
        "lowest_after": "2027-01-08",
        "flip_after": "2026-12-24",
    }
    assert m.gamma_line(base) == "Gamma turns SHORT after Thu 12/24"
    short = {**base, "now": -3.0, "flip_after": None, "lowest": -18.0, "lowest_after": "2026-12-30"}
    assert m.gamma_line(short) == "Gamma short; shortest after Wed 12/30 (6.0x now)"
    assert (
        m.vanna_line({"now": 2.0, "end": 1.0, "flip_after": None}, "2027-01-15")
        == "Vanna support down to 50% of now by Fri 1/15"
    )


def test_squeeze_line_reads_the_tested_rule():
    m = _mod()
    hi = m.squeeze_line({"date": "2026-12-18", "gex": -1.2e9}, "2026-12-18", "QQQ")
    assert hi == "2nd check: SqueezeMetrics gamma below zero -> trend day 35% vs 13% normal."
    late = m.squeeze_line({"date": "2026-12-17", "gex": 2e9}, "2026-12-18")
    assert "(from Thu 12/17)" in late and "no trend warning" in late
    assert "no SqueezeMetrics reading" in m.squeeze_line(None, "2026-12-18")


def test_zone_buckets_by_normal_moves():
    m = _mod()
    st = {"gamma": -3.0, "zero_line": 7316.0, "em": 44.0}
    assert m.zone(st, 7305.0) == "near"
    assert m.zone(st, 7250.0) == "far"
    assert m.zone(st, 7320.0) == "above"
    assert m.zone({**st, "zero_line": None}, 7305.0) == "none"
    assert m.ZONES["near"]["head"] == "Quieter day more likely" and m.ZONES["far"]["trend"] == 20


def test_minute_summary_counts_calm_and_crosses():
    from datetime import datetime

    m = _mod()
    rows = []
    for i, (spot, line, gex) in enumerate(
        [(100, 99, 1), (100, 101, -1), (102, 101, 1), (102, None, 1)]
    ):
        rows.append(
            {
                "ts": datetime(2026, 12, 18, 10, i),
                "spot": spot,
                "line": line,
                "edge": False,
                "pin": 100.0,
                "gex": gex,
                "em": 1.0,
            }
        )
    s = m.minute_summary(rows)
    assert s["calm_pct"] == 75 and s["crosses"] == 2
    assert s["line_open"] == 99 and s["line_close"] == 101 and s["pin_close"] == 100.0
    assert m.minutes_headline(s) == "Mixed: calm 75% of minutes, crossed 2x"
    assert m.minute_summary([]) is None
