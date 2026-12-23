"""Exposure snapshot (2026-12-20): zones, agreement, schedule, rebuild, story - pure parts, no browser."""

import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))

import exposure_snap as E  # noqa: E402
import exposure_snap_read as R  # noqa: E402

# Net vanna $M off Mithil's 12/17 14:03 screenshot (Exposure - By greek - Vanna - Net - 0DTE)
SPX_1217 = [(7270, 4.3), (7265, 6.8), (7260, -0.137), (7255, 0.299), (7250, 6.7), (7245, 1.7), (7240, 1.2), (7235, 3.3),
            (7230, 3.5), (7225, 4.0), (7220, 1.3), (7215, 5.0), (7210, 2.0), (7205, 2.1), (7200, 9.3), (7195, 3.0),
            (7190, 5.8), (7185, 6.9), (7180, 2.6), (7175, 1.2), (7170, -7.8), (7165, -27.1), (7160, -3.9), (7155, -2.6),
            (7150, -26.9), (7145, 1.9), (7140, -9.5), (7135, -9.3), (7130, -7.5), (7125, -6.7), (7120, -3.2)]
SPY_1217 = [(726, 0.364), (725, 0.908), (724, 0.269), (723, 0.201), (722, 0.198), (721, 0.312), (720, 1.3), (719, 0.941),
            (718, -2.4), (717, 0.524), (716, -1.0), (715, -1.7), (714, -1.6), (713, -1.6), (712, -2.8), (711, -2.9),
            (710, -2.9), (709, -0.442), (708, -0.863), (707, -1.9)]
QQQ_1217 = [(673, 0.075), (672, 0.156), (671, 0.219), (670, 1.8), (669, 0.393), (668, 0.585), (667, 0.293), (666, 0.153),
            (665, 0.271), (664, -0.048), (663, -0.247), (662, -0.896), (661, -1.2), (660, -2.3), (659, -1.0), (658, -0.527),
            (657, -0.845), (656, -0.406)]


def test_spx_zones_match_the_hand_markup():
    z = R.zones(SPX_1217, 7172.0, 5.0)
    assert (z["A"]["lo"], z["A"]["hi"]) == (7165, 7165)
    assert (z["B"]["lo"], z["B"]["hi"]) == (7150, 7150)
    assert (z["LID"]["lo"], z["LID"]["hi"]) == (7185, 7190) and not z["LID"]["put"]
    assert (z["UP"]["lo"], z["UP"]["hi"]) == (7200, 7200)


def test_spy_put_heavy_strike_above_price_is_the_lid():
    z = R.zones(SPY_1217, 716.52, 1.0)
    assert z["LID"] == {"lo": 718.0, "hi": 718.0, "put": True}          # SPY 718 on 12/17
    assert (z["UP"]["lo"], z["UP"]["hi"]) == (719, 720)
    assert z["A"]["hi"] <= 716 and z["A"]["lo"] >= 710


def test_agreement_counts_same_side_zones_in_percent():
    zs = {"SPX": R.zones(SPX_1217, 7172.0, 5.0), "SPY": R.zones(SPY_1217, 716.52, 1.0),
          "QQQ": R.zones(QQQ_1217, 664.41, 1.0)}
    ss = {"SPX": 7172.0, "SPY": 716.52, "QQQ": 664.41}
    assert R.agreement(zs, ss, "A") == 1        # SPX 7165 (-0.1%) has no SPY / QQQ twin that close
    assert R.agreement(zs, ss, "B") == 3        # SPX 7150 (-0.3%) = SPY 710-715 = QQQ 659-662
    assert 1 <= R.agreement(zs, ss, "LID") <= 3
    assert R.agreement({}, ss, "A") == 0


def test_empty_rows():
    z = R.zones([], 100.0, 1.0)
    assert z["A"] is None and z["LID"] is None


@pytest.mark.parametrize("hm,want", [((9, 59), None), ((10, 0), "10:00"), ((10, 4), "10:00"), ((10, 6), None),
                                     ((12, 31), "12:30"), ((15, 30), "15:30"), ((15, 36), None), ((16, 0), None)])
def test_slots(hm, want):
    assert E.due_slot(dt.datetime(2026, 12, 21, *hm)) == want


def test_maybe_start_once_per_slot(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "DATA", tmp_path)
    calls = []
    monkeypatch.setattr(E.subprocess, "Popen", lambda *a, **k: calls.append(a))
    st: dict = {}
    now = dt.datetime(2026, 12, 21, 10, 1)
    assert E.maybe_start(now, st) == "10:00"
    assert E.maybe_start(now + dt.timedelta(minutes=1), st) is None
    assert len(calls) == 1
    (E.out_dir(now.date()) / "1030.png").write_bytes(b"x")              # restart after the 10:30 picture exists
    assert E.maybe_start(dt.datetime(2026, 12, 21, 10, 31), {}) is None
    assert len(calls) == 1


