"""0DTE card in the standard look (2026-12-04) - built from the real 12/04 card."""

from __future__ import annotations

import json
from pathlib import Path

from trading_intel.market.odte_card_v2 import render_v2

_FIX = Path(__file__).resolve().parents[1] / "fixtures" / "report_pages" / "odte_card_20261204.json"


def _card() -> dict:
    return json.loads(_FIX.read_text(encoding="utf-8"))


def test_page_has_verdict_map_and_odds() -> None:
    html = render_v2(_card())
    assert "<script" not in html
    assert "Dealers short gamma" in html and "Below both switches" in html
    assert "7,371" in html and "7,385" in html and "±48" in html
    assert "<svg" in html and 'class="mapbox"' in html
    assert "▼ 12%" in html and "◆ 45%" in html and "▲ 43%" in html
    assert "&amp;#x27;" not in html  # escaped once, never twice
    assert "Open interest did not change overnight" in html


def test_since_morning_block() -> None:
    c = _card() | {"since_morning": {"forward": [7371.0, 7352.0, -19.0]}}
    assert "7,371 → <b>7,352</b> (−19.0)" in render_v2(c)


def test_not_found() -> None:
    assert "No book" in render_v2({"found": False})
