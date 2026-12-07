"""Book read (2026-12-07): flip on the signed book, biggest-line share, named levels, Fed rows, calm-v0."""

from datetime import date

from trading_intel.positions import book_read as BR

D = date(2026, 12, 3)
D31, J8 = date(2026, 12, 31), date(2027, 1, 8)


def test_signed_curve_flips_between_short_puts_and_short_calls():
    # customers long 29k 7,250P (dealers short gamma below) and short 20k 7,650C (dealers long gamma above)
    pos = {("SPXW", D31, 7250.0, "P"): 29000.0, ("SPXW", J8, 7650.0, "C"): -20000.0}
    ivs = {k: 0.15 for k in pos}
    cv = BR.curve(pos, ivs, 7406.0, D, date(2026, 12, 4))
    assert BR.interp(cv, 7250.0) < 0 < BR.interp(cv, 7650.0)
    z = BR.zero_cross(cv, 7406.0)
    assert z is not None and 7250 < z < 7650
    # the next session's expiry is left out
    pos2 = {**pos, ("SPXW", date(2026, 12, 4), 7400.0, "C"): -90000.0}
    assert BR.curve(pos2, ivs, 7406.0, D, date(2026, 12, 4)) == cv


def test_biggest_line_share_can_pass_100pct():
    rows = [
        {"expiry": D31, "strike": 7250.0, "cp": "P", "cust_pos": 29000, "mm_gamma_usd_1pct": -1.60e9},
        {"expiry": J8, "strike": 7650.0, "cp": "C", "cust_pos": -9000, "mm_gamma_usd_1pct": 0.40e9},
        {"expiry": J8, "strike": 7000.0, "cp": "P", "cust_pos": 3000, "mm_gamma_usd_1pct": -0.25e9},
        {"expiry": date(2026, 12, 4), "strike": 7400.0, "cp": "C", "cust_pos": 50000, "mm_gamma_usd_1pct": -9e9},
    ]
    ln = BR.biggest_line(rows, date(2026, 12, 4))
    assert ln["contract"] == "2026-12-31 7250P" and ln["net_bn"] == -1.45 and ln["rest_bn"] == 0.15
    assert ln["share_of_net_pct"] == 110 and "110%" in ln["read"]


def test_levels_say_with_or_against_the_move():
    cv = [(7200.0, -2.4e9), (7300.0, -2.0e9), (7500.0, 0.0), (7600.0, 1.7e9)]
    rows = BR.level_rows(cv, {"50-day average": 7570.0, "200-day average": 7365.0, "none": None})
    assert [r["name"] for r in rows] == ["50-day average", "200-day average"]
    assert rows[0]["gamma_bn"] > 0 and "against" in rows[0]["hedging"]
    assert rows[1]["gamma_bn"] < 0 and "with" in rows[1]["hedging"]


def test_fed_rows_use_vs_priced_when_ours_missing():
    closes = {date(2026, 10, 27): 7700.0, date(2026, 10, 28): 7721.56, date(2026, 7, 28): 7427.0, date(2026, 7, 29): 7316.0}
    h = BR.fed_rows(closes, {})
    assert [r["date"] for r in h] == ["2026-07-29", "2026-10-28"]
    assert h[0]["src"] == "VS" and h[0]["move_pct"] < -1.4 and h[0]["ratio"] > 1.5
    sm = BR.fed_summary(h)
    assert sm["n"] == 2 and sm["lower"] == 1 and sm["over_1_5x"] == 1


def test_calm_fires_only_after_a_flip_in_the_window_and_scores():
    ser = [(m, 7340.0, -2e9 if m < 14 * 60 else 3e9) for m in range(9 * 60 + 30, 16 * 60)]
    f = BR.calm_fire(ser)
    assert f and f["time"] == "14:00" and f["gamma_bn"] == 3.0
    assert BR.calm_fire([(m, 7340.0, 3e9) for m in range(9 * 60 + 30, 16 * 60)]) is None  # never short: no flip
    path = [(m, 7300.0 + (30 if (m // 15) % 2 else 0) if m < 14 * 60 else 7330.0 + (m % 2) * 5)
            for m in range(9 * 60 + 30, 16 * 60)]
    sc = BR.calm_score(f, path)
    assert sc["fired"] and sc["result"] == "calm" and sc["ratio"] <= 0.6


def test_f1_row_matches_flow_panel_sign():
    o = {"t": "14:00", "x": 7340.0, "k": [7340.0], "ci": [0.12], "pi": [0.12],
         "cvb": [0], "cvs": [5000], "pvb": [0], "pvs": [5000]}
    m, s, g = BR.f1_row(o, {7340.0: (0.0, 0.0)})
    assert m == 840 and s == 7340.0 and g > 0  # customers SOLD calls + puts at the money -> dealers long gamma
