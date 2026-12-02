"""Trade grader (2026-12-02): price picture, pricing, simulation, grade, finder and the phone card - all on a
synthetic market (no database, no vendor)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.grader.fixtures import bars, market
from trading_intel.grader import card_html
from trading_intel.grader import technicals as tx
from trading_intel.grader.finder import best_by_family, candidates, find
from trading_intel.grader.pricing import Leg, parse_legs, paths, simulate, value
from trading_intel.grader.scoring import letter
from trading_intel.grader.service import build_context, grade


@pytest.fixture(scope="module")
def ctx():
    return build_context(market(), n_paths=3000)


def test_parse_legs():
    legs = parse_legs("+1 P350 -2 P340 +1 P330")
    assert legs == [Leg(1, "P", 350.0), Leg(-2, "P", 340.0), Leg(1, "P", 330.0)]
    assert parse_legs("C355, -c365") == [Leg(1, "C", 355.0), Leg(-1, "C", 365.0)]
    with pytest.raises(ValueError):
        parse_legs("nothing here")


def test_frame_and_bias_follow_the_trend():
    up = bars(120, pd.Timestamp("2026-01-01"), "B", 100, 0.0, 1)
    up["c"] = np.linspace(100, 160, 120)
    up["o"], up["h"], up["l"] = up["c"] - 0.2, up["c"] + 0.5, up["c"] - 0.5
    assert tx.bias(tx.frame(up)) > 0.8
    dn = up.copy()
    dn[["o", "h", "l", "c"]] = dn[["o", "h", "l", "c"]].iloc[::-1].to_numpy()
    assert tx.bias(tx.frame(dn)) < -0.8
    assert tx.blended_bias({"4h": 1.0, "d": 0.0, "w": -1.0}) == pytest.approx(0.35)


def test_swing_fibs_and_volume_profile():
    d = bars(80, pd.Timestamp("2026-01-01"), "B", 100, 0.01, 4)
    sw = tx.swing(d)
    assert sw.low < sw.fibs[0.618] < sw.fibs[0.5] < sw.fibs[0.382] < sw.high
    prof = tx.volume_profile(d)
    assert prof.val <= prof.poc <= prof.vah


def test_smile_and_expiry_value(ctx):
    sm = ctx.smile
    assert sm.iv(np.array([300.0]), 350.0)[0] > sm.iv(np.array([400.0]), 350.0)[0]  # put skew
    fly = parse_legs("+1 P350 -2 P340 +1 P330")
    assert float(value(fly, 340.0, 0.0, sm, 0.0)) == pytest.approx(10.0)
    assert float(value(fly, 320.0, 0.0, sm, 0.0)) == pytest.approx(0.0)


def test_simulate_exits_add_up(ctx):
    legs = parse_legs("+1 P350 -1 P340")
    entry = float(value(legs, 350.0, ctx.t_years, ctx.smile, 0.037))
    p = paths(350.0, 0.25, 25, n=2000)
    res = simulate(legs, entry, p, 37, ctx.smile, 0.037, target=entry / 2, stop=entry / 2)
    assert 0 < res.p_target_first < 1 and res.p_target_first + res.p_stop_first <= 1
    assert -entry / 2 - 1e-9 <= res.avg_pl <= 10 - entry


def test_grade_fly(ctx):
    g = grade(ctx, parse_legs("+1 P350 -2 P340 +1 P330"))
    assert g["letter"] == letter(g["total"]) and 0 <= g["total"] <= 100
    assert len(g["parts"]) == 8 and all(p["why"] for p in g["parts"])
    assert g["debit"] and g["max_loss"] == pytest.approx(g["entry"], abs=0.05)
    assert g["exit_take"] == pytest.approx(g["entry"] * 1.5, abs=0.01)
    assert g["lots"] >= 1 and g["dollars_at_risk"] <= 250 + 1
    assert len(g["breakevens"]) == 2


def test_naked_ratio_is_capped_at_f(ctx):
    g = grade(ctx, parse_legs("+1 P350 -2 P340"))
    assert g["undefined_risk"] and g["letter"] == "F" and g["lots"] == 0 and g["max_loss"] is None


def test_credit_spread_exits(ctx):
    g = grade(ctx, parse_legs("-1 C365 +1 C370"))
    assert not g["debit"] and g["stop"] == pytest.approx(abs(g["entry"]))
    assert g["target"] == pytest.approx(abs(g["entry"]) / 2, abs=0.01)


def test_unlisted_strike_raises(ctx):
    with pytest.raises(ValueError):
        grade(ctx, parse_legs("+1 P351"))


def test_finder_covers_three_families_and_ranks(ctx):
    fams = {f for f, _, _ in candidates(ctx)}
    assert fams == {"Delta", "Theta", "Vol"}
    ranked = find(ctx, top=20)
    pos = [g for g in ranked if g["ev_per_stop"] > 0]
    assert ranked[:len(pos)] == pos                      # positive simulated average first
    for grp in (pos, ranked[len(pos):]):
        totals = [g["total"] for g in grp]
        assert totals == sorted(totals, reverse=True)
    assert set(best_by_family(ranked)) == {"Delta", "Theta", "Vol"}
    assert not any(g["undefined_risk"] for g in ranked)


def test_card_is_complete_without_scripts(ctx):
    ranked = find(ctx, top=6)
    page = card_html.render(ctx, ranked[0], ranked)
    assert "<script" not in page.lower()
    assert ranked[0]["name"] in page and "Best trades, ranked" in page
    assert page.count("<svg") >= 6  # three ladders + three RSI/MACD strips
    assert "4-hour" in page and "Daily" in page and "Weekly" in page


def test_no_live_quote_prices_off_the_smile_and_caps_lots():
    from tests.grader.fixtures import market
    from trading_intel.grader.pricing import parse_legs
    from trading_intel.grader.service import MAX_LOTS, build_context, grade

    mi = market()
    mi.chain["px_src"] = "last"
    ctx = build_context(mi, n_paths=2000)
    k = float(mi.chain["strike"].iloc[len(mi.chain) // 2])
    g = grade(ctx, parse_legs(f"+1 C{k + 10:g} -2 C{k + 15:g} +1 C{k + 20:g}"))
    assert g["entry"] == g["fair"] and "no live quote" in g["entry_src"]
    assert g["lots"] <= MAX_LOTS
    assert next(p for p in g["parts"] if p["key"] == "price")["score"] == 5.0


def test_rank_words():
    from trading_intel.grader.card_html import _rank

    assert _rank(0.02) == "lower than 98%" and _rank(0.9) == "higher than 90%"
