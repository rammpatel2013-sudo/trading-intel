"""scripts/two_books_card.py (2026-12-18): the two-books SPX card set from saved 12/18 inputs."""

from __future__ import annotations

import json
from pathlib import Path

from trading_intel.scheduler.jobs._script_report import load_script

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "two_books_20261218.json"


def _mod():
    return load_script("two_books_card")


def test_build_reads_monday_on_the_switch():
    d = _mod().build(json.loads(FIX.read_text()))
    assert d["found"] and d["day_name"] == "Monday"
    assert d["above0"] and d["big"] == "on" and d["title"] == "on the switch"
    assert d["board_txt"] == "7,274–7,316"
    # dollars: thousand ES x 1000 x 50 x SPX; front = full - ex_front
    assert round(d["dn1"]["big"], 1) == -16.0 and round(d["dn1"]["front"], 1) == 4.2
    assert round(d["up1"]["big"], 1) == -0.6 and round(d["up1"]["front"], 1) == -5.7


def test_caption_story_and_cards(tmp_path):
    m = _mod()
    d = m.build(json.loads(FIX.read_text()))
    cap = m.caption(d)
    assert "right on the all-expiry switch" in cap and "Monday's options buy $4.2B" in cap
    assert len(cap) < 1024
    pages, combo = m.write(d, tmp_path)
    assert len(pages) == 4 and combo.is_file()
    txt = pages[3].read_text()
    assert "they lean against it" in txt and "about 26% back" in txt
    assert "<script" not in combo.read_text()


def test_build_handles_missing_book():
    d = _mod().build({"card": {"found": False, "reason": "no options book"}, "hedge": {"found": False}})
    assert d == {"found": False, "reason": "no options book"}
    assert "no card" in _mod().caption(d)


def test_regimes_pick_their_rule():
    m = _mod()
    inp = json.loads(FIX.read_text())
    inp["card"]["latest"]["spot"] = 7200.0       # over the 0DTE switch, under the board
    assert m.build(inp)["title"] == "between"
    inp["card"]["latest"]["spot"] = 7400.0       # above both
    assert m.build(inp)["title"] == "above both"
    inp["card"]["latest"]["spot"] = 7050.0       # under both
    assert m.build(inp)["title"] == "under both"


def test_send_album_one_photo_falls_back(tmp_path, monkeypatch):
    from trading_intel.clients import telegram as tgm

    monkeypatch.setattr(tgm, "is_muted", lambda job=None: False)
    tg = tgm.TelegramClient(type("S", (), {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1"})())
    sent = []
    monkeypatch.setattr(tg, "send_photo", lambda p, caption="": sent.append(p) or True)
    png = tmp_path / "a.png"
    png.write_bytes(b"x")
    assert tg.send_album([png], caption="c") and sent == [png]
    assert tgm.TelegramClient(type("S", (), {})()).send_album([png]) is False
