"""Tests for trade_safety (assemble) + safety_page (render) - 2026-12-03. Fixture = real 12/03 close numbers."""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

from trading_intel.market import trade_safety as ts

TODAY = date(2026, 12, 3)


def _inp(**over):
    inp = {
        "asof": "2026-12-03", "spot": 7406.41, "rv5": 10.4, "rv21": 31.4,
        "vc": {"exposure": 0.3186, "first_buy": "2026-12-07",
               "path": [{"date": "2026-12-04", "exposure": 0.3242}, {"date": "2026-12-07", "exposure": 0.377},
                        {"date": "2026-12-21", "exposure": 0.4377}, {"date": "2026-12-22", "exposure": 0.5365},
                        {"date": "2026-12-31", "exposure": 0.5775}],
               "big_days": [{"date": "2026-11-05", "move": -4.41, "leaves_1m": "2026-12-07"},
                            {"date": "2026-11-20", "move": -3.64, "leaves_1m": "2026-12-22"},
                            {"date": "2026-11-23", "move": 4.71, "leaves_1m": "2026-12-23"}]},
        "cta": {"score_100": 4.5}, "cta_sell": 7383.74, "cta_buy": 7688.62,
        "gamma": {"flip": 7382.64, "net": 51.6, "net_prev": 245.3},
        "week": {"line": 7380.0, "long_above": 7500.0, "long_below": 7345.0, "cone": [7291.5, 7513.3], "cone_day": "Fri"},
        "vix": {"vix": 18.46, "vix9d": 17.99, "vix3m": 20.3, "vvix": 88.15},
        "credit": {"now": 3.48, "peak": 3.77, "ago5": 3.63},
        "skew": {"now": 7.1, "prev": 5.44, "median": 5.4, "peak": 13.14},
        "corr": {"cor1m": 11.37, "pct": 0.49, "peak": 36.05},
        "breadth": {"pct_above_200": 60, "mcclellan_sum": -648.3, "mcclellan_osc": 15.2}, "bbl": 7060.07,
        "equity": {"color": "red", "score": -3, "streak": 10, "median_drawdown": -15.744, "pct_down_10": 64.93,
                   "nhnl_10d": -5.94, "recent": [{"date": "2026-12-02", "score": -3}, {"date": "2026-11-20", "score": -6}],
                   "votes": [{"means": "SPY vs its 50- and 200-day averages", "value": -1}]},
        "sqz": {"gex_pct": 18.7},
        "events": [{"d": "2026-12-04", "t": "08:30", "kind": "Data", "label": "Jobs report (Nov)"},
                   {"d": "2026-12-09", "t": "14:00", "kind": "Fed", "label": "FOMC decision 14:00"},
                   {"d": "2026-12-10", "t": "08:30", "kind": "Data", "label": "CPI (Nov)"},
                   {"d": "2026-12-18", "t": "16:00", "kind": "Expiry", "label": "SPX quarterly OPEX (quad witching)"}],
        "earnings": {"2026-12-09": ["AVGO", "ORCL"], "2026-12-10": ["COST"]},
    }
    inp.update(over)
    return inp


def test_today_reads_like_the_prototype():
    p = ts.assemble(_inp(), TODAY)
    assert [v["c"] for v in p["verdicts"]] == ["a", "a", "r"]
    assert p["counts"] == {"g": 3, "a": 6, "r": 1}
    assert p["verdicts"][0]["h"] == "Healing, not healed"
    assert p["key"] == 7382.64
    kinds = {x["kind"] for x in p["ladder"]}
    assert {"spot", "key", "up", "cone", "down"} <= kinds
    key = [x for x in p["ladder"] if x["kind"] == "key"][0]
    assert "CTA sell" in key["label"]  # 7,384 CTA flip sits on the gamma flip
    assert [h[2] for h in p["hist_big"]] == [False, False, True]  # post-shock + VIX 13 under realized
    assert p["hist_broken"][2][2] is True  # SqueezeMetrics GEX low
    assert p["calendar"][0]["d"] == "2026-12-04"
    assert any("Vol-control" in r["text"] for r in p["calendar"])


