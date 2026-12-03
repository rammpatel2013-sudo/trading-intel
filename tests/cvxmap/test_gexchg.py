"""gexchg.py (2026-12-02): TEST GB1 building strike + zero gamma + nightly score. Synthetic data, made-up numbers."""
import importlib.util
import json
from pathlib import Path

_F = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "test_cockpit" / "gexchg.py"
_s = importlib.util.spec_from_file_location("gexchg_under_test", _F)
gx = importlib.util.module_from_spec(_s)
_s.loader.exec_module(gx)


def _live(m, spot, vols, oi=None, day="2026-12-03"):
    """vols: {k: (cV, pV)}; flat IV, 0DTE clock."""
    rows = []
    for k, (cv, pv) in vols.items():
        co, po = (oi or {}).get(k, (1000, 1000))
        rows.append({"k": k, "cOI": co, "pOI": po, "cV": cv, "pV": pv, "cIV": 0.12, "pIV": 0.12})
    T = max(1, 960 - m) / (365 * 1440)
    return {"ts": "%sT%02d:%02d:04" % (day, m // 60, m % 60), "SPX": {"rows": rows, "spot": spot, "T_greeks": T, "iv": 0.12, "step": 5}}


def _ks():
    return [7350.0 + 5 * i for i in range(21)]


def test_building_strike_is_where_new_contracts_pile_up():
    eng = gx.GB1()
    for i in range(8):
        m = 600 + i
        vols = {k: (100.0 + i, 100.0 + i) for k in _ks()}
        vols[7405.0] = (100.0 + 400 * i, 100.0)          # heavy new call volume at 7405
        assert eng.add(eng.frame(_live(m, 7400.0, vols))) is True
    f = eng.feed()
    assert f["k"] == 7405.0 and f["dist"] == 5.0
    w5 = [x for x in f["win"] if x["w"] == 5][0]
    assert w5["new"] > 0
    assert "7405" in f["read"] and "above" in f["read"]


def test_split_new_plus_repricing_equals_total():
    eng = gx.GB1()
    a = eng.frame(_live(600, 7400.0, {7400.0: (1000.0, 800.0)}))
    b = eng.frame(_live(605, 7410.0, {7400.0: (1500.0, 900.0)}))
    new, rep = eng.split(b, a, 7400.0)
    cV, pV, gc, gp = b["v"][7400.0]
    cV0, pV0, gc0, gp0 = a["v"][7400.0]
    total = (gc * cV + gp * pV) - (gc0 * cV0 + gp0 * pV0)
    assert abs(new + rep - total) < 1e-9
    assert abs(new - (gc * 500 + gp * 100)) < 1e-9
    assert rep < 0                                         # price moved 10 pts away: gamma at 7400 fell


def test_same_pull_twice_is_ignored_and_day_change_resets():
    eng = gx.GB1()
    fr = eng.frame(_live(600, 7400.0, {7400.0: (10.0, 10.0)}))
    assert eng.add(fr) is True
    assert eng.add(eng.frame(_live(600, 7400.0, {7400.0: (10.0, 10.0)}))) is False
    assert eng.add(eng.frame(_live(601, 7400.0, {7400.0: (10.0, 10.0)}, day="2026-12-04"))) is True
    assert len(eng.hist) == 1


def test_zero_gamma_between_put_heavy_below_and_call_heavy_above():
    rows = [{"k": k, "cOI": (5000 if k >= 7400 else 0), "pOI": (5000 if k < 7400 else 0), "cIV": 0.12, "pIV": 0.12} for k in _ks()]
    z = gx.zero_gamma(rows, 7400.0, 3 / (365 * 24), 0.12, 5.0)
    assert z is not None and 7390 <= z <= 7410


def test_bad_frames_return_none():
    eng = gx.GB1()
    assert eng.frame({}) is None
    assert eng.frame({"ts": "2026-12-03T10:00:00", "SPX": {"rows": [], "spot": 7400}}) is None
    assert eng.add(None) is False


def test_step_writes_feed_and_day_log(tmp_path):
    data, out = tmp_path / "data", tmp_path / "data" / "test"
    data.mkdir()
    eng = gx.GB1()
    for i in range(7):
        vols = {k: (100.0, 100.0) for k in _ks()}
        vols[7395.0] = (100.0, 100.0 + 300 * i)
        (data / "live.json").write_text(json.dumps(_live(600 + i, 7400.0, vols)), encoding="utf-8")
        gx.step(eng, str(data), str(out))
    feed = json.loads((out / "gexchg_live.json").read_text(encoding="utf-8"))
    assert feed["k"] == 7395.0 and feed["rule"] == "gb1-v0"
    rows = (out / "gexchg_20261203.ndjson").read_text(encoding="utf-8").strip().splitlines()
    assert len(rows) == 7 and json.loads(rows[-1])["k"] == 7395.0


def test_step_ignores_outside_market_hours(tmp_path):
    data, out = tmp_path / "data", tmp_path / "data" / "test"
    data.mkdir()
    (data / "live.json").write_text(json.dumps(_live(8 * 60, 7400.0, {7400.0: (1.0, 1.0)})), encoding="utf-8")
    assert gx.step(gx.GB1(), str(data), str(out)) is None
    assert not (out / "gexchg_live.json").exists()


def _rows_path(prices, k, m0=580):
    return [{"m": m0 + i, "s": float(p), "k": k} for i, p in enumerate(prices)]


def test_score_reach_and_hold_on_a_pinned_path():
    # price drifts from 7390 up to 7400 and sits there: the building strike 7400 is reached and holds
    prices = [7390 + min(10, i * 0.5) for i in range(400)]
    sc = gx.score_rows(_rows_path(prices, 7400.0))
    assert sc["scored"] is True
    assert sc["reach_top"] > sc["reach_oth"]
    assert sc["hold_top"] >= sc["hold_oth"]


def test_score_no_look_ahead_needs_15_minutes():
    sc = gx.score_rows(_rows_path([7400.0] * 10, 7405.0, m0=600))
    assert sc["scored"] is False and sc["pass"] is False


def test_scoreboard_verdict_after_ten_days(tmp_path):
    out = tmp_path / "test"
    out.mkdir()
    prices = [7390 + min(10, i * 0.5) for i in range(400)]
    for d in range(10):
        with open(out / ("gexchg_202612%02d.ndjson" % (d + 1)), "w", encoding="utf-8") as fh:
            for r in _rows_path(prices, 7400.0):
                fh.write(json.dumps(r) + "\n")
    b = gx.write_scoreboard(str(out))
    assert b["scored"] == 10
    assert b["verdict"] in ("alerts ON", "alerts stay OFF")
    assert (out / "scores" / "gb1_scoreboard.json").exists()
