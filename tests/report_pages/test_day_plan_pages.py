"""The two SPX plan cards for Discord (2026-12-21): levels, odds and if / then rows, on the real 12/18 plan and variants."""
from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest

from trading_intel.report_pages import day_plan_pages as g
from trading_intel.scheduler.jobs import day_plan as job
from trading_intel.synthesis import day_plan as dp

F = json.loads((Path(__file__).parent / "fixtures" / "day_plan_20261218.json").read_text(encoding="utf-8"))
PLAN, DOC = F["plan"], F["doc"]
DAY = date(2026, 12, 18)


def _z(lo, hi, why="", tape="", spy=None):
    ag = {"SPY": {"k": spy, "ok": True}, "QQQ": {"k": 677, "ok": True}} if spy else {}
    return {"lo": lo, "hi": hi, "why": why, "sign": "+", "tape": tape, "agree": ag}


def calm():
    """12/21 14:00: long gamma, flip just under price, morning rails kept, 9.5 points of straddle left."""
    return {"found": True, "when": "14:00", "basis": "OI + today's volume", "spot": 7338.1, "straddle": 9.5, "regime": "pos",
            "vanna_m": 60.0, "lean": "Chop / pin 7,310–7,345; customers net selling calls, selling puts",
            "rails": [7308, 7384], "overnight": [7300, 7345],
            "roles": {"lid": _z(7345., 7350., tape="customers sold calls here (lid)", spy=732), "a": _z(7310., 7310., spy=728),
                      "anchor": _z(7345., 7345.), "fast": _z(7320., 7335.), "gate": _z(7332., 7332., "today's gamma flip", spy=730)}}


def test_odds_add_up_and_match():
    p = calm()
    zs = g.zones(p)
    assert sum(z["p"] for z in zs) == pytest.approx(1.0)
    assert [g.pct(z["p"]) for z in zs] == ["16%", "54%", "30%", "1%"]
    assert [e["v"] for e in g.edges(p)] == [7350.0, 7332.0, 7310.0]
    assert [z["here"] for z in zs] == [False, True, False, False]


def test_calm_day_colours_and_words():
    p = calm()
    assert [g.color_of(p, z) for z in g.zones(p)] == ["calm", "calm", "hot", "hot"]
    one, two = (h for _, h in g.pages(p, DOC, ["Lid 7,350 → 7,345–7,350", "A 7,320 → 7,310"], date(2026, 12, 21)))
    assert "2:00 PM" in one and "Changed: Lid" in one and "Floor 7,320" in one and "7,384" in one
    assert "net sellers of both calls and puts" in one and "Day range low 7,308" in one
    assert "If it breaks above 7,350" in two and "Needs SPY 732 + QQQ 677" in two and "Next stop is 7,310" in two
    for h in (one, two):
        assert "vanna" not in h.lower() and "gamma" not in h.lower() and "<script" not in h


def test_short_gamma_flip_above_price():
    p = copy.deepcopy(PLAN)
    p["roles"]["gate"].update(lo=7190.0, hi=7190.0, why="today's gamma flip")
    zs = g.zones(p)
    assert [g.color_of(p, z) for z in zs] == ["calm", "calm", "hot", "hot"]
    assert g.words(p, zs[1])[2].startswith("Moves slow down")


def test_missing_roles_and_no_doc_still_draw():
    for drop in (("lid",), ("a",), ("gate",), ("lid", "a", "gate", "anchor", "fast")):
        p = calm()
        for r in drop:
            p["roles"].pop(r)
        assert len(g.pages(p, None, None, DAY)) == 2
    p = dict(calm(), rails=None, overnight=None, roles={}, vanna_m=None, lean=None, regime=None)
    assert len(g.pages(p, {}, [], DAY)) == 2


def test_stack_never_overlaps():
    y = g.stack([10, 12, 14, 300], [40, 40, 40, 40], 0, 310)
    assert all(b - a >= 40 for a, b in zip(y, y[1:], strict=False)) and y[-1] + 40 <= 310


def test_doc_rows_are_cut_at_then():
    d = {"scenarios": [{"if": "IF 7,325 gives way, THEN chop down to 7,300: Friday's close"}, {"if": "no trigger 7,000"}]}
    assert g.doc_rows(d) == [("7,325 gives way", "Chop down to 7,300")]
    assert g.doc_rows(DOC)[0][0] == "7,200 converts"


def test_plain_card_when_no_browser(monkeypatch, tmp_path):
    monkeypatch.setattr("trading_intel.report_pages.fear_kit.shoot", lambda pages, out: ([], ["no pictures"]))
    out = job.draw(PLAN, DOC, None, DAY, str(tmp_path / "x.png"))
    assert len(out) == 1 and out[0].exists()


def test_rails_label_is_the_morning_width():
    rows = {r: o for r, o, _ in dp.rows_side_by_side(calm(), None)}
    assert rows["rails"] == "7,308 / 7,384 (±38)"
