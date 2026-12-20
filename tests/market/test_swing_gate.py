"""Swing Go/No-Go (trading_intel/market/swing_gate.py) - 2026-12-10. Frozen rules from the pre-registered back-test."""
from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path

from trading_intel.market import swing_gate as sg
from trading_intel.market import trade_safety as ts

TODAY = date(2026, 12, 10)


def _daily(n: int, f, end: date = date(2026, 12, 9)) -> list[tuple[str, float]]:
    """n calendar days ending ``end``, weekdays only, value f(i) with i = 0 oldest."""
    out, d = [], end - timedelta(days=n)
    i = 0
    while d <= end:
        if d.weekday() < 5:
            out.append((d.isoformat(), float(f(i))))
            i += 1
        d += timedelta(days=1)
    return out


def _weekly(n: int, f, end: date = date(2026, 12, 5)) -> list[tuple[str, float]]:
    return [((end - timedelta(weeks=n - 1 - i)).isoformat(), float(f(i))) for i in range(n)]


def _monthly(vals: list[float], end: date = date(2026, 11, 1)) -> list[tuple[str, float]]:
    out, y, m = [], end.year, end.month
    for v in reversed(vals):
        out.append((date(y, m, 1).isoformat(), float(v)))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def _calm_inp(trend_up: bool = True, **over) -> dict:
    """Today-like: curve positive after an inversion (C1 on), everything else calm."""
    t10 = _daily(800, lambda i: -0.5 if i < 300 else 0.6)
    spx = _daily(420, (lambda i: 6000 + 3 * i) if trend_up else (lambda i: 7400 - 2 * i if i > 250 else 7000 + i))
    inp = {"series": {
        "T10Y3M": t10, "DGS10": _daily(30, lambda i: 4.3), "DTB3": _daily(30, lambda i: 3.7),
        "SAHMREALTIME": _monthly([0.0] * 20), "UNRATE": _monthly([4.0] * 20),
        "ICSA": _weekly(80, lambda i: 200000), "IC4WSA": _weekly(80, lambda i: 200000),
        "NFCI": _weekly(60, lambda i: -0.4), "STLFSI4": _weekly(60, lambda i: -0.8),
        "BAA10Y": _daily(400, lambda i: 1.5)},
        "hy": _daily(400, lambda i: 3.6), "hyg": _daily(420, lambda i: 80.0), "ief": _daily(420, lambda i: 95.0),
        "spx": spx, "spy": [(d, v / 10) for d, v in spx]}
    inp.update(over)
    return inp


def test_verdict_table_is_the_frozen_rule():
    assert sg.verdict(0, True) == ("GO", "GO")
    assert sg.verdict(1, True) == ("GO", "GO")
    assert sg.verdict(2, True) == ("SMALL", "SMALL_UP")
    assert sg.verdict(1, False) == ("SMALL", "SMALL_DN")
    assert sg.verdict(2, False) == ("NO", "NO")
    assert sg.verdict(5, False) == ("NO", "NO")
    assert sg.verdict(0, None) == ("NO DATA", "base")
    assert [sg.regime_of(i) for i in (0, 1, 2, 3)] == ["EXPANSION", "EXPANSION", "LATE CYCLE", "RECESSION RISK"]


def test_sahm_from_unrate():
    un = _monthly([4.0] * 14 + [4.3, 4.6, 4.9])
    assert round(sg.sahm_from_unrate(un), 2) == 0.6
    assert sg.sahm_from_unrate(un[:5]) is None


def test_today_like_state_is_small_trend_down_with_all_cross_checks_agreeing():
    g = sg.build(_calm_inp(trend_up=False), TODAY)
    assert g["verdict"] == "SMALL" and g["case"] == "SMALL_DN" and g["c"] == "a"
    assert g["score"] == 1 and g["rows"][0]["on"] is True and all(r["on"] is False for r in g["rows"][1:])
    assert g["xc"]["bad"] == 0 and g["xc"]["ok"] == 7  # curve, Sahm, claims, HY, HYG/IEF, St Louis, SPY
    assert any("200-day" in f and f.startswith("→ GO") for f in g["flips"])
    assert "15% chance" in g["odds_line"] and [b for b in g["bars"] if b["now"]][0]["p60"] == 15.1


