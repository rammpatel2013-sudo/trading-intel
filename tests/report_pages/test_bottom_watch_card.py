"""Bottom watch cards (2026-12-19): readable as pictures - no scripts, real numbers in the HTML."""
from __future__ import annotations

import json
from pathlib import Path

from trading_intel.report_pages import bottom_watch_card as card

P = json.loads((Path(__file__).parents[1] / "strategies" / "fixtures" / "bottom_watch_20261218.json")
               .read_text(encoding="utf-8"))


def test_status_card():
    h = card.card_status(P)
    assert "<script" not in h
    assert "Fired 12/07" in h and "12/11, 12/14" in h and "12/17 close 7,197" in h
    assert "below its 200-day" in h and "IN TRADE · day 1 · +1.5%" in h
    assert h.count("<circle") == 3 and h.count("<polygon") == 1


def test_read_card():
    h = card.card_read(P)
    assert "<script" not in h
    assert "12/14" in h and "-0.1 pts" in h and "-3.4 pts" in h and "105" in h
    assert "+4.1%" in h and "+1.3%" in h and "27 trades" in h


def test_idle_payload_renders():
    idle = dict(P, state="idle", event=None, fires=[], entry=None, fire_checks=None, below_200d=False,
                headline="No bottom watch.")
    a, b = card.render_cards(idle)
    assert "NO WATCH" in a and "Not fired" in a and "No fire in the window yet" in b
