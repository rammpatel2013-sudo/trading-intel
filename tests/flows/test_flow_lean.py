"""Flow lean + 63-session calendar (trading_intel/flows/flow_lean.py), 2026-12-04."""

from __future__ import annotations

from datetime import date, timedelta

from trading_intel.flows import flow_lean as fl
from trading_intel.flows import vol_control_read as vcr

ASOF = date(2026, 12, 4)
W = {"normal": 1.0, "half": 0.45, "yearend": 0.75}


def _closes(n: int = 300, shocks: dict[int, float] | None = None) -> tuple[list[date], list[float]]:
    """n weekday closes ENDING on ASOF; shocks = {sessions before ASOF: return} (0 = ASOF itself)."""
    from trading_intel.timeutils import is_trading_session

    ds, d = [], ASOF
    while len(ds) < n:
        if is_trading_session(d) or d < date(2025, 1, 1) and d.weekday() < 5:
            ds.append(d)
        d -= timedelta(days=1)
    ds.reverse()
    shocks = shocks or {}
    cs, px = [], 6000.0
    for i in range(n):
        age = n - 1 - i
        px *= 1 + shocks.get(age, 0.004 if i % 2 else -0.0035)
        cs.append(px)
    return ds, cs


def test_slots_and_thanksgiving() -> None:
    assert fl.thanksgiving(2026) == date(2026, 11, 26)
    assert fl.slot_of(date(2026, 11, 27)) == "half"
    assert fl.slot_of(date(2026, 12, 24)) == "half"
    assert fl.slot_of(date(2026, 12, 28)) == "yearend"
    assert fl.slot_of(date(2027, 1, 4)) == "normal"
    assert fl.slot_of(date(2025, 7, 3)) == "half"        # Jul 4 2025 = Friday


def test_weights_measured_from_volume() -> None:
    ds, vols = [], []
    d = date(2018, 1, 2)
    while d < date(2026, 1, 1):
        if d.weekday() < 5:
            ds.append(d)
            sl = fl.slot_of(d)
            vols.append(100 * (0.4 if sl == "half" else 0.7 if sl == "yearend" else 1.0))
        d += timedelta(days=1)
    w = fl.weights_from_history(ds, vols)
    assert abs(w["half"] - 0.4) < 0.05 and abs(w["yearend"] - 0.7) < 0.08 and w["normal"] == 1.0
    assert fl.weights_from_history(ds[:30], vols[:30])["half"] == fl.WEIGHT_DEFAULT["half"]   # too few samples


def test_events_and_window() -> None:
    ev = fl.events(ASOF, date(2027, 3, 5))
    kinds = {k for v in ev.values() for k, _ in v}
    assert ("qopex", "quarterly OPEX") in ev["2026-12-18"]
    assert any(k == "qend" for k, _ in ev["2026-12-31"])
    assert {"vix", "opex", "mend"} <= kinds
    assert fl.support_window_end(ASOF) == date(2027, 1, 15)       # Thanksgiving -> January OPEX
    assert fl.support_window_end(date(2027, 2, 2)) == date(2027, 2, 19)


def test_effective_sessions_count_holiday_time_less() -> None:
    n, w = fl.effective(date(2026, 12, 18), date(2027, 1, 15), W)
    assert n == 18 and w < n


def test_calm_path_63_extends_read_unchanged() -> None:
    ds, cs = _closes()
    r = vcr.read(ds, cs)
    p63 = vcr.calm_path(ds, cs, 63)
    assert len(p63) == 63
    assert [x["flow_usd"] for x in p63[:21]] == [x["flow_usd"] for x in r["calm_month"]["path"]]


def test_layers_and_headline() -> None:
    ds, cs = _closes(300, {19: -0.045, 9: 0.046})
    vc = vcr.read(ds, cs)
    path = vcr.calm_path(ds, cs, 63)
    spot = cs[-1]
    cta = {"flips": [{"window": "1m", "flip": spot * 1.007, "now": "short"},
                     {"window": "12m", "flip": spot * 0.93, "now": "long"}],
           "key_moves": [{"move_pct": 2.0, "flow_usd": 4.7e9}, {"move_pct": -2.0, "flow_usd": -1.9e9}]}
    lines = [{"expiry": "2026-12-31", "strike": spot * 0.99, "cp": "P", "cust": 30000.0, "player": "year-end-put-whale"}]
    out = fl.assemble(ASOF, spot, 1.0, vc, path, cta, lines, {"vix": 21.7, "vix9d": 22.6}, W, 350e9)
    st = {x["key"]: (x["state"], x["score"]) for x in out["layers"]}
    assert st["cta"] == ("g", 1) and st["dealer"] == ("g", 1) and st["front"][0] == "a"
    assert out["score"] >= 2 and out["tone"][1] == "g" and "UP" in out["headline"]
    assert "1%" in out["gate"] and "2027" not in out["swing"] and "1/15" in out["swing"]
    assert len(out["calendar"]) == 63
    assert any(k == "out1m" for c in out["calendar"] for k, _ in c["tags"])
    hol = [c for c in out["calendar"] if c["date"] == "2026-12-24"][0]
    assert hol["w"] == 0.45


