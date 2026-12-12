"""Positions by strike feed (2026-12-11): every contract counted, matched call / put kept for the page, files written."""

import json
from datetime import date

from trading_intel.positions import strike_view as SV

D = date(2026, 12, 10)
E1, E2 = date(2026, 12, 11), date(2026, 12, 18)


def _row(root, exp, k, cp, oi, cust, **kw):  # noqa: ANN001, ANN202
    r = {
        "root": root,
        "expiry": exp,
        "strike": k,
        "cp": cp,
        "oi": oi,
        "cust_pos": cust,
        "known": abs(cust),
        "d_oi": 0,
        "tape_buy": 0,
        "tape_sell": 0,
        "pkg_buy": 0,
        "pkg_sell": 0,
        "gamma": 0.001,
        "spot": 7000.0,
    }
    return r | kw


def test_build_counts_every_trade_and_keeps_window():
    book = [
        _row("SPXW", E1, 7000.0, "C", 1000, 200, tape_buy=150, tape_sell=50),
        _row("SPXW", E1, 7000.0, "P", 800, -100, pkg_buy=30),
        _row("SPX", E2, 6800.0, "P", 5000, 0),
        _row("SPXW", E1, 9000.0, "C", 10, 0),  # outside +-8%: left out
    ]
    seen = {
        ("SPXW", E1, 7000.0, "C"): {"seen": 400, "leg": 150, "fin": 10},
        ("SPXW", E2, 7100.0, "P"): {"seen": 25, "leg": 0, "fin": 0},
    }  # traded, not in the book: still listed
    vol = {("SPXW", E1, 7000.0, "C"): 900}
    f = SV.build(book, seen, vol, D)
    assert f["spot"] == 7000.0 and f["w_blend"] == SV.W_BLEND
    assert [(e["e"], e["root"], e["dte"]) for e in f["expiries"]] == [
        ("2026-12-11", "SPXW", 1),
        ("2026-12-18", "SPX", 8),
        ("2026-12-18", "SPXW", 8),
    ]
    rows = {(f["expiries"][r[0]]["root"], r[1], r[2]): r for r in f["rows"]}
    assert ("SPXW", 9000.0, 1) not in rows
    c = rows[("SPXW", 7000.0, 1)]
    assert c[3:11] == [
        1000,
        200,
        200,
        200,
        400,
        150,
        10,
        900,
    ]  # oi cust known used seen leg fin vol
    assert rows[("SPXW", 7000.0, 0)][6] == 30
    assert rows[("SPXW", 7100.0, 0)][7] == 25  # a print we stored is never dropped from the page
    assert f["day_totals"] == {"vol": 900, "seen": 425, "used": 230, "leg": 150, "fin": 10}
    assert f["vs_checks"] and f["cols"][12] == "g"


def test_write_files_index_and_page(tmp_path, monkeypatch):
    feed = SV.build([_row("SPXW", E1, 7000.0, "C", 1000, 200)], {}, {}, D)
    monkeypatch.setattr(SV, "book_session", lambda s, d: D)
    monkeypatch.setattr(SV, "load", lambda s, d: feed)
    page = tmp_path / "page.html"
    page.write_text("<html>ok</html>", encoding="utf-8")
    out = SV.write(None, date(2026, 12, 11), tmp_path / "data", page)
    t = tmp_path / "data" / "test"
    assert out["found"] and out["session"] == "2026-12-10" and out["rows"] == 1
    assert (
        json.loads((t / "pos_strikes.json").read_text(encoding="utf-8"))["session"] == "2026-12-10"
    )
    assert (t / "pos_strikes_20261210.json").exists()
    assert json.loads((t / "pos_strikes_index.json").read_text(encoding="utf-8")) == {
        "days": ["2026-12-10"]
    }
    assert (t / "positions.html").read_text(encoding="utf-8") == "<html>ok</html>"


def test_write_no_book(tmp_path, monkeypatch):
    monkeypatch.setattr(SV, "book_session", lambda s, d: None)
    assert SV.write(None, D, tmp_path) == {"found": False}
