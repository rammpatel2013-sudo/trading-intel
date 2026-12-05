"""Close grader (trading_intel/auction/grade.py) - 2026-12-05. Friday 12/04 replayed with its ES cash bars."""

from datetime import datetime, timedelta

from trading_intel.auction import grade as gr

READ = {"lean": "up", "scenarios": {"targets": {"t1": {"fut": 7416}, "d1": {"fut": 7268}}, "list": [
    {"id": "continuation", "trig": {"close_above": 7410}},
    {"id": "pullback", "trig": {"below": 7354, "line": 7300}},
    {"id": "counter", "trig": {"line": 7300, "n_closes": 2}},
    {"id": "excess", "trig": {"spike": 7416, "close_below": 7386}}]}}
# ES 30-minute cash bars 2026-12-04 (FMP): one 30-minute close under 7300 (15:00 bar), low 7278.25
D1204 = [(7363.0, 7384.0, 7326.25, 7344.25), (7344.5, 7347.5, 7310.5, 7322.25), (7322.25, 7340.5, 7315.5, 7320.75),
         (7320.75, 7338.5, 7319.0, 7335.5), (7335.75, 7349.5, 7324.5, 7344.0), (7343.75, 7345.5, 7328.25, 7331.25),
         (7331.25, 7331.25, 7307.5, 7309.75), (7309.75, 7315.75, 7295.5, 7308.75), (7308.5, 7318.5, 7303.25, 7306.5),
         (7306.5, 7320.75, 7303.25, 7315.25), (7315.25, 7322.25, 7305.25, 7306.5), (7306.5, 7308.0, 7278.25, 7285.25),
         (7285.5, 7314.5, 7284.0, 7302.75)]


def _rth():
    out, t0 = [], datetime(2026, 12, 4, 9, 30)
    for i, (o, h, lo, c) in enumerate(D1204):     # split each 30-min bar into two 15-min bars ending on its close
        out.append({"ts": t0 + timedelta(minutes=30 * i), "open": o, "high": h, "low": lo, "close": (o + c) / 2})
        out.append({"ts": t0 + timedelta(minutes=30 * i + 15), "open": (o + c) / 2, "high": h, "low": lo, "close": c})
    return out


def test_friday_was_a_pullback_inside_the_rebound():
    g = gr.played(READ, _rth())
    assert g["played"] == "pullback"
    assert g["closes_below_line"] == 1 and g["line_held"]
    assert g["lean_right"] is True
    assert "t1" not in g["targets_touched"]


def test_tally_counts():
    h = [{"grade": {"played": "pullback", "line_held": True, "lean_right": True}},
         {"grade": {"played": "counter", "line_held": False, "lean_right": False}},
         {"grade": {"played": "inside", "line_held": True, "lean_right": None}}]
    t = gr.tally(h)
    assert t == {"n": 3, "continuation": 0, "pullback": 1, "counter": 1, "excess": 0, "inside": 1, "line_held": 2,
                 "lean_n": 2, "lean_right": 1}