def test_go_and_no():
    assert sg.build(_calm_inp(trend_up=True), TODAY)["verdict"] == "GO"
    bad = _calm_inp(trend_up=False)
    bad["series"]["SAHMREALTIME"] = _monthly([0.0] * 19 + [0.6])
    bad["series"]["NFCI"] = _weekly(60, lambda i: 0.3)
    bad["series"]["STLFSI4"] = _weekly(60, lambda i: 0.5)
    g = sg.build(bad, TODAY)
    assert g["verdict"] == "NO" and g["score"] == 3 and g["regime"] == "RECESSION RISK" and g["c"] == "r"


def test_claims_and_credit_fire():
    inp = _calm_inp()
    inp["series"]["ICSA"] = _weekly(80, lambda i: 200000 if i < 70 else 260000)
    inp["series"]["IC4WSA"] = _weekly(80, lambda i: 1)  # wrong publisher number -> ⚠ on the math check
    inp["series"]["BAA10Y"] = _daily(400, lambda i: 1.5 if i < 250 else 2.2)
    g = sg.build(inp, TODAY)
    c3, c4 = g["rows"][2], g["rows"][3]
    assert c3["on"] is True and c3["xc"][0]["ok"] is False
    assert c4["on"] is True and [x["ok"] for x in c4["xc"]] == [False, False]  # HY + HYG/IEF still calm -> ⚠
    assert g["xc"]["bad"] == 3


def test_missing_and_stale_data():
    inp = _calm_inp()
    inp["series"].pop("NFCI")
    inp["series"]["ICSA"] = _weekly(80, lambda i: 200000, end=date(2026, 10, 1))
    g = sg.build(inp, TODAY)
    assert g["rows"][4]["on"] is None and g["known"] == 4 and "without data" in g["sub"]
    assert g["rows"][2]["stale"] is True and "Jobless claims" in g["stale"]
    assert sg.build({"series": {}}, TODAY)["verdict"] == "NO DATA"


def test_page_block_and_assemble_wiring():
    inp = {"asof": "2026-12-09", "spot": 7258.0, "swing_gate": _calm_inp(trend_up=False)}
    p = ts.assemble(inp, TODAY)
    assert p["swing_gate"]["verdict"] == "SMALL"
    assert p["swing"][0]["k"] == "Tested Go/No-Go: SMALL"
    spec = importlib.util.spec_from_file_location("safety_page", Path(__file__).resolve().parents[2] / "scripts" / "safety_page.py")
    sp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sp)
    h = sp.render(p)
    assert "<script" not in h
    for s in ("Swing Go/No-Go", "✱ matches", "Recession checks 1 of 5", "SMALL · trend down, economy fine (now)", "FIRES"):
        assert s in h, s
    assert sp.gate_html(None) == ""


def test_dix_warning_line_is_display_only():
    """2026-12-10: SqueezeMetrics' DIX warning - fires at DIX <= 40% with the S&P within 2% of its high, never
    changes the verdict or the score."""
    base = sg.build(_calm_inp(), TODAY)
    assert base["dix_row"]["on"] is None and base["dix_row"]["val"] == "no data"
    warn = sg.build(_calm_inp(dix=_daily(400, lambda i: 0.45 if i < 280 else 0.38)), TODAY)
    d = warn["dix_row"]
    assert d["on"] is True and d["tested"] is False and "not in the score" in d["plain"]
    assert (warn["verdict"], warn["score"]) == (base["verdict"], base["score"])
    # same DIX, S&P 10% under its high -> no warning
    far = sg.build(_calm_inp(trend_up=False, dix=_daily(400, lambda i: 0.38)), TODAY)
    assert far["dix_row"]["on"] is False and "not near its high" in far["dix_row"]["plain"]
    quiet = sg.build(_calm_inp(dix=_daily(400, lambda i: 0.46)), TODAY)["dix_row"]
    assert quiet["on"] is False and quiet["pct"] == 100.0


def test_dix_line_on_the_page():
    p = ts.assemble({"asof": "2026-12-09", "spot": 7258.0,
                     "swing_gate": _calm_inp(dix=_daily(400, lambda i: 0.38))}, TODAY)
    spec = importlib.util.spec_from_file_location("safety_page", Path(__file__).resolve().parents[2] / "scripts" / "safety_page.py")
    sp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sp)
    h = sp.render(p)
    for s in ("Dark-pool buying (DIX)", "WARNING", "not tested · not in the score", "38.0%"):
        assert s in h, s


