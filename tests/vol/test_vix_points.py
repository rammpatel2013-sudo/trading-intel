"""VIX points (2026-12-22) on real SPX closing quotes 12/10, 12/15, 12/21, 12/22 (tests/fixtures/vix_points_20261222.json.gz)."""
from __future__ import annotations

import gzip
import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from trading_intel.report_pages import vix_points_card as card
from trading_intel.vol import vix_points as vp

FX = Path(__file__).resolve().parents[1] / "fixtures" / "vix_points_20261222.json.gz"
DAY, BASE = date(2026, 12, 22), date(2026, 12, 15)


@pytest.fixture(scope="module")
def data():
    d = json.loads(gzip.open(FX).read())
    chains: dict = defaultdict(lambda: defaultdict(dict))
    for day, root, e, k, cp, b, a in d["rows"]:
        chains[date.fromisoformat(day)][(date.fromisoformat(e), "AM" if root == "SPX" else "PM")][(k, cp)] = (b, a)
    curves = {x: vp.curve(c, datetime.combine(x, datetime.min.time()).replace(hour=16), lambda t: 0.036) for x, c in chains.items()}
    closes = {date.fromisoformat(k): v for k, v in d["closes"].items() if v}
    closes[DAY] = 7316.91
    return curves, closes, {date.fromisoformat(k): v for k, v in d["vix"].items() if v}


def test_rebuilt_vix_matches_the_real_close(data):
    curves, _, vix = data
    for d, c in curves.items():
        assert abs(c.vix - vix[d]) < 0.15 and abs(vp.strip(c.k, c.iv, c.forward) - c.vix) < 0.1


def test_split_adds_up_and_price_is_the_bigger_half(data):
    curves, _, vix = data
    s = vp.split(curves[BASE], curves[DAY], vix[BASE], vix[DAY])
    assert s["price"] + s["level"] + s["puts"] + s["calls"] + s["other"] == pytest.approx(s["total"]) == pytest.approx(-8.05)
    assert -5.3 < s["price"] < -4.3 and -5.0 < s["level"] < -4.0 and 1.2 < s["puts"] < 2.3 and abs(s["other"]) < 0.2


def test_same_curve_moved_spot_is_all_price(data):
    c = data[0][DAY]
    moved = vp.Curve(c.forward * 0.96, c.k, c.iv, vp.strip(c.k, c.iv, c.forward * 0.96), c.expiries)
    v0, v1 = vp.strip(c.k, c.iv, c.forward), moved.vix
    s = vp.split(c, moved, v0, v1)
    assert s["price"] == pytest.approx(v1 - v0) and v1 > v0 + 2
    assert max(abs(s[x]) for x in ("level", "puts", "calls", "other")) < 0.02
    assert card.headline(s)[0] == "Almost all of it" or card.headline(s)[0] == "All of it"


def test_same_spot_higher_curve_is_all_real(data):
    c = data[0][DAY]
    up = vp.Curve(c.forward, c.k, c.iv + 0.02, vp.strip(c.k, c.iv + 0.02, c.forward), c.expiries)
    s = vp.split(c, up, vp.strip(c.k, c.iv, c.forward), up.vix)
    assert s["price"] == pytest.approx(0) and s["level"] > 1.5 and abs(s["puts"]) < 0.02


def test_no_cards_when_the_rebuild_misses_the_real_vix(data):
    curves, closes, vix = data
    assert vp.split(curves[BASE], curves[DAY], vix[BASE], vix[DAY] + 3) is None
    assert vp.build(curves, closes, {k: v for k, v in vix.items() if k != DAY}, DAY) is None
    assert vp.build(curves, {k: v for k, v in closes.items() if k != DAY}, vix, DAY) is None
    assert vp.curve({}, datetime(2026, 12, 22, 16), lambda t: 0.036) is None


def test_ahead_rows_and_tell(data):
    p = vp.build(*data, DAY)
    a = p["ahead"]
    v = {r["what"]: r["vix"] for r in a["rows"]}
    assert v["up"] < 17.35 < v["down"] < v["big"] < v["fear"] and a["fear_day"] == "2026-12-10"
    assert a["tell"]["strike"] == 7000 and 17.5 < a["tell"]["calm"] < 19.5 < a["tell"]["fear"]
    assert json.loads(json.dumps(p))["week"]["total"] == p["week"]["total"]


def test_no_fear_row_when_today_is_the_most_fearful(data):
    curves, _, vix = data
    a = vp.ahead(curves[date(2026, 12, 10)], vix[date(2026, 12, 10)], 7046.57, {DAY: curves[DAY]})
    assert a["fear_day"] is None and len(a["rows"]) == 3 and a["tell"]["fear"] == pytest.approx(a["tell"]["calm"] + 2)


def test_vix_expiries():
    assert vp._weekly(date(2027, 1, 15), "AM") and not vp._weekly(date(2027, 1, 15), "PM")
    assert vp._weekly(date(2027, 1, 22), "PM") and not vp._weekly(date(2027, 1, 20), "PM")
    assert vp._weekly(date(2026, 12, 31), "PM")            # Friday is New Year's Day


def test_curve_has_no_step_at_the_money(data):
    c = data[0][date(2026, 12, 10)]
    near = np.abs(c.k / c.forward - 1) < 0.03
    assert np.max(np.abs(np.diff(c.iv[near] * 100))) < 0.35


