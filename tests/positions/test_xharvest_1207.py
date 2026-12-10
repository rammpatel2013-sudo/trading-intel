"""X-harvest 2026-12-06 plan, data steps 1.1-1.3 (built 2026-12-07).

1.1 the book is priced at the session's own close; 1.2 multi-leg packages (VolSignals' Jan 8 2027 five-leg print of
11/30 and the iron-condor shapes of 11/24-25) are read as ONE package with ONE side; 1.3 a named single-leg builder's
line stays signed on its side (sticky) and its early build days are signed in a backfill (pre-window)."""

from datetime import date, datetime

from trading_intel.positions import book as B
from trading_intel.positions import packages as P
from trading_intel.scheduler.jobs import pos_book as J

J8 = date(2027, 1, 8)
D31 = date(2026, 12, 31)


def _p(sec, k, cp, side, px, size, loc):
    return {
        "ts": datetime(2026, 11, 30, 13, 54, sec),
        "root": "SPXW",
        "expiry": J8,
        "strike": float(k),
        "cp": cp,
        "side": side,
        "price": px,
        "size": size,
        "quote_loc": loc,
    }


def _five_leg():
    """VS 11/30 ~13:54: customer BOUGHT 7,350P / SOLD 7,325P, BOUGHT 7,375C / SOLD 7,400C + 7,425C (12.5k / 14k / 11k / 3k).
    Leg tags as our tape had them: the put spread reads 'bought', the call legs both print in_hi (undecided)."""
    return [
        _p(29, 7325, "P", "sell", 148.0, 12500, "in_lo"),
        _p(29, 7350, "P", "sell", 157.0, 12500, "mid"),
        _p(29, 7375, "C", "buy", 172.0, 14000, "in_hi"),
        _p(29, 7400, "C", "buy", 157.0, 11000, "in_hi"),
        _p(29, 7425, "C", "buy", 143.0, 3000, "in_hi"),
    ]


def test_decompose_shared_leg_fly_and_box():
    L = lambda k, cp: ("SPXW", J8, float(k), cp)  # noqa: E731
    v = P.decompose({L(7325, "P"): 12500, L(7350, "P"): 12500, L(7375, "C"): 14000, L(7400, "C"): 11000, L(7425, "C"): 3000})
    assert v is not None and len(v) == 3
    assert {(a[2], b[2], n) for a, b, n in v} == {(7325.0, 7350.0, 12500), (7375.0, 7400.0, 11000), (7375.0, 7425.0, 3000)}
    fly = P.decompose({L(7400, "C"): 100, L(7425, "C"): 200, L(7450, "C"): 100})
    assert fly is not None and len(fly) == 2
    assert P.decompose({L(7300, "P"): 10, L(7400, "P"): 10, L(7300, "C"): 10, L(7400, "C"): 10}) == []  # box
    assert P.decompose({L(7300, "P"): 10, L(7400, "P"): 7, L(7500, "C"): 3}) is None  # not exact: no package


def test_five_leg_print_is_one_package_with_one_side():
    ev = P.events_for_day(_five_leg())
    assert len(ev) == 3 and all(e.structure == "vertical" for e in ev)
    assert {e.side for e in ev} == {1}  # all three bought - the put spread's clear read carries the call spreads
    by = {(e.legs[0][2], e.legs[1][2]): e.size for e in ev}
    assert by == {(7350.0, 7325.0): 12500, (7375.0, 7400.0): 11000, (7375.0, 7425.0): 3000}


def test_iron_condor_is_no_longer_a_box():
    pr = [
        _p(5, 7150, "P", "sell", 50.0, 4000, "in_lo"),
        _p(5, 7175, "P", "buy", 60.0, 4000, "in_hi"),
        _p(5, 7200, "C", "buy", 90.0, 4000, "mid"),
        _p(5, 7250, "C", "sell", 60.0, 4000, "mid"),
    ]
    ev = P.events_for_day(pr)
    assert len(ev) == 2 and {e.side for e in ev} == {1}  # put spread bought -> call spread read the same way
    assert not any(e.roll_with for e in ev)  # one expiry: not a roll
    box = [
        _p(6, 7150, "P", "buy", 50.0, 100, "in_hi"),
        _p(6, 7250, "P", "sell", 120.0, 100, "in_lo"),
        _p(6, 7150, "C", "sell", 150.0, 100, "in_lo"),
        _p(6, 7250, "C", "buy", 80.0, 100, "in_hi"),
    ]
    assert P.events_for_day(box) == []


def test_bs_gamma_matches_closed_form_and_handles_missing():
    g = B.bs_gamma(7300.0, 7250.0, 0.18, 24 / 365)
    assert g is not None and 0.0003 < g < 0.002
    assert B.bs_gamma(7300.0, 7250.0, 18.0, 24 / 365) == g  # percent IV read as decimal
    assert B.bs_gamma(None, 7250.0, 0.18, 0.1) is None and B.bs_gamma(7300.0, 7250.0, None, 0.1) is None