def test_short_gamma_turns_0dte_red_and_missing_data_is_grey():
    p = ts.assemble(_inp(spot=7300.0, vix=None, equity=None), TODAY)
    assert p["verdicts"][1]["c"] == "r"
    assert p["verdicts"][2]["c"] == "n"
    assert any(r["c"] == "n" and r["name"] == "Fear gauge" for r in p["checklist"])


def test_calm_market_is_green():
    calm = _inp(rv5=8.0, rv21=11.0, spot=7600.0, cta={"score_100": 40}, vc={"exposure": 0.8},
                corr={"cor1m": 10, "pct": 0.3, "peak": 12}, skew={"now": 5.0, "prev": 5.1, "median": 5.4, "peak": 5.6},
                breadth={"pct_above_200": 70, "mcclellan_sum": 400, "mcclellan_osc": 20},
                equity={"color": "green", "score": 4, "median_drawdown": -5, "pct_down_10": 20, "nhnl_10d": 30,
                        "recent": [], "votes": []}, events=[], earnings={})
    p = ts.assemble(calm, TODAY)
    assert [v["c"] for v in p["verdicts"]] == ["g", "g", "g"]
    assert [h[2] for h in p["hist_big"]] == [True, False, False]


def test_page_has_no_script_and_all_numbers():
    spec = importlib.util.spec_from_file_location("safety_page", Path(__file__).resolve().parents[2] / "scripts" / "safety_page.py")
    sp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sp)
    h = sp.render(ts.assemble(_inp(), TODAY))
    assert "<script" not in h
    for s in ("How safe to trade?", "7,383", "Healing, not healed", "Trade at half size", "Watch, don&#x27;t buy", "83%", "Jobs report"):
        assert s in h, s


