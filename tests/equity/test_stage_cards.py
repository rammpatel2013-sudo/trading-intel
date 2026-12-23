"""Stage cards (2026-12-22): direction rule, automatic themes, and nothing old or thin is ever posted."""
from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import pytest

import trading_intel.posts.deliver as deliver
from trading_intel.equity import sata
from trading_intel.equity import stage_cards as SC
from trading_intel.report_pages import stage_direction_card as card
from trading_intel.scheduler.jobs import stage_cards as job
from trading_intel.scheduler.jobs._script_report import load_script

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "stages_20261222.json"


@pytest.fixture
def scan() -> dict:
    return json.loads(FIX.read_text(encoding="utf-8"))


def row(sym: str, was: int, now: int, s0: str, s1: str, rank: int = 1, cat: str = "Tech") -> dict:
    mid = [{"wk": f"w{i}", "sw": was, "stage": s0} for i in range(1, 4)]
    return {"sym": sym, "name": sym, "cat": cat, "lev": 1, "rank": rank,
            "hist": [{"wk": "w0", "sw": now, "stage": s1}, *mid, {"wk": "w4", "sw": was, "stage": s0}]}


def test_stage_label_and_direction():
    assert [SC.stage_no(x) for x in ("2A-", "4B", "3", "1", "1/3", None, "")] == [2, 4, 3, 1, 0, 0, 0]
    assert SC.direction(2, 3, 0) == "down"           # the stage decides before the strength (energy, 12/22)
    assert SC.direction(3, 2, 1) == "up"
    assert [SC.direction(4, 4, c) for c in (2, 1, 0, -1, -2)] == ["up", "steady", "steady", "steady", "down"]
    assert SC.direction(0, 2, 1) == "steady"         # unknown side four weeks ago: only the strength counts


def test_a_new_fund_without_four_weeks_is_left_out():
    r = row("AAA", 5, 6, "1", "2A")
    assert SC.line(r).change == 1
    r["hist"] = r["hist"][:4]
    assert SC.line(r) is None


def test_real_night(scan):
    b = SC.build(scan)
    assert [x.name for x in b["index"]] == ["S&P 500", "Nasdaq 100", "Mid caps", "Small caps", "Average stock"]
    assert [x.name for x in b["top"]] == ["Cyber", "Leisure", "Pharma"]
    assert [(x.name, x.was, x.now) for x in b["movers"]] == [("Defense tech", 0, 6), ("Retail", 9, 4)]
    assert b["pin"].name == "Chips" and b["since"] == "2026-11-27"
    assert SC.count(b["sector"]) == {"up": 1, "down": 6, "steady": 4} and len(b["sector"]) == 11
    assert SC.count(b["themes"]) == {"up": 9, "down": 15, "steady": 16}
    syms = [x.sym for x in SC.shown(b)]
    assert len(syms) == len(set(syms)) == 22 and not SC.TWINS & set(syms)


def test_chips_are_shown_once_when_they_lead():
    rows = [row(f"T{i}", 5, 5, "2", "2", rank=i + 5) for i in range(6)]
    top, movers, pin = SC.pick_themes([SC.line(r) for r in [row("SMH", 2, 9, "4", "2A"), *rows]])
    assert top[0].sym == "SMH" and pin is None and movers == []       # nothing else moved: no invented mover


def test_questions_match_the_scan_checks_in_his_order():
    assert [p for p, _ in card.QUESTIONS] == [8, 10, 4, 3, 1, 2, 5, 6, 7, 9]
    names = [sata.CHECKS_W[p - 1] for p, _ in card.QUESTIONS]
    assert names[0] == "13-week closing high" and names[1] == "Within 15% of 52-week high" and names[-1] == "Up-week volume wins"


def test_cards_and_text(scan):
    b = SC.build(scan)
    d, x, s = card.direction_card(b), card.boxes_card(b, "red"), card.strength_card(b)
    assert d.index("INDEX") < d.index("SECTOR") < d.index("THEME") and "S&amp;P 500" in d and "S&P 500" not in d
    assert "Going sideways" in d and "15 themes weakening" in d
    assert "gate is red" in x and "not known" in card.boxes_card(b, None)
    assert s.count("✓ Yes") == 9                                       # Comms 8 + S&P 500 1
    for page in (d, x, s):
        assert not any(w in page.lower() for w in ("buy zone", "stay away", "look here first"))   # not earned by the test
    text = card.message(b, job.changed(scan))
    assert "9 of 40 up, 15 weakening" in text and "Defense tech 1 → 2" in text and "not a buy or sell signal" in text
    assert len(text) < 1900


def test_job_posts_once_and_never_an_old_or_thin_scan(scan, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(deliver, "send", lambda post, text, files=(): sent.append((post, len(files))) or True)
    monkeypatch.setattr(card.K, "shoot", lambda pages, out: ([out / f"{n}.png" for n, _ in pages], []))
    kw = {"path": FIX, "out_dir": tmp_path}
    assert job.run(today=date(2026, 12, 27), **kw)["sent"] and sent == [("stage_cards", 2)]
    assert job.run(today=date(2026, 12, 28), **kw)["skipped"] == "old_scan" and len(sent) == 1
    assert len(job.run(today=date(2026, 12, 23), post=False, explain=True, **kw)["pngs"]) == 3 and len(sent) == 1
    thin = copy.deepcopy(scan)
    thin["etfs"] = [r for r in thin["etfs"] if r["cat"] == "Broad"]
    p = tmp_path / "s.json"
    p.write_text(json.dumps(thin), encoding="utf-8")
    assert job.run(path=p, out_dir=tmp_path, today=date(2026, 12, 23))["skipped"] == "thin" and len(sent) == 1


def test_hook_never_raises(monkeypatch):
    def boom(**_k):  # noqa: ANN003, ANN202
        raise RuntimeError("no scan")

    monkeypatch.setattr(job, "with_db", boom)
    job.hook()


def test_bot_word():
    m = load_script("discord_bot")
    assert m.wants_stages("stages", "stocks") and m.wants_stages("Stages", "Stocks") and m.wants_stages("$stages", "general")
    assert not m.wants_stages("stages", "general") and not m.wants_stages("stages look bad", "stocks")
