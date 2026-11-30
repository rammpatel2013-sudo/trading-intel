"""X-harvest build R1/R4 (2026-11-30): named single-leg players are signed in full; label score; position-book
summary (signed vs naive tenor split, big dealer-short lines)."""

from datetime import date

from trading_intel.mcp import posbook_tool as PB
from trading_intel.positions import labels as LB
from trading_intel.positions import players as P
from trading_intel.scheduler.jobs import pos_book as J

KEY = ("SPX", date(2026, 12, 31), 7250.0, "P")


def test_single_leg_named_player_gets_full_side():
    assert P.leg_leans("year-end-put-whale", {"structure": "single", "legs": [KEY]}) == {KEY: 1.0}
    assert P.leg_leans("one-week-put-seller", {"structure": "single", "legs": [KEY]}) == {KEY: -1.0}
    # 0DTE whale has no known side -> nothing forced
    assert P.leg_leans("odte-whale", {"structure": "single", "legs": [KEY]}) == {}
    # spreads unchanged
    k2 = ("SPX", date(2026, 12, 31), 7150.0, "P")
    assert P.leg_leans("weekly-putspread-seller", {"structure": "vertical", "legs": [KEY, k2]}) == {
        KEY: -1.0,
        k2: 1.0,
    }


def test_override_applies_to_single_even_when_side_matches():
    ev = {"structure": "single", "legs": [KEY], "side": 1}
    assert J._override("year-end-put-whale", ev) == {KEY: 1.0}
    assert J._override("not-a-player", ev) == {}
    # spread whose side matched the rule: no override (old behaviour)
    k2 = ("SPX", date(2026, 12, 31), 7150.0, "P")
    assert (
        J._override(
            "weekly-putspread-seller", {"structure": "vertical", "legs": [KEY, k2], "side": -1}
        )
        == {}
    )


def test_full_override_signs_whole_build():
    # session builds 27k OI on the line; tape barely saw it. With the named-player override the whole rise is long.
    book_t = {KEY: {"oi": 600.0, "iv": 0.2, "gamma": 0.0009}}
    book_n = {KEY: {"oi": 28000.0, "iv": 0.2, "gamma": 0.0009}}
    tape = {KEY: {"buy": 600.0, "sell": 500.0}}
    plain = J.compute_session(date(2026, 10, 13), book_t, book_n, tape, [], {}, 6900.0)
    forced = J.compute_session(date(2026, 10, 13), book_t, book_n, tape, [], {}, 6900.0, {KEY: 1.0})
    assert plain[0]["cust_pos"] < 5000
    assert forced[0]["cust_pos"] > 27000


def test_label_score_and_tenor_check():
    lb = LB.LABELS[0]
    book = {(lb.as_of, lb.expiry, float(lb.strike), lb.cp): 10344.0}
    s = LB.score(book, (lb,))
    assert s["scored"] == 1 and s["side_right"] == 1 and s["rows"][0]["size_ratio"] == 0.38
    closed = LB.Label(date(2026, 11, 23), date(2026, 11, 30), 7450, "C", 0, "closed")
    assert (
        LB.score({(closed.as_of, closed.expiry, 7450.0, "C"): 300.0}, (closed,))["side_right"] == 1
    )
    assert LB.score({}, (closed,))["scored"] == 0
    split = {"1-7": -3.16, "8-21": 0.26, "22-45": -1.36, "46-90": -0.17, "91-180": 0.14}
    assert LB.tenor_check(split) == {"buckets_same_sign": 4, "of": 5}
    assert (
        LB.tenor_bucket(0) == "1-7"
        and LB.tenor_bucket(21) == "8-21"
        and LB.tenor_bucket(400) == ">180"
    )


def test_summarize_book():
    d = date(2026, 11, 27)
    rows = [
        {
            "expiry": date(2026, 12, 31),
            "strike": 7250.0,
            "cp": "P",
            "oi": 30342.0,
            "cust_pos": 27000.0,
            "confidence": 0.9,
            "gamma": 0.00087,
            "spot": 7297.0,
            "mm_gamma_usd_1pct": -1.25e9,
            "naive_mm_gamma_usd_1pct": -1.4e9,
            "player_slug": "year-end-put-whale",
        },
        {
            "expiry": date(2026, 12, 4),
            "strike": 6900.0,
            "cp": "P",
            "oi": 9000.0,
            "cust_pos": -9000.0,
            "confidence": 0.5,
            "gamma": 0.0004,
            "spot": 7297.0,
            "mm_gamma_usd_1pct": 0.2e9,
            "naive_mm_gamma_usd_1pct": -0.2e9,
            "player_slug": "one-week-put-seller",
        },
    ]
    out = PB.summarize(rows, d, {})
    assert (
        out["dealer_gamma_bn_1pct"]["signed"] == -1.05
        and out["dealer_gamma_bn_1pct"]["volsignals"] == -4.3
    )
    assert out["by_days_to_expiry_signed"] == {"1-7": 0.2, "22-45": -1.25}
    assert out["volsignals_label_score"]["scored"] == 0
