"""Risk page story layout (scripts/risk_page_story.py) - 2026-12-11. Pure functions, no network."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import risk_page_story as rs  # noqa: E402


def _c(cid, group, rank=None, rate=0.1, src="r"):
    return {"id": cid, "group": group, "rank": rank, "rate": rate, "src": src, "title": cid, "short": "", "means": "",
            "dec": 1, "value": 1.0}


def test_every_card_gets_a_step():
    cards = [_c("vix", "fear", 0.95), _c("kurt_bear", "dealers"), _c("hy_oas", "credit", 0.99), _c("cor1m", "together", 0.8),
             _c("our_mag7_neg", "dealers"), _c("rot", "appetite", src="x"), _c("vvix", "tail", 0.5), _c("flow", "flow", src="x"),
             _c("bbl_close", "appetite", 0.99), _c("VXN", "tech", 0.93), _c("vrp_low", "real", 0.2)]
    pl = rs._place(cards)
    got = {c["id"]: step for step, subs in pl.items() for cs in subs.values() for c in cs}
    assert set(got) == {c["id"] for c in cards}
    assert got["kurt_bear"] == 1 and got["our_mag7_neg"] == 3 and got["rot"] == 3 and got["hy_oas"] == 2 and got["flow"] == 4


def test_lines_and_dots():
    cs = [_c("hy_oas", "credit", 0.99, 0.3), _c("nfci", "credit", 0.8, 0.2), _c("MOVE", "credit", 0.1)]
    line = rs._line("Bonds and credit", cs)
    assert "1 very high + 1 high" in line and "of 3" in line and "junk bond pay" in line
    assert rs._line("X", [_c("a", "credit", 0.1)]) == "X: calm or normal."
    assert rs._dot(*rs._count(cs)) == rs.RED and rs._dot(0, 3) == rs.GRN and rs._dot(0, 0) == "#9AA0A8"


def test_story_has_five_closed_steps():
    o = {"cards": [_c("vix", "fear", 0.95)], "score": {"p5": 0.3, "base5": 0.09}, "fuse": {}, "flags": {}}
    h = rs.story(o)
    assert h.count('<details class="step"') == 5 and " open" not in h.split("<summary>")[0]
    assert "Is risk there?" in h and "What would end it?" in h and "Yes, high" in h
