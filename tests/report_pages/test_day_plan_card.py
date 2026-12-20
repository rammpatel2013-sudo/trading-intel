"""Day-plan Discord card (2026-12-20): the 12/18 09:05 plan renders as a picture + a short text; posting never raises."""
from __future__ import annotations

import json
from pathlib import Path

from trading_intel.report_pages import day_plan_card as card
from trading_intel.scheduler.jobs import day_plan as job

F = json.loads((Path(__file__).parent / "fixtures" / "day_plan_20261218.json").read_text(encoding="utf-8"))
PLAN, DOC = F["plan"], F["doc"]


def test_rows_keep_ours_and_docs():
    r = {a: (b, c) for a, b, c in card.rows(PLAN, DOC)}
    assert "7,200" in r["Lid"][0] and "7,175" in r["Gate"][0]
    assert "7,050" in r["Gate"][1]


def test_scenarios_exclude_caveat():
    assert card.scenarios(PLAN) and all(x.get("if") != "CAVEAT" for x in card.scenarios(PLAN))
    assert card.caveat(PLAN)


def test_render_png(tmp_path):
    out = card.render(PLAN, DOC, tmp_path / "p.png")
    assert out.exists() and out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    from PIL import Image

    w, h = Image.open(out).size
    assert w == 1080 and h > 600


def test_discord_text_short():
    t = card.discord_text(PLAN, ["Lid 7,225 -> 7,200"])
    assert t.startswith("**SPX plan 09:05**") and "Changed:" in t and len(t) <= 600


def test_post_discord_never_raises(monkeypatch, tmp_path):
    sent = {}

    def fake_post(url, text, files, username=None):
        sent.update(url=url, text=text, files=files, username=username)
        return True

    monkeypatch.setattr("trading_intel.clients.discord.post_files", fake_post)
    monkeypatch.setattr("trading_intel.clients.discord.webhook", lambda s, k: "https://example.invalid/hook")
    assert job.post_discord(PLAN, DOC, None, png=str(tmp_path / "x.png")) is True
    assert sent["username"] == "trading-intel plan" and sent["files"]

    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr("trading_intel.clients.discord.post_files", boom)
    assert job.post_discord(PLAN, DOC, None) is False