def test_collect_maps_real_tool_outputs(monkeypatch):
    """collect() field mapping against trimmed copies of the real 12/03 MCP outputs (no DB)."""
    from datetime import date as d

    from trading_intel.api import breadth as br
    from trading_intel.market import week_map as wm
    from trading_intel.mcp import em_tools as em
    from trading_intel.mcp import equity_tools as eqt
    from trading_intel.mcp import extra_tools as et
    from trading_intel.mcp import tools as t
    from trading_intel.mcp import vol_tools as vt

    closes = [7300 + i for i in range(30)] + [7406.41]
    from trading_intel.market import prices

    monkeypatch.setattr(prices, "closes", lambda s, sym, n, day: {"rows": [(day, c) for c in closes], "day": day, "why": None})
    monkeypatch.setattr(em, "get_vol_control_flow", lambda s, i: {"vol_control_read": {
        "exposure_now": 0.3186, "calm_month": {"first_meaningful_buy": "2026-12-07",
                                               "path": [{"date": "2026-12-04", "exposure": 0.3242, "flow_usd": 1}]},
        "big_days": [{"date": "2026-11-20", "move_pct": -3.64, "leaves_1m": "2026-12-22", "leaves_3m": "x"}]}})
    monkeypatch.setattr(em, "get_cta_levels", lambda s, i: {"last": 7406.41, "score_100": 4.5, "flips": [
        {"window": "6m", "flip": 7383.74, "now": "long"}, {"window": "1m", "flip": 7688.62, "now": "short"},
        {"window": "12m", "flip": 6849.72, "now": "long"}]})
    monkeypatch.setattr(em, "get_earnings_calendar", lambda s, sym, days=0: {"events": [{"symbol": "AVGO", "date": "2026-12-09"}]})
    monkeypatch.setattr(t, "get_gamma_history", lambda s, sym, days=0: {"rows": [
        {"gex_flip": 7354.6, "gex_total": 245.3}, {"gex_flip": 7382.64, "gex_total": 51.6}]})
    monkeypatch.setattr(wm, "build_from_db", lambda s, w: {"found": True, "levels": {
        "line": {"strike": 7380.0}, "longs_above": {"strike": 7500.0}, "longs_below": {"strike": 7345.0}},
        "days": [{"label": "Thu 12/03", "cone": [7402.4, 7402.4]}, {"label": "Fri 12/04", "cone": [7291.5, 7513.3]}]})
    monkeypatch.setattr(et, "get_vix", lambda s, days=0: {"rows": [
        {"date": "2026-12-02", "vix": 18.38, "vix9d": 17.77, "vix3m": 20.25, "vvix": 86.9, "hy_oas": 3.48},
        {"date": "2026-12-03", "vix": 18.46, "vix9d": 17.99, "vix3m": 20.3, "vvix": 88.15, "hy_oas": None}]})
    monkeypatch.setattr(et, "get_iv_tenor", lambda s, **k: {"rows": [{"rr_25d": 0.131}, {"rr_25d": 0.0544}, {"rr_25d": 0.0711}]})
    monkeypatch.setattr(et, "get_squeezemetrics", lambda s, days=0: {"latest": {"gex_pctile": 18.65}})
    monkeypatch.setattr(vt, "get_implied_correlation", lambda s, days=0: {"cor1m": 11.37, "cor1m_pctile": 0.49,
                                                                         "series": [{"cor1m": 36.05}, {"cor1m": 11.37}]})
    monkeypatch.setattr(br, "build_breadth", lambda s: {"found": True, "pct_above_200": 60, "mcclellan_sum": -648.3,
                                                        "mcclellan_osc": 15.2, "bull_bear_line": 7060.07})
    monkeypatch.setattr(eqt, "equity_gate", lambda s, n: {"found": True, "color": "red", "score": -3, "votes": [],
                                                          "numbers": {"median_drawdown": -15.7, "pct_down_10": 64.9, "nhnl_10d": -5.9},
                                                          "recent": [{"date": "2026-12-02", "color": "red", "score": -3}]})

    class _S:  # earnings big-name query: no market caps in this fake session
        def execute(self, *a, **k):
            class R:
                def scalar(self):
                    return None
            return R()

    inp = ts.collect(_S(), TODAY)
    assert inp["vc"]["exposure"] == 0.3186 and inp["cta_sell"] == 7383.74 and inp["cta_buy"] == 7688.62
    assert inp["gamma"]["flip"] == 7382.64 and inp["week"]["cone"] == [7291.5, 7513.3] and inp["week"]["cone_day"] == "Fri"
    assert inp["vix"]["vix"] == 18.46 and inp["credit"]["now"] == 3.48
    assert round(inp["skew"]["now"], 2) == 7.11 and inp["sqz"]["gex_pct"] == 18.65
    assert inp["equity"]["streak"] == 1 and inp["bbl"] == 7060.07
    p = ts.assemble(inp, TODAY)
    assert p["verdicts"][2]["c"] == "r" and p["key"] == 7382.64
    assert [s["name"] for s in inp["sources"] if not s["ok"]] == ["big-name earnings", "repair checklist", "regime score",
                                                                  "swing go/no-go (FRED + S&P)"]


def test_missing_leave_date_and_vote_value_do_not_crash():
    """2026-12-10: get_trade_safety crashed ('>' NoneType vs str) on a big day with leaves_1m=None."""
    inp = _inp()
    inp["vc"]["big_days"].append({"date": "2026-11-28", "move": -2.1, "leaves_1m": None})
    inp["equity"]["votes"].append({"means": "stocks up 25% vs down 25%", "value": None})
    p = ts.assemble(inp, TODAY)
    assert p


def test_no_close_yet_is_never_normal_size_nor_an_older_price():
    """12/22 evening: 12/21's 7,349 stood as "SPX now" and dealers read long gamma; the close was 7,318, under the flip."""
    inp = {"sources": [], "asof": "2026-12-22", "price_why": "no SPX close stored for 12/22 (newest is 12/21)",
           "gamma": {"flip": 7318.72, "net": 147.0}, "vix": {"vix": 17.4, "vix9d": 15.0, "vix3m": 20.1}}
    p = ts.assemble(inp, date(2026, 12, 22))
    o = p["verdicts"][1]
    assert o["c"] == "n" and o["h"] == "Data not ready" and "newest is 12/21" in o["s"] and p["spot"] is None
    q = ts.assemble({**inp, "spot": 7318.07}, date(2026, 12, 22))
    assert q["verdicts"][1]["c"] == "r" and "short gamma" in q["verdicts"][1]["s"] and "under the gamma flip 7,319" in q["verdicts"][0]["s"]
