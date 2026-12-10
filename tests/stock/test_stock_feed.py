"""scripts/stock_feed.py pure helpers + the page / cockpit wiring (2026-12-10, Stock tab)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("stock_feed", ROOT / "scripts" / "stock_feed.py")
SF = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SF)


def _day(spot, coc=None, poc=None, skr=None):
    return {"spot": spot, "coc": coc, "poc": poc, "skr": skr}


def test_rsi_bounds_and_short_input():
    assert SF.rsi([1, 2, 3]) is None
    assert SF.rsi(list(range(1, 40))) == 100.0
    v = SF.rsi([10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11, 10, 11])
    assert 40 < v < 60


def test_own_rank_needs_history():
    assert SF.own_rank([1, 2, 3], 2) is None
    assert SF.own_rank(list(range(10)), 4.5) == 0.5
    assert SF.own_rank([None] * 20, 1) is None


def test_quantile_matches_numpy_linear():
    assert SF.quantile([1, 2, 3, 4, 5], 0.8) == 4.2
    assert SF.quantile([], 0.5) is None


def test_flip_drop_needs_5pct_over_3_sessions():
    days = [_day(100), _day(99), _day(98), _day(94.9)]
    out = SF.flip_checks(days)
    assert [d["drop"] for d in out] == [False, False, False, True]
    assert SF.flip_checks([_day(100), _day(99), _day(98), _day(95.1)])[-1]["drop"] is False


def test_flip_skew_rank_falls_from_high():
    days = [_day(100, skr=0.5), _day(100, skr=0.95), _day(100, skr=0.7), _day(100, skr=0.35)]
    assert SF.flip_checks(days)[-1]["skew"] is True
    days[1]["skr"] = 0.85
    assert SF.flip_checks(days)[-1]["skew"] is False
    days[1]["skr"] = 0.95
    days[3]["skr"] = None        # no rank today: no check
    assert SF.flip_checks(days)[-1]["skew"] is False


def test_flip_calls_vs_own_history_and_puts():
    hist = [_day(100, coc=c, poc=1000) for c in (100, 200, 300, 400, 500, 600, 700, 800, 900, 1000)]
    out = SF.flip_checks(hist + [_day(100, coc=2000, poc=1000)])
    assert out[-1]["calls"] is True and out[-1]["n"] == 1
    assert SF.flip_checks(hist + [_day(100, coc=2000, poc=1500)])[-1]["calls"] is False   # 1.33x puts
    assert SF.flip_checks(hist + [_day(100, coc=800, poc=100)])[-1]["calls"] is False     # below own 80th pct
    assert SF.flip_checks(hist[:5] + [_day(100, coc=2000, poc=10)])[-1]["calls"] is False  # too little history


def test_score_fires_and_record():
    spots = [100, 101, 102, 103, 104, 110, 99]
    mv = SF.score_fires(spots, [True, False, False, False, False, False, True])
    assert mv[0] == (1.0000000000000142, 10.000000000000014) or (round(mv[0][0], 6), round(mv[0][1], 6)) == (1.0, 10.0)
    assert mv[1] == (None, None)
    r = SF.record(mv)
    assert r["n"] == 2 and r["n5"] == 1 and r["avg5"] == 10.0 and r["up5"] == 100


def test_parse_ai_tags_come_from_ledger_not_model():
    txt = json.dumps({"lines": ["[walls] Call wall 800 sits above.", "[flip] Flip watch on: calls building.",
                                "[made_up] ignore me", "no key here", "[rsi] RSI 50."]})
    out = SF.parse_ai(txt, ["walls", "flip"])
    assert out == [["Call wall 800 sits above.", "wait", "on test"],
                   ["Flip watch on: calls building.", "no", "no edge (12/10 test)"]]
    assert SF.parse_ai("not json\n[walls] plain line", ["walls"]) == [["plain line", "wait", "on test"]]
    assert SF.parse_ai("", ["walls"]) == []


def test_ai_facts_and_prompt_carry_only_our_numbers():
    scr = {"s": "MU", "px": 739.08, "r1": 11.1, "r5": 2.7, "iv": 54, "sk": 10.8, "st": "4A", "rsi": 50, "gx": 849,
           "fw": {"drop": True, "skew": False, "calls": True}, "un": 2, "mod": 2, "pk": False, "dk": 0.33,
           "dkz": 0.0, "cs": 58, "ed": 7, "a200": False}
    det = {"tech": {"sa_next": 1082.28, "sa_mrs": 6.88, "close_vs_value": "in", "vah": 739.05, "val": 717.26,
                    "poc": 729.3, "vp_poc_3m": 720.98, "tc_fib_near": 0.236, "tc_fib_near_px": 714.95},
           "rows": [["2026-12-08", 665.15, 700.0, 650.0, 654.0, 46628, 26812]]}
    facts = SF.ai_facts("MU", scr, det)
    keys = [k for k, _ in facts]
    assert {"value", "stage", "walls", "calls", "flip", "unusual", "dark", "earnings"} <= set(keys)
    assert all(k in SF.TAGS for k in keys)
    p = SF.ai_prompt("MU", facts)
    assert "739.08" in p and "Call wall 700.0" in p and "JSON" in p


def test_ai_list_watchlist_first_then_alerts_capped():
    screen = [{"s": "AAA", "r1": 0.1}, {"s": "PK", "pk": True, "r1": 1}, {"s": "MV", "r1": -7},
              {"s": "FW", "fwn": 2, "r1": 0}, {"s": "QUIET", "r1": 0.5}]
    out = SF.screen_filter_ai(screen, ["AAA", "NOTLIQ"], cap=4)
    assert out == ["AAA", "PK", "FW", "MV"]


def test_page_and_cockpit_wiring():
    page = (ROOT / "scripts" / "cvxmap" / "stock_page.html").read_text(encoding="utf-8")
    assert "stock/index.json" in page and "stock/${s}.json" in page
    assert "fonts.googleapis" not in page        # the cockpit runs on the LAN: no outside fonts
    ck = (ROOT / "scripts" / "cvxmap" / "cvx_cockpit.html").read_text(encoding="utf-8")
    assert 'data-tab="stock"' in ck and 'id="tabStock"' in ck and 'id="h-stock"' in ck
    assert '"unusual","stock",' in ck and "window.cockpitOpenStock" in ck
    un = (ROOT / "scripts" / "cvxmap" / "unusual_page.html").read_text(encoding="utf-8")
    assert "cockpitOpenStock" in un


def test_copy_page(tmp_path, monkeypatch):
    monkeypatch.setattr(SF, "DIR", tmp_path / "stock")
    SF.copy_page()
    assert (tmp_path / "stock.html").read_bytes() == SF.PAGE_SRC.read_bytes()