def test_sticky_named_builder_signs_rise_in_full():
    t = date(2026, 10, 14)
    key = ("SPXW", D31, 7250.0, "P")
    state = {key: {"oi": 18000.0, "cust_pos": 10000.0, "known": 8000.0, "seed_oi": 0.0, "gamma": 4e-4,
                   "player_slug": "year-end-put-whale"}}
    book_t = {key: {"oi": 18000.0, "iv": 0.18, "gamma": 4e-4}}
    book_n = {key: {"oi": 21000.0, "iv": 0.18, "gamma": 4e-4}}
    rows = J.compute_session(t, book_t, book_n, {}, [], state, 7000.0)
    r = rows[0]
    assert r["cust_pos"] == 13000.0 and r["lean"] == 1.0  # no tape that day: the whole 3k rise is the whale's
    tape = {key: {"buy": 0.0, "sell": 2000.0}}  # tape clearly SELLING: the tape wins
    r2 = J.compute_session(t, book_t, book_n, tape, [], state, 7000.0)[0]
    assert r2["cust_pos"] < 13000.0
    assert J.sticky_side("one-week-put-seller") == 0 and J.sticky_side("year-end-put-whale") == 1


def test_pre_window_covers_sessions_before_first_sighting():
    dates = [date(2026, 10, d) for d in (1, 2, 5, 6, 7, 8, 9, 12, 13)]
    sight = [{"player_slug": "year-end-put-whale", "structure": "single", "expiry": D31, "strike": 7250.0, "cp": "P",
              "date": date(2026, 10, 9), "ref": "SPXW|2026-12-31|7250|P"}]
    pre = J.pre_windows(sight, dates, n=3)
    assert sorted(pre) == [date(2026, 10, 6), date(2026, 10, 7), date(2026, 10, 8), date(2026, 10, 9)]
    assert pre[date(2026, 10, 7)] == {("SPXW", D31, 7250.0, "P"): 1}
    assert J.pre_windows([dict(sight[0], player_slug="weekly-putspread-seller")], dates) == {}


def test_iv_lean_reference_uses_atm_spot_not_close():
    """Fix of the fix (12/07): the IV-lean reference strike follows ``atm_spot``; gamma keeps the session close."""
    t = date(2026, 12, 3)
    k_lo, k_hi, key = ("SPXW", J8, 7300.0, "P"), ("SPXW", J8, 7400.0, "P"), ("SPXW", J8, 7350.0, "C")
    book_t = {k_lo: {"oi": 10.0, "iv": 0.20, "gamma": 4e-4}, k_hi: {"oi": 10.0, "iv": 0.18, "gamma": 4e-4},
              key: {"oi": 1000.0, "iv": 0.16, "gamma": 4e-4}}
    book_n = {k_lo: {"oi": 10.0, "iv": 0.20, "gamma": 4e-4}, k_hi: {"oi": 10.0, "iv": 0.17, "gamma": 4e-4},
              key: {"oi": 2000.0, "iv": 0.155, "gamma": 4e-4}}
    st = {kk: {"oi": v["oi"], "cust_pos": 0.0, "known": 0.0, "seed_oi": 0.0, "gamma": 4e-4, "player_slug": None}
          for kk, v in book_t.items()}
    a = {r["key"]: r for r in J.compute_session(t, book_t, book_n, {}, [], st, 7400.0)}[key]
    b = {r["key"]: r for r in J.compute_session(t, book_t, book_n, {}, [], st, 7400.0, atm_spot=7300.0)}[key]
    assert a["iv_lean"] > 0 > b["iv_lean"]  # strike -0.5 pt: above ATM at 7400 (-1), below ATM at 7300 (0)
    assert a["spot"] == b["spot"] == 7400.0


def test_spread_legs_cannot_both_be_bought():
    """12/08: 11/24 Jan 8 put spread - the tape tagged BOTH legs 'bought' (5.4k each); one leg must be sold."""
    t = date(2026, 11, 24)
    k1, k2 = ("SPXW", J8, 7175.0, "P"), ("SPXW", J8, 7150.0, "P")
    bt = {k1: {"oi": 66.0, "iv": 0.2, "gamma": 4e-4}, k2: {"oi": 78.0, "iv": 0.21, "gamma": 4e-4}}
    bn = {k1: {"oi": 11054.0, "iv": 0.2, "gamma": 4e-4}, k2: {"oi": 11029.0, "iv": 0.21, "gamma": 4e-4}}
    tape = {k1: {"buy": 5441.0, "sell": 0.0}, k2: {"buy": 5440.0, "sell": 0.0}}
    rows, _ = J.session_book(t, bt, bn, tape, [], [], {}, 7200.0)
    r = {x["key"]: x for x in rows}
    assert not (r[k1]["cust_pos"] > 1000 and r[k2]["cust_pos"] > 1000)  # never both long
