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
    assert '"unusual","whales","stock",' in ck and "window.cockpitOpenStock" in ck
    un = (ROOT / "scripts" / "cvxmap" / "unusual_page.html").read_text(encoding="utf-8")
    assert "cockpitOpenStock" in un


def test_copy_page(tmp_path, monkeypatch):
    monkeypatch.setattr(SF, "DIR", tmp_path / "stock")
    SF.copy_page()
    assert (tmp_path / "stock.html").read_bytes() == SF.PAGE_SRC.read_bytes()


# ---------------------------------------------------------------- v2 (all names with options data, 2026-12-10)
def test_merge_h4_dedupes_new_wins_and_trims():
    from datetime import date
    old = [["2026-06-01 09:30", 1, 1, 1, 1, 1], ["2026-12-08 13:30", 5, 5, 5, 5, 5]]
    new = [["2026-12-08 13:30", 6, 6, 6, 6, 6], ["2026-12-09 09:30", 7, 7, 7, 7, 7]]
    out = SF.merge_h4(old, new, date(2026, 12, 9), days=30)
    assert [b[0] for b in out] == ["2026-12-08 13:30", "2026-12-09 09:30"]
    assert out[0][1] == 6
    assert SF.merge_h4([], [], date(2026, 12, 9)) == []


def test_h4_from_is_incremental():
    from datetime import date
    d = date(2026, 12, 9)
    assert SF.h4_from([], d) == date(2026, 6, 2)                      # full window (190 days)
    assert SF.h4_from([["2026-12-08 13:30"]], d) == date(2026, 12, 5)  # 3 days back from the last bar
    assert SF.h4_from([["2025-01-01 09:30"]], d) == date(2026, 6, 2)   # never older than the window
    assert SF.h4_from([["bad"]], d) == date(2026, 6, 2)


def test_rate_limiter_spaces_calls():
    t = [100.0]
    slept = []

    def clock():
        return t[0]

    def sleep(x):
        slept.append(x)
        t[0] += x

    lim = SF.RateLimiter(300, clock=clock, sleep=sleep)              # 0.2 s apart
    for _ in range(4):
        lim.wait()
    assert slept == [0.2, 0.2, 0.2] or [round(x, 6) for x in slept] == [0.2, 0.2, 0.2]
    t[0] += 5                                                         # idle: no catch-up burst beyond one slot
    assert lim.wait() == 0


def test_pick_names_and_chunks():
    uni = {"AAA": False, "BBB": True, "CCC": True, "DDD": False}
    assert SF.pick_names(uni) == ["AAA", "BBB", "CCC", "DDD"]
    assert SF.pick_names(uni, limit=2) == ["BBB", "CCC"]               # liquid first
    assert SF.pick_names(uni, symbols=["ddd", "zzz"]) == ["DDD"]
    assert SF.chunks(list("abcde"), 2) == [["a", "b"], ["c", "d"], ["e"]]


def _fake_build(monkeypatch, tmp_path, chunk, **kw):
    from contextlib import contextmanager
    from datetime import date

    uni = {f"S{i:02d}": i % 3 == 0 for i in range(10)}
    monkeypatch.setattr(SF, "DIR", tmp_path / "stock")
    monkeypatch.setattr(SF, "latest_day", lambda s: date(2026, 12, 9))
    monkeypatch.setattr(SF, "universe", lambda s, d, w: uni)
    monkeypatch.setattr(SF, "read_chunk", lambda s, part, d: {"part": part})
    monkeypatch.setattr(SF, "copy_page", lambda: None)

    def one(sym, liq, G, H4, day):
        assert sym in G["part"]
        i = int(sym[1:])
        (SF.DIR / f"{sym}.json").write_text("{}", encoding="utf-8")
        return ({"s": sym, "liq": liq, "fwn": i % 3, "r1": i, "pk": False}, None, [(1.0, float(i))], [])

    monkeypatch.setattr(SF, "one_symbol", one)

    @contextmanager
    def sf():
        yield None

    idx = SF.build(sf, h4=False, write_db=False, chunk=chunk, **kw)
    idx.pop("built")
    return idx