def test_cards_and_text(data):
    p = vp.build(*data, DAY)
    one, two = card.card_why(p), card.card_next(p)
    assert "<script" not in one + two and "Why VIX fell 8 points" in one and "5 of the 8 points" in one and "−8.0" in one
    assert "VIX can jump" in two and "7,000 strike" in two and "Dec 10" in two
    t = card.text(p)
    assert "−" not in t and len(t) < 1100 and "not a tested signal" in t
    rows = card.causes(p)
    assert round(sum(r[2] for r in rows), 1) == -8.0 and round(sum(r[3] for r in rows), 1) == round(p["one"]["total"], 1)


@pytest.mark.parametrize(("price", "total", "lead", "says"), [
    (4.4, 3.0, "All of it", "no new fear"), (-4.8, -8.0, "5 of the 8 points", "calmer"), (9.9, 16.6, "10 of the 17 points", "scarier"),
    (-0.9, 3.0, "Fear rose", "the other way"), (0.9, -0.3, "VIX barely moved,", "hid it"), (0.1, 0.2, "VIX barely moved", "quiet"),
    (0.1, 5.0, "Almost all of it", "pricier"), (-1.0, -6.0, "5 of the 6 points", "really fell")])
def test_headline_words(price, total, lead, says):
    a, _, line = card.headline({"price": price, "total": total})
    assert a == lead and says in line


def test_weekend_gap_is_not_a_session():
    from trading_intel.scheduler.jobs.surface_read import session_days

    d = session_days(DAY, 3)
    assert d == [date(2026, 12, 18), date(2026, 12, 21), DAY] and DAY - timedelta(days=4) == d[0]


# ---------------------------------------------------------------- normal for this move + key levels (12/22 later)
def _series(c, slope, n=20, bump=0.0):
    """n sessions where vol at the same strike moves ``slope`` points per +1% SPX; the last one gets ``bump`` on top."""
    days, curves, f, iv = [DAY - timedelta(days=n - i) for i in range(n)], {}, c.forward, c.iv.copy()
    for i, d in enumerate(days):
        x = 0.0 if i == 0 else (1.0, -0.6, 0.3, -1.1, 0.7)[i % 5]
        f *= float(np.exp(x / 100))
        iv = iv + (slope * x + (bump if i == n - 1 else 0)) / 100
        curves[d] = vp.Curve(f, c.k, iv, vp.strip(c.k, iv, f), c.expiries)
    return days, curves


def test_usual_finds_the_slope_and_needs_enough_days(data):
    days, curves = _series(data[0][DAY], -0.6)
    u = vp.usual(curves, days)
    assert u["k_slope"] == pytest.approx(-0.6, abs=0.01) and u["k_miss"] < 0.02 and u["n"] == 19 and u["slope"] < 0
    assert vp.usual(curves, days[:10]) is None and vp.versus(-1.0, 1.0, None, 5) is None


def test_versus_splits_normal_and_extra():
    v = vp.versus(-4.5, 6.0, {"slope": -0.8, "miss": 0.9, "n": 24}, 5)
    assert v["normal"] == pytest.approx(-4.8) and v["extra"] == pytest.approx(0.3) and v["miss"] == pytest.approx(0.9 * 5**0.5)
    assert card.in_line(v) and "no surprise" in card.verdict(v)
    assert "kept or bought" in card.verdict({"extra": 3, "miss": 1}) and "sold" in card.verdict({"extra": -3, "miss": 1})


def test_keys_merge_skip_and_sort(data):
    u = {"k_slope": -0.6, "k_miss": 0.7}
    lv = [(7250, "dealers most short"), (7315, "too close"), (7400, "call wall"), (7000, "put wall"), (7270, "flip"), (7400, "zero-vanna line"), (9000, "too far")]
    ks = vp.keys(data[0][DAY], lv, u, 7316.91)
    assert [(o["strike"], o["names"]) for o in ks] == [(7400, ["call wall", "zero-vanna line"]), (7250, ["dealers most short", "flip"]), (7000, ["put wall"])]
    assert ks[0]["normal"] < ks[0]["now"] and ks[2]["normal"] > ks[2]["now"] + 2 and vp.keys(data[0][DAY], lv, None, 7316.91) == []


def test_build_with_history_makes_the_third_card(data):
    days, curves = _series(data[0][DAY], -0.6, n=28, bump=2.0)
    closes, vix = {d: c.forward for d, c in curves.items()}, {d: c.vix for d, c in curves.items()}
    p = vp.build(curves, closes, vix, days[-1], levels=[(round(closes[days[-1]] * 0.97 / 5) * 5, "put wall")])
    assert p["one_vs"]["extra"] > 1.5 and not card.in_line(p["one_vs"])                        # the bump is found
    te, three = p["ahead"]["tell"], card.card_keys(p)
    assert te["normal"] > te["calm"] and te["real"] > te["normal"] and "Normal once SPX is there" in card.card_next(p)
    assert "Key levels to monitor" in three and "put wall" in three and "3 / 3" in three and "<script" not in three
    assert "normal" in card.causes(p)[1][1] and "Key levels" in card.text(p) and len(card.text(p)) < 1500
    assert json.loads(json.dumps(p))["keys"][0]["names"] == ["put wall"]