def test_red_gates_and_below_put_line() -> None:
    ds, cs = _closes()
    vc = vcr.read(ds, cs)
    spot = cs[-1]
    lines = [{"expiry": "2026-12-31", "strike": spot * 1.02, "cp": "P", "cust": 30000.0}]
    cta = {"flips": [{"window": "12m", "flip": spot * 0.99}],
           "key_moves": [{"move_pct": 2.0, "flow_usd": 1e9}, {"move_pct": -2.0, "flow_usd": -4e9}]}
    out = fl.assemble(ASOF, spot, 1.0, {**vc, "rv21": 31.0}, vcr.calm_path(ds, cs, 63), cta, lines,
                      {"vix": 21.0, "vix9d": 23.0}, W, 350e9)
    st = {x["key"]: x["state"] for x in out["layers"]}
    assert st == {**st, "dealer": "r", "cta": "r", "calm": "r", "front": "r"}
    assert out["score"] <= -2 and "DOWN" in out["headline"]


def test_strip_svg_static_and_survives_empty() -> None:
    ds, cs = _closes(300, {12: -0.045})
    vc = vcr.read(ds, cs)
    cal = fl.calendar(ASOF, vcr.calm_path(ds, cs, 63), vc["big_days"], W)
    pal = {k: "#000" for k in ("ink", "mut", "rule", "buy", "buy2", "out1", "out3", "opex", "hol")}
    svg = fl.strip_svg(cal, pal)
    assert svg.startswith("<svg") and "<script" not in svg and "-4.5%" in svg and "1/4" in svg and "stroke-dasharray" not in svg.split("-4.5%")[0][-10:]
    assert fl.strip_svg([], pal) == ""
    assert fl.vc_layer({}, [], 1.0)["state"] == "n"


def test_collect_uses_spy_scaled_when_spx_lags(monkeypatch):
    """SPX quotes are not refreshed every evening: collect() then reads SPY and scales levels by SPX / SPY."""
    from trading_intel.mcp import em_tools as em
    from trading_intel.positions import lines as pl

    ds, cs = _closes(300, {12: -0.045})
    spx_d, spx_c = ds[:-1], [c * 10.0 for c in cs[:-1]]                  # SPX one session behind
    monkeypatch.setattr(em, "_index_series", lambda s, sym, limit=0: (spx_d, spx_c) if sym == "SPX" else (ds, cs))
    seen = {}
    monkeypatch.setattr(em, "get_cta_levels", lambda s, i: seen.setdefault("cta", i) and {
        "flips": [{"window": "1m", "flip": cs[-1] * 1.01}],
        "key_moves": [{"move_pct": 2.0, "flow_usd": 4e9}, {"move_pct": -2.0, "flow_usd": -1e9}]})
    monkeypatch.setattr(pl, "big_lines", lambda s, d, symbol="SPX", top=8: {"date": "2026-12-03", "lines": [
        {"expiry": "2026-12-31", "strike": 7250.0, "cp": "P", "oi": 30000, "customer_position": 30000.0,
         "player": "year-end-put-whale"}]})

    class _R:
        def __init__(self, rows):
            self.rows = rows

        def first(self):
            return self.rows[0] if self.rows else None

        def all(self):
            return self.rows

    class _S:
        def execute(self, stmt, *a, **k):
            q = str(stmt)
            if "vix_data" in q:
                return _R([(ASOF, 21.67, 22.56)])
            return _R([(d, 1e8) for d in reversed(ds)])                    # SPY volume, newest first

    out = fl.collect(_S())
    assert out and seen["cta"] == "SPY" and out["index_used"] == "SPY" and abs(out["scale"] - 10.0) < 1e-6
    assert abs(out["spot"] - cs[-1] * 10.0) < 0.01 and out["asof"] == ASOF.isoformat()
    cta = next(x for x in out["layers"] if x["key"] == "cta")
    assert f"{cs[-1] * 10.1:,.0f}" in cta["value"]
    assert next(x for x in out["layers"] if x["key"] == "dealer")["state"] in ("g", "r")