def test_chunked_build_equals_one_pass(monkeypatch, tmp_path):
    a = _fake_build(monkeypatch, tmp_path / "a", chunk=3)
    b = _fake_build(monkeypatch, tmp_path / "b", chunk=100)
    assert a == b
    assert len(a["screen"]) == 10 and a["n_liq"] == 4 and a["record"]["two"]["n"] == 10


def test_partial_run_keeps_the_rest_of_the_index(monkeypatch, tmp_path):
    full = _fake_build(monkeypatch, tmp_path, chunk=4)
    part = _fake_build(monkeypatch, tmp_path, chunk=4, symbols=["S01"])
    assert [x["s"] for x in part["screen"]] == [x["s"] for x in full["screen"]]
    assert part["record"] == full["record"]


def test_page_has_liquid_chip_on_by_default():
    page = (ROOT / "scripts" / "cvxmap" / "stock_page.html").read_text(encoding="utf-8")
    assert '["liq","Liquid only' in page and 'new Set(["liq"])' in page


def test_dumps_writes_strict_json_without_nan():
    """2026-12-10: the screener carried bare NaN (cvv / dt / st / set) and the page could not load it."""
    import datetime as _dt
    import json as _json

    import numpy as np
    import pandas as pd

    obj = {"screen": [{"s": "MU", "cvv": float("nan"), "dt": np.nan, "st": pd.NaT, "set": float("inf"),
                       "fib": 0.03, "n": 3, "ok": True, "day": _dt.date(2026, 12, 9)}],
           "bars": [[1.0, float("nan")], (np.float64("nan"), 2)]}
    text = SF.dumps(obj)
    assert "NaN" not in text and "Infinity" not in text
    back = _json.loads(text)
    row = back["screen"][0]
    assert row["cvv"] is None and row["dt"] is None and row["st"] is None and row["set"] is None
    assert row["fib"] == 0.03 and row["n"] == 3 and row["ok"] is True and row["day"] == "2026-12-09"
    assert back["bars"] == [[1.0, None], [None, 2]]


# ---------------------------------------------------------------- 12/11: PICK replaces MOD-like on the Stock tab
def test_ai_list_ignores_mod_like_score():
    screen = [{"s": "MOD8", "mod": 8, "r1": 0.2}, {"s": "PK", "pk": True, "r1": 0.1}]
    assert SF.screen_filter_ai(screen, [], cap=5) == ["PK"]


def test_stock_page_uses_pick_not_mod_like():
    page = (ROOT / "scripts" / "cvxmap" / "stock_page.html").read_text(encoding="utf-8")
    assert '["mod","MOD-like 6+"' not in page and '["pk","PICK"]' in page
    assert 'localStorage.getItem("stk_uf")' in page and "PICK only" in page and "MOD-like 6+" in page


def test_unusual_page_live_and_explore_subtabs():
    un = (ROOT / "scripts" / "cvxmap" / "unusual_page.html").read_text(encoding="utf-8")
    assert 'data-t="live"' in un and 'data-t="hist"' in un and "function drawLive" in un
    assert "parent.cockpitOpenStock" in un and 'class="bdg x"' not in un and "MOD-LIKE" not in un


def test_vn_series_keeps_stored_sessions_only():
    """2026-12-19: the page's near-vanna strip = sessions with a stored reading, newest last, z + room flag."""
    import pandas as pd

    cs = pd.DataFrame({"date": pd.to_datetime(["2026-12-15", "2026-12-16", "2026-12-17"]),
                       "vn_near_oi": [12.5, None, 3.25], "vn_z": [0.4, None, -1.2], "vn_room": [False, None, True]})
    assert SF.vn_series(cs) == [["2026-12-15", 0.4, 0, 12.5], ["2026-12-17", -1.2, 1, 3.25]]
    assert SF.vn_series(pd.DataFrame({"date": []})) == []