# ---------------------------------------------------------------- 2026-12-19 equal-weight breadth (RSP + QQEW)
def _ew(up: bool, flip_today: bool = False) -> list[tuple[str, float]]:
    """~290 sessions flat at 100, then the last two bars: above (105, 106) / under (95, 94) its 200-day when ``up`` /
    not; ``flip_today`` = the other side yesterday, so the state changes on the last bar only."""
    base = _daily(420, lambda i: 100.0)
    hi, lo = [105.0, 106.0], [95.0, 94.0]
    tail = ([lo[0], hi[1]] if up else [hi[0], lo[1]]) if flip_today else (hi if up else lo)
    vals = [100.0] * (len(base) - 2) + tail
    return [(d, v) for (d, _), v in zip(base, vals)]


def test_narrow_breadth_turns_go_into_small():
    broad = sg.build(_calm_inp(rsp=_ew(True), qqew=_ew(True)), TODAY)
    assert broad["verdict"] == "GO" and broad["breadth_row"]["on"] is True
    assert any(f.startswith("→ SMALL if RSP or QQEW") for f in broad["flips"])
    narrow = sg.build(_calm_inp(rsp=_ew(True), qqew=_ew(False)), TODAY)
    b = narrow["breadth_row"]
    assert (narrow["verdict"], narrow["case"], narrow["c"]) == ("SMALL", "SMALL_NARROW", "a")
    assert b["on"] is False and b["lagging"] == ["QQEW"] and "Narrow" in b["plain"]
    assert "average stock is lagging" in narrow["head"] and "(2008–2026)" in narrow["odds_line"]
    assert narrow["flips"][0].startswith("→ GO when QQEW close back above")
    assert [x for x in narrow["bars"] if x["now"]][0]["p60"] == 23.1
    assert narrow["score"] == broad["score"]   # breadth is not a recession check


def test_breadth_never_changes_non_go_or_missing_data():
    assert sg.verdict(1, True, None) == ("GO", "GO")
    assert sg.verdict(2, True, False) == ("SMALL", "SMALL_UP")
    assert sg.verdict(1, False, False) == ("SMALL", "SMALL_DN")
    assert sg.verdict(3, False, True) == ("NO", "NO")
    g = sg.build(_calm_inp(), TODAY)   # no RSP / QQEW -> row NO DATA, verdict as before
    assert g["verdict"] == "GO" and g["breadth_row"]["on"] is None and g["breadth_alert"] is None
    old = sg.build(_calm_inp(rsp=[(d, v) for d, v in _ew(False) if d < "2026-11-20"], qqew=_ew(False)), TODAY)
    assert old["breadth_row"]["stale"] is True and old["verdict"] == "GO" and "Equal-weight breadth" in old["stale"]


def test_breadth_alert_only_on_a_flip():
    same = sg.build(_calm_inp(rsp=_ew(True), qqew=_ew(False)), TODAY)
    assert same["breadth_row"]["flipped"] is False and same["breadth_alert"] is None
    went_narrow = sg.build(_calm_inp(rsp=_ew(True), qqew=_ew(False, flip_today=True)), TODAY)
    a = went_narrow["breadth_alert"]
    assert went_narrow["breadth_row"]["was"] is True and went_narrow["breadth_row"]["on"] is False
    assert a and "NARROW" in a and "QQEW" in a and "SMALL instead of GO" in a
    went_broad = sg.build(_calm_inp(rsp=_ew(True), qqew=_ew(True, flip_today=True)), TODAY)
    assert went_broad["breadth_row"]["on"] is True and "BROAD" in went_broad["breadth_alert"]


def test_breadth_row_on_the_page():
    p = ts.assemble({"asof": "2026-12-09", "spot": 7258.0,
                     "swing_gate": _calm_inp(rsp=_ew(True), qqew=_ew(False))}, TODAY)
    spec = importlib.util.spec_from_file_location("safety_page", Path(__file__).resolve().parents[2] / "scripts" / "safety_page.py")
    sp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sp)
    h = sp.render(p)
    for s in ("Equal-weight breadth", "NARROW", "Recession checks + trend + breadth",
              "SMALL · S&amp;P up, average stock lagging (2008–2026) (now)", "average stock lagging"):
        assert s in h, s
