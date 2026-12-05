"""switches.py (2026-12-04): range / VIX9D-VIX / wing-speed switches fed by wide_feed. Synthetic pulls only."""
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cvx_live as L          # noqa: E402
import switches as S          # noqa: E402
import wide_feed as W         # noqa: E402
from test_wide_feed import make_rec  # noqa: E402


def _books(ts="2026-11-06T10:35:00", spot=7400.0):
    rec = make_rec(ts=ts, spot=spot)
    now = datetime.datetime.fromisoformat(ts)
    d = L.decode(rec)["SPX"]
    return W.expiry_books("SPX", d, now.date(), now), d


def test_pick_wing_is_the_3pct_put_in_the_5_day_expiry():
    books, d = _books()
    w = S.pick_wing(books, d["spot"])
    assert w and w["dte"] == 5 and 0.025 <= w["otm"] <= 0.035
    assert w["prem"] > 0          # synthetic skew: OTM puts carry +3 vol points over ATM
    assert S.pick_wing([b for b in books if b[1] < 3], d["spot"]) is None


def test_range_counts_the_gap_from_the_prior_close():
    r = S.range_read([7400, 7420, 7380], 7450)
    assert r["pct"] == round((7450 - 7380) / 7450 * 100, 2) and r["level"] == "a"
    assert S.range_read([7400, 7420, 7390], 7405)["level"] == "g"
    assert S.range_read([7400, 7480, 7380], 7400)["level"] == "r"      # 1.35% true range
    assert S.range_read([7400, 7460], None)["from_prev"] is False
    assert S.range_read([], 7400)["level"] == "n"


def test_changes_and_wing_read_fixed_lines_then_z():
    ser = [(570 + m, 2.0 + (0.1 * m if m > 60 else 0)) for m in range(0, 120)]
    ch = S.changes(ser)
    assert ch and abs(ch[-1] - 3.0) < 0.01
    w = S.wing_read(ser, {}, "2026-12-04", True)
    assert w["chg30"] == 3.0 and w["level"] == "r" and w["z"] is None and w["friday"]
    calm = {f"2026-11-{d:02d}": [0.0, 0.2, -0.2, 0.1, -0.1, 0.3] * 10 for d in (20, 23, 24, 25)}
    wz = S.wing_read(ser, calm, "2026-12-04", False)
    assert wz["z"] and wz["z"] > S.Z_RED and wz["hist_days"] == 4


def test_tracker_payload_worst_level_and_lean(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "DATA", str(tmp_path))
    tr = S.Tracker("20261106")
    books, d = _books()
    for m in range(0, 40):
        t = "%02d:%02d" % divmod(570 + m, 60)
        tr.observe(t, 7400 + m, S.pick_wing(books, d["spot"]))
    (tmp_path / "flowtab.json").write_text(json.dumps({"lean": {"asof": "2026-11-05", "spot": 7390.0,
                                                                 "headline": "Rule-following funds lean UP",
                                                                 "tone": ["lean up", "g"]}}), encoding="utf-8")
    (tmp_path / "live.json").write_text(json.dumps({"VIXR": {"idx": {"VIX9D": 22.6, "VIX": 21.7}}}), encoding="utf-8")
    now = datetime.datetime(2026, 11, 6, 10, 10)
    out = S.write(tr, now)
    assert out["range"]["prev"] == 7390.0 and out["r9d"]["level"] == "a" and out["level"] in ("a", "r")
    assert out["label"] in ("WATCH", "STRESS") and out["lean"]["headline"].endswith("UP")
    assert json.loads((tmp_path / "switches_live.json").read_text(encoding="utf-8"))["asof"] == "10:10"
    assert S.due(tr, "10:10") is False and S.due(tr, "10:15") is True


def test_bank_keeps_whole_days_only(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "DATA", str(tmp_path))
    tr = S.Tracker("20261106")
    w = {"prem": 2.0, "e": "x", "dte": 5, "k": 7200, "iv": .2, "atm": .18, "mid": 3.0}
    for m in range(0, 30):
        tr.observe("%02d:%02d" % divmod(570 + m, 60), 7400, w)
    assert S.bank(tr) == 0 and not (tmp_path / S.HIST).exists()
    tr2 = S.Tracker("20261106")
    for m in range(0, 390):
        tr2.observe("%02d:%02d" % divmod(570 + m, 60), 7400, w)
    assert S.bank(tr2) > 20 and "2026-11-06" in json.loads((tmp_path / S.HIST).read_text(encoding="utf-8"))


def test_wide_feed_feeds_the_tracker(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "DATA", str(tmp_path))
    day = W.Day("20261106")
    assert day.feed(make_rec(ts="2026-11-06T10:35:00"))
    assert day.sw is not None and day.sw.rows and day.sw.rows[-1][2]["dte"] == 5
