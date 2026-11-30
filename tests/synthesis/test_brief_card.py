"""2026-11-24: the 0DTE card inside the daily brief + the brief's freshness gate and trigger fixes."""
from __future__ import annotations

from datetime import date

from tests.market.test_odte_card import _card, _seed, session  # noqa: F401 - fixture re-used
from tests.synthesis.test_daily_brief import _ctx
from trading_intel.market.odte_card_render import _prefix_classes, _scope_css, render, render_section
from trading_intel.synthesis import daily_brief as db
from trading_intel.synthesis import market_read as mr
from trading_intel.synthesis.daily_brief_render import render_html


def test_card_section_is_scoped_and_carries_the_numbers(session, monkeypatch):  # noqa: F811
    _seed(session)
    c = _card(session, monkeypatch)
    sec = render_section(c)
    assert "<html" not in sec and "<body" not in sec and sec.startswith("<style>")
    assert 'class="o-pill"' in sec and 'class="pill"' not in sec
    assert ".odc .o-sec{" in sec and "body{" not in sec.split("</style>")[0].replace(".odc", "")
    assert f"{c['centre']:,.0f}" in sec
    # standalone page unchanged in shape
    assert render(c).startswith("<!doctype html>")
    ctx = _ctx() | {"odte_card": c, "session_date": "2026-11-12"}
    html = render_html(ctx)
    assert "0DTE map — SPX, one book" in html and "0DTE gamma map" not in html


def test_card_spot_and_em(session, monkeypatch):  # noqa: F811
    _seed(session)
    c = _card(session, monkeypatch)
    sp = db._card_spot(c, date(2026, 11, 13))
    assert sp["src"] == "card" and sp["spot"] == c["centre"]
    doc = {"em_lo": 1.0, "em_hi": 2.0}
    db._apply_card_em(doc, c)
    assert doc["em_lo"] == round(c["centre"] - c["straddle"], 1) and doc["em_src"].startswith("0DTE")
    assert db._card_spot(None, date(2026, 11, 13)) is None


def test_tape_hidden_render():
    html = render_html(_ctx() | {"tape_hidden": "Hidden — SPX daily bar stops at 2026-11-20"})
    assert "SPX daily bar stops at 2026-11-20" in html


def test_vol_section_names_old_vix_session():
    html = render_html(_ctx() | {"session_date": "2026-11-23",
                                 "vix": {"vix": 35.89, "asof": "2026-11-20", "newest_row": "2026-11-23"}})
    assert "VIX row for 2026-11-23 not banked" in html


def test_vix_block_skips_move_only_row(monkeypatch):
    rows = [{"date": "2026-11-20", "vix": 35.89, "vvix": 138.0, "vix9d": 40.72, "vix3m": 30.94},
            {"date": "2026-11-23", "vix": None, "vvix": None, "vix9d": None, "vix3m": None, "move": 100.9}]
    monkeypatch.setattr(db, "get_vix", lambda s, days=40: {"rows": rows, "summary": {"vix": None}})
    monkeypatch.setattr(db, "get_vix_options", lambda s: {"found": False})
    v = db._vix_block(None)
    assert v["vix"] == 35.89 and v["asof"] == "2026-11-20" and v["newest_row"] == "2026-11-23"
    assert v["term"] == round(40.72 - 30.94, 2)


def test_stale_letter_triggers_dropped():
    m = {"triggers": [{"source": "ours", "trigger": "x"}, {"source": "DOC (Nov 19)", "trigger": "SPX holds above 7425"},
                      {"source": "VOLSIGNALS", "trigger": "y"}]}
    db._drop_stale_triggers(m, {"DOC": "2026-11-19"})
    assert [t["source"] for t in m["triggers"]] == ["ours", "VOLSIGNALS"]
    assert "DOC levels 2026-11-19" in m["dropped_triggers"][0]


def test_tracker_lead_name_check():
    assert not db._lead_matches_name("Syra Coffee has grown from a single Barcelona café", "Syra Health Corp")
    assert not db._lead_matches_name("Blue Tokai reported significant growth", "John Hancock Financial Opportunities Fund")
    assert db._lead_matches_name("Keysight Technologies demonstrated growth", "Keysight Technologies Inc")
    assert db._lead_matches_name("Intuit (INTU) was closed on the open", "Intuit Inc")
    assert db._lead_matches_name("Syra Coffee has grown", None)


def test_flip_trigger_reads_the_reclaim_below_the_flip():
    assert mr._DOLLAR_RE.search("closes at $397") and not mr._trigger_plausible("price $797", 7141)
    out = mr._newsletter_triggers({"sources": {"VOLSIGNALS": {"as_of": "2026-11-23", "scenarios": [
        {"trigger": "SPX holds above 6350", "consequence": "launch price closes at $397"}]}}},
        today=date(2026, 11, 24), spot=7141)
    assert out == []


def test_scope_helpers():
    assert _prefix_classes('<div class="sec x">') == '<div class="o-sec x">'
    css = _scope_css("body{{margin:0}} .k,.sub{{color:red}} h1{{x:1}}")
    assert css == ".odc{margin:0}.odc .o-k,.odc .o-sub{color:red}.odc h1{x:1}"
