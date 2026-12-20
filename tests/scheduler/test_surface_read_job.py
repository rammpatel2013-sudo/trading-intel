"""surface_read job (2026-12-20) on real NAS books 12/10-12/18 (tests/fixtures/surface_read_20261218.json)."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from trading_intel.report_pages import surface_read_card as card
from trading_intel.scheduler.jobs import surface_read as job

FX = Path(__file__).resolve().parents[1] / "fixtures" / "surface_read_20261218.json"


def load():
    d = json.loads(FX.read_text())
    closes = {date.fromisoformat(k): v for k, v in d["closes"].items()}
    books: dict = defaultdict(lambda: defaultdict(list))
    for day, e, k, cp, iv, oi in d["rows"]:
        books[date.fromisoformat(day)][date.fromisoformat(e)].append({"strike": k, "cp": cp, "iv": iv, "oi": oi})
    days = sorted(books)
    return days, closes, {d: dict(v) for d, v in books.items()}


def test_1217_matches_the_tier1alpha_read():
    days, closes, books = load()
    p = job.build([d for d in days if d <= date(2026, 12, 17)], closes, books)
    t = p["t"]
    assert p["expiry"] == "2027-01-15" and p["prev_day"] == "2026-12-16"
    assert t["insurance"] > 1.0 and t["upside"] < -1.5 and -1.0 < t["at_price"] < -0.3    # chart: +1.2 / -2.6 / -0.6
    assert p["v"]["key"] == "rally_not_trusted" and p["v"]["wrong_way"]
    assert p["next"]["expiry"] == "2027-02-19"


def test_1218_payload_trend_and_bottom():
    days, closes, books = load()
    p = job.build(days, closes, books, {"state": "buy", "headline": "x", "event": None})
    assert p["day"] == "2026-12-18" and len(p["trend"]) == 5 and p["trend"][-1]["day"] == "2026-12-18"
    assert p["bottom"]["state"] == "buy"


def test_thin_data_returns_none():
    days, closes, books = load()
    assert job.build(days[-1:], closes, books) is None
    assert job.build(days, closes, {d: {} for d in days}) is None


def test_cards_and_text():
    days, closes, books = load()
    p = job.build([d for d in days if d <= date(2026, 12, 17)], closes, books, {"state": "wait"})
    pages = card.render_cards(p)
    assert len(pages) == 4 and all("<script" not in x for x in pages)
    assert "RALLY NOT TRUSTED" in pages[0] and "Jan-15" in pages[0] and "WAIT" in pages[2]
    assert "Last 5 sessions" in pages[3] or "Last 4 sessions" in pages[3]
    txt = card.discord_text(p)
    assert len(txt) < 1990 and "**Bottom watch:** wait" in txt and "−" not in txt
    assert json.dumps(p, default=str)