def _line(t, x, iv=0.20, step=5.0, n=21):
    ks = [x - step * (n // 2 - i) for i in range(n)]
    return {"t": t, "s": "SPX", "x": x, "k": ks, "ci": [iv] * n, "pi": [iv + 0.01] * n,
            "cv": [10] * n, "pv": [5] * n, "cm": [3.0] * n, "pm": [3.0] * n}


def test_rebuild_live_takes_spot_and_iv_from_the_log():
    live = {"ts": "2026-12-18T16:59:05", "SPX": {"spot": 7304.7, "iv": 0.23, "rows": [{"k": 7300.0, "cIV": 0.5, "cOI": 7}]}}
    by = {"SPX": [_line("13:59", 7290.0, 0.18), _line("14:01", 7299.0, 0.30)]}
    out = E.rebuild_live(live, by, dt.date(2026, 12, 18), "14:00")
    d = out["SPX"]
    assert out["ts"] == "2026-12-18T14:00:00" and d["spot"] == 7290.0
    assert d["rows"][0]["cIV"] == 0.18 and d["rows"][0]["cOI"] == 7
    assert d["mins_to_close"] == 120 and d["straddle"] == pytest.approx(6.0)


def test_vol_read_and_story_words():
    now, ago = _line("14:00", 7300.0, 0.18), _line("13:30", 7290.0, 0.20)
    v = R.vol_read(now, ago, _line("09:35", 7200.0, 0.30), 5.0, 4.0, None)
    assert v["fixed"][0]["k"] <= 7285 and v["fixed"][2]["k"] >= 7315        # at least 3 strikes out
    assert v["atm_chg30"] == pytest.approx(-0.02) and v["S_ago"] == 7290.0
    z = R.zones(SPX_1217, 7172.0, 5.0)
    lines = R.story("14:00", 7300.0, v, z, {"A": 3, "LID": 2}, True, 7320.0, 17.4, 7349.0)
    assert lines[0].startswith("14:00 ET · SPX 7,300 · -49 vs yesterday's close · +10 in 30 min")
    assert any("cap into the close" in x for x in lines)
    assert lines[-1].startswith("Watch (vanna zones")                       # no day plan: the old line is the fallback
    got = R.story("14:00", 7300.0, v, z, {}, True, 7280.0, None, None, ["▲ IF"])
    assert got[1] == "▲ IF" and "yesterday" not in got[0] and got[-1].startswith("Vanna: the vanna zero (7280) is BELOW")
    assert R.fixed_words([{"chg": -0.01}, {}, {"chg": 0.01}]).startswith("protection being sold")


def test_prune_keeps_recent(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "DATA", tmp_path)
    for d in ("20261201", "20261215", "20261221"):
        (tmp_path / "test" / "expsnap" / d).mkdir(parents=True)
    assert E.prune(dt.date(2026, 12, 21)) == 1
    assert sorted(p.name for p in (tmp_path / "test" / "expsnap").iterdir()) == ["20261215", "20261221"]


def test_ten_oclock_never_reads_yesterdays_price_as_a_move():
    """12/22: the log says 7349 until 09:30 and 7314 at 09:31; the 10:00 post called it -46 in 30 minutes."""
    ls = [_line("09:28", 7349.2), _line("09:30", 7349.2), _line("09:31", 7314.5), _line("09:35", 7304.1), _line("10:00", 7303.0)]
    ago = E.line_ago(ls, "10:00")
    assert ago["t"] == "09:35" and E.line_ago(ls[:3], "10:00") is None
    v = R.vol_read(ls[-1], ago, E.first_line(ls), 5.0, 20.0, None)
    assert "-46 vs yesterday's close · -1 since 9:35" in R.head("10:00", 7303.0, v, False, 7349.0)
    assert R.span("10:30", "10:00") == "in 30 min" and R.span("10:30", "10:01") == "in 30 min"


def test_plan_block_without_a_plan_or_an_earlier_post():
    by = {"SPX": [_line("13:30", 7290.0), _line("14:00", 7300.0)]}
    b = E.plan_block({"found": False}, by, "14:00", 7300.0, True, None)
    assert b["lines"] == [] and b["prior_close"] is None and b["calls"] == {"up": None, "down": None}


def test_last_post_is_the_newest_one_before_now_with_calls(tmp_path):
    import json
    for hm, c in (("1000", {"up": {"level": 1}}), ("1030", {"up": None, "down": None}), ("1130", {"up": {"level": 3}})):
        (tmp_path / (hm + ".json")).write_text(json.dumps({"T": hm[:2] + ":" + hm[2:], "calls": c}))
    assert E.last_post(tmp_path, "11:00")["T"] == "10:00" and E.last_post(tmp_path, "10:00") is None


def test_message_fits_one_discord_message_and_names_a_missing_map():
    res = {"T": "14:00", "S": 7314.0, "lines": ["head", "▲ IF"], "map": {"png": "x", "gamma": 7299.4, "vanna": None}}
    assert E.message(res) == "**head**\n▲ IF\nMAP 0DTE: gamma flip 7,299 (15 pts below price)."
    assert "could not be drawn" in E.message(dict(res, map=None))


def test_the_cockpit_page_still_has_what_the_picture_needs():
    import map_compare as M
    html = (Path(E.HERE) / "cvx_cockpit.html").read_text(encoding="utf-8")
    assert html.count("function exGreekRender(){") == 1 and html.count(M.HOOK) == 1


def test_proof_replays_the_last_half_hour():
    assert E.last_slot("2026-12-22T16:59:05") == "2026-12-22T15:30"
    assert E.last_slot("2026-12-23T11:07:00") == "2026-12-23T11:00"
    assert E.last_slot("2026-12-23T09:31:00") is None and E.last_slot("") is None
