"""Position ledger v2 (2026-12-05): old vs new sign side by side - pure logic only."""
import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import pos_ledger_v2 as lv  # noqa: E402

D = datetime.date
K1 = ("2026-12-04", 7400.0, "P")
K2 = ("2026-12-07", 7500.0, "C")


def test_quote_side():
    assert lv.quote_side("at_ask") == 1 and lv.quote_side("in_hi") == 1
    assert lv.quote_side("at_bid") == -1 and lv.quote_side("in_lo") == -1
    assert lv.quote_side("mid") == 0 and lv.quote_side(None) == 0 and lv.quote_side("outside") == 0


def test_day_net_rules():
    tape = {K1: (30, 10, 50), K2: (5, 5, 10)}
    convex = {K1: (100.0, 40.0, 200.0)}
    assert lv.day_net("convex", tape, convex) == {K1: 60.0}
    assert lv.day_net("tape", tape, convex) == {K1: 20.0}          # K2 nets to zero -> dropped
    assert lv.day_net("tape_scaled", tape, convex) == {K1: 80.0}   # 20 x (200 / 50)


def test_tape_scaled_cap_and_fallback():
    tape = {K1: (2, 0, 2), K2: (3, 0, 3)}
    convex = {K1: (0.0, 0.0, 500.0)}                               # 250x -> capped at SCALE_CAP
    out = lv.day_net("tape_scaled", tape, convex)
    assert out[K1] == 2 * lv.SCALE_CAP
    assert out[K2] == 3.0                                          # no Convex volume -> plain tape


def test_roll_adds_and_expires():
    prior = {K1: -100.0, K2: 40.0}
    net = {K2: -40.0, ("2026-12-10", 7300.0, "C"): 7.0}
    out = lv.roll(prior, net, D(2026, 12, 7))
    assert K1 not in out                                           # expired 12/04
    assert K2 not in out                                           # netted to zero
    assert out[("2026-12-10", 7300.0, "C")] == 7.0
    assert lv.roll({K1: 5.0}, {}, D(2026, 12, 4)) == {K1: 5.0}     # 0DTE kept on its own morning


def test_cap_book():
    out = lv.cap_book({K1: -500.0, K2: 50.0}, {K1: 300})
    assert out[K1] == -300.0 and out[K2] == 50.0                   # unknown OI -> unchanged


def test_oi_health_only_scores_listed_oi():
    book = {K1: 500.0, K2: -20.0, ("2027-01-15", 5000.0, "P"): 9999.0}
    oi = {K1: 300, K2: 100}
    h = lv.oi_health(book, oi)
    assert h["n"] == 2 and h["impossible_n"] == 1                  # the far contract has no OI row -> not scored
    assert h["impossible_size_pct"] == 96.2                        # 500 / 520
    assert h["coverage_pct"] == 80.0                               # (300 + 20) / 400
    assert lv.oi_health({}, oi)["n"] == 0


def test_score_morning_common_universe():
    books = {r: {"raw": {}, "cap": {}} for r in lv.RULES}
    books["convex"]["raw"] = {K1: 100.0}
    books["tape"]["raw"] = {K1: 400.0, K2: 10.0}
    row = lv.score_morning(D(2026, 12, 4), books, {K1: 50.0}, {K1: 300, K2: 100})
    assert row["n_common"] == 1                                    # convex + old universe only
    assert row["common"]["tape"]["impossible_n"] == 1
    assert row["chain"]["tape"]["n"] == 2 and "convex" not in row["chain"]


def test_next_session():
    s = [D(2026, 11, 25), D(2026, 11, 27)]
    assert lv.next_session(D(2026, 11, 25), s) == D(2026, 11, 27)  # holiday skipped via the tape days
    assert lv.next_session(D(2026, 12, 4), s) == D(2026, 12, 7)    # Friday -> Monday


def test_save_score_replaces_same_day(tmp_path):
    p = str(tmp_path / "s.json")
    lv.save_score({"as_of": "2026-12-04", "x": 1}, p)
    lv.save_score({"as_of": "2026-12-03", "x": 2}, p)
    lv.save_score({"as_of": "2026-12-04", "x": 3}, p)
    import json
    rows = json.loads(Path(p).read_bytes().decode("utf-8"))
    assert [r["as_of"] for r in rows] == ["2026-12-03", "2026-12-04"] and rows[1]["x"] == 3
