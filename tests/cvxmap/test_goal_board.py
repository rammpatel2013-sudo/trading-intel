"""goal_board.py (rules goal-v1) + replay_readouts.py helpers - 2026-12-12."""
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "cvxmap" / "test_cockpit"))
sys.path.insert(0, str(ROOT / "scripts" / "cvxmap"))
import goal_board as G  # noqa: E402
import replay_readouts as R  # noqa: E402


def _days(n, big=True, fri_only=False):
    return [{"day": f"2026-12-{i + 1:02d}", "weekday": "Fri" if fri_only else ("Mon" if i else "Fri"), "big_day": big and i == 0,
             "cfg": {}, "plain": {"held": 0, "broke": 0}} for i in range(n)]


def test_judge_waits_until_ten_sessions_with_a_big_day_and_a_non_friday():
    assert G.judge("x", _days(9), [("close", 20.0, 10.0, "pts", None)])["status"] == "WAITING"
    assert G.judge("x", _days(12, big=False), [("close", 20.0, 10.0, "pts", None)])["status"] == "WAITING"
    assert G.judge("x", _days(12, fri_only=True), [("close", 20.0, 10.0, "pts", None)])["status"] == "WAITING"
    w = G.judge("x", _days(9), [("close", 20.0, 10.0, "pts", None)])
    assert w["lean"].startswith("leaning better")


def test_judge_rule_not_worse_and_five_points_better():
    d = _days(12)
    assert G.judge("x", d, [("close", 20.0, 15.0, "pts", None)])["status"] == "WIN"          # 5 pts better
    assert G.judge("x", d, [("close", 20.0, 16.0, "pts", None)])["status"] == "NO GAIN"      # better, but < 5
    assert G.judge("x", d, [("close", 20.0, 15.0, "pts", None), ("pin", 20.0, 21.5, "pts", None)])["status"] == "LOSE"   # pin 1.5 worse
    assert G.judge("x", d, [("close", 20.0, 15.0, "pts", None), ("pin", 20.0, 21.0, "pts", None)])["status"] == "WIN"    # 1.0 = tolerance
    # held %: higher is better; needs 20+ resolved touches to count either way
    assert G.judge("x", d, [("held", 50.0, 56.0, "pct", 30)])["status"] == "WIN"
    assert G.judge("x", d, [("held", 50.0, 44.0, "pct", 30)])["status"] == "LOSE"
    assert G.judge("x", d, [("held", 50.0, 70.0, "pct", 12)])["status"] == "NO GAIN"


def test_day_scores_reaction_close_and_pin_on_a_built_path():
    # price climbs 7000 -> 7020 by 10:30, touches the 7020 zone from below, falls back to 7005 (held), closes 7010
    px = {}
    for m in range(570, 961):
        if m <= 630:
            px[m] = 7000 + 20 * (m - 570) / 60
        elif m <= 650:
            px[m] = 7020 - 15 * (m - 630) / 20
        else:
            px[m] = 7005 + 5 * (m - 650) / 310
    zone = {"z": 7020, "lo": 7019, "hi": 7021}
    def rec(t, pred, pin):
        return {"date": "2026-12-11", "t": t, "slot": f"{t // 60}:{t % 60:02d}", "spot": px[t], "session_close": 960,
                "cfgs": {"off|S": {"zeros": [zone] if t == 585 else [], "peaks": [], "troughs": [], "vzeros": [], "czeros": [],
                                   "close": {"pred": pred, "pin": {"lvl": pin, "kind": "pin"}}},
                         "smp|S": {"zeros": [], "peaks": [], "troughs": [], "vzeros": [zone] if t == 585 else [], "czeros": [],
                                   "close": {"pred": pred + 3, "pin": {"lvl": pin, "kind": "nopin"}}}}}
    rows = [rec(585, 7000, 7000), rec(840, 7012, 7030), rec(900, 7008, 7011)]
    ds = G.day_scores(rows, px)
    assert abs(ds["close"] - 7010) < 1e-6
    off, smp = ds["cfg"]["off|S"], ds["cfg"]["smp|S"]
    assert off["react"]["g"]["held"] == 1 and off["react"]["v"]["held"] == 0
    assert smp["react"]["v"]["held"] == 1                       # zero-line zones are scored on their own
    assert round(off["close14"], 1) == 2.0 and round(off["close15"], 1) == 2.0
    assert round(smp["close15"], 1) == 1.0
    assert round(off["pin15"], 1) == 1.0 and round(smp["pin15"], 1) == 1.0   # "nopin" still scores the level the page shows
    assert ds["big_day"] is False


def test_replay_as_of_never_uses_a_later_file(tmp_path):
    d = tmp_path / "20261211"
    d.mkdir()
    for name in ("ti_091033", "ti_101710", "ti_103300", "smilebeta_172011"):
        with gzip.open(d / f"{name}.json.gz", "wb") as fh:
            fh.write(b"{}")
    with gzip.open(d / "live_1030.json.gz", "wb") as fh:
        fh.write(json.dumps({"ts": "2026-12-11T10:30:05"}).encode())
    old = R.ARCH
    try:
        R.ARCH = tmp_path
        ins = R.slot_inputs("20261211")
    finally:
        R.ARCH = old
    assert [i["slot"] for i in ins] == ["1030"]
    assert ins[0]["ti"].name == "ti_101710.json.gz"            # 10:33:00 is after the 10:32:59 cut-off
    assert ins[0]["sb"].name == "smilebeta_172011.json.gz"     # only the morning file exists -> it is used
