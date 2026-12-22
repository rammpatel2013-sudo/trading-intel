"""Index option levels for the live Auction tab (2026-12-10): book() ladder / walls / flip, SPX from live.json, NDX helpers."""

from __future__ import annotations

from datetime import datetime

from trading_intel.market import opt_levels as ol


def test_bs_gamma_peaks_at_the_money_and_guards() -> None:
    atm = ol.bs_gamma(100, 100, 30 / 365, 0.2)
    assert atm > ol.bs_gamma(100, 110, 30 / 365, 0.2) > 0
    assert ol.bs_gamma(0, 100, 0.1, 0.2) == 0 and ol.bs_gamma(100, 100, 0, 0.2) == 0


def test_book_walls_flip_and_sign() -> None:
    t = 1 / 365
    cons = [{"k": 5050, "right": "C", "oi": 1000, "vol": 500, "iv": 0.2, "t": t},     # big call above
            {"k": 4950, "right": "P", "oi": 3000, "vol": 0, "iv": 0.2, "t": t},       # bigger put below
            {"k": 5000, "right": "C", "oi": 10, "vol": 0, "iv": 0.2, "t": t},
            {"k": 5000, "right": "X", "oi": 10, "iv": 0.2, "t": t},                   # bad right -> ignored
            {"k": 5100, "right": "C", "oi": 0, "vol": 0, "iv": 0.2, "t": t}]          # no position -> ignored
    b = ol.book(cons, 5000.0, grid_step=5)
    assert b["call_wall"] == 5050 and b["put_wall"] == 4950
    lad = dict((k, g) for k, g in b["ladder"])
    assert lad[5050] > 0 and lad[4950] < 0 and 5100 not in lad
    assert b["flip"] is not None and 4950 < b["flip"] < 5050          # short gamma below, long above -> flip between
    no_vol = ol.book(cons, 5000.0, grid_step=5, use_vol=False)
    assert dict((k, g) for k, g in no_vol["ladder"])[5050] < lad[5050]
    assert ol.book([], 5000.0)["ladder"] == []


def test_vendor_gamma_used_for_the_ladder_when_given() -> None:
    c = {"k": 100, "right": "C", "oi": 1, "vol": 0, "iv": 0.2, "t": 0.01, "gamma": 0.5}
    b = ol.book([c], 100.0, grid_step=1)
    assert abs(b["ladder"][0][1] - 0.5 * 1 * 100 * 100 * 100 * 0.01 / 1e9) < 1e-9


def test_spx_from_live_zero_and_week() -> None:
    rows = [{"k": k, "gex": g, "gexV": gv, "cGEX": cg, "pGEX": pg, "cOI": 100, "pOI": 100, "cIV": 0.2, "pIV": 0.2}
            for k, g, gv, cg, pg in [(4990, -0.5, -0.1, 0.1, 0.6), (5000, 0.2, 0.1, 0.4, 0.2), (5010, 0.7, 0.2, 0.9, 0.1)]]
    week = {"SPX": {"rows": [{"e": "2026-12-11", "exp_t": "2026-12-11T16:00:00-05:00", "k": 5000.0, "cOI": 50.0,
                              "cIV": 0.2, "pOI": 80.0, "pIV": 0.2}]}}
    live = {"ts": "2026-12-10T12:00:00", "SPX": {"spot": 5000.0, "rows": rows, "iv": 0.2, "T_greeks": 0.0005, "step": 5},
            "week": week}
    out = ol.spx_from_live(live, datetime(2026, 12, 10, 12, 0))
    z = out["zero"]
    assert out["found"] and z["call_wall"] == 5010 and z["put_wall"] == 4990
    assert z["ladder"] == [[4990.0, -0.6], [5000.0, 0.3], [5010.0, 0.9]]
    assert out["week"]["ladder"] and out["week"]["ladder"][0][1] < 0          # more puts than calls at 5000
    assert ol.spx_from_live({}, datetime(2026, 12, 10))["found"] is False


def test_ndx_helpers() -> None:
    cons = [{"strike": 26000.0, "right": "C", "oi": 5.0, "volume": 2.0, "iv": 0.4, "gamma": 1e-4, "tau_min": 1440.0,
             "expiration": "2026-12-11", "fwd": 25990.0, "quote_ns": 1_800_000_000e9},
            {"strike": 25900.0, "right": "P", "oi": 9.0, "volume": None, "iv": 0.4, "gamma": None, "tau_min": 0,
             "expiration": "2026-12-11", "fwd": 25992.0, "quote_ns": 1_799_999_990e9},
            {"strike": 25000.0, "right": "P", "expiration": "2026-12-14", "fwd": 26100.0}]
    nc = ol.ndx_cons(cons)
    assert nc[0]["t"] == 1440 / ol.YEAR_MIN and nc[1]["t"] is None and nc[0]["vol"] == 2.0
    assert ol.front_forward(cons) in (25990.0, 25992.0)                      # nearest expiry only
    assert ol.newest_quote_age(cons, 1_800_000_004) == 4.0
    assert ol.newest_quote_age([{}], 1.0) is None and ol.front_forward([]) is None


def test_walls_keep_their_side_of_price_and_magnet_is_reported() -> None:
    """2026-12-17 (Mithil: "put wall above the price is not possible"): the biggest put pile ABOVE price and the
    biggest call pile BELOW price are the magnet, never the walls (greeks/wall_def rule 3)."""
    t = 1 / 365
    cons = [{"k": 5020, "right": "P", "oi": 9000, "vol": 0, "iv": 0.2, "t": t},     # biggest put pile, above price
            {"k": 4980, "right": "P", "oi": 1000, "vol": 0, "iv": 0.2, "t": t},     # biggest put at / below price
            {"k": 4970, "right": "C", "oi": 8000, "vol": 0, "iv": 0.2, "t": t},     # biggest call pile, below price
            {"k": 5030, "right": "C", "oi": 1000, "vol": 0, "iv": 0.2, "t": t}]     # biggest call at / above price
    b = ol.book(cons, 5000.0, grid_step=5)
    assert b["put_wall"] == 4980 and b["put_wall"] <= 5000
    assert b["call_wall"] == 5030 and b["call_wall"] >= 5000
    assert b["magnet"] == 5020
    assert ol.book([], 5000.0)["magnet"] is None


def test_walls_count_todays_volume() -> None:
    """D7: weight = gamma x (OI + today's volume). A strike with little OI but heavy trading today can be the wall."""
    t = 1 / 365
    cons = [{"k": 5040, "right": "C", "oi": 3000, "vol": 0, "iv": 0.2, "t": t},
            {"k": 5020, "right": "C", "oi": 100, "vol": 9000, "iv": 0.2, "t": t},     # traded today
            {"k": 4980, "right": "P", "oi": 500, "vol": 0, "iv": 0.2, "t": t}]
    assert ol.book(cons, 5000.0, grid_step=5)["call_wall"] == 5020
    assert ol.book(cons, 5000.0, grid_step=5, use_vol=False)["call_wall"] == 5040   # OI only = the old answer


def test_spx_week_from_the_minute_chain_bank() -> None:
    from datetime import date

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from trading_intel.memory.models import GreeksChain

    eng = create_engine("sqlite://")
    GreeksChain.__table__.create(eng)
    S = sessionmaker(bind=eng, future=True)
    now = datetime(2026, 12, 17, 14, 41)

    def row(ts, exp, k, cp, oi, vol, root="SPXW"):
        return GreeksChain(symbol="SPX", ts=ts, source="convex_min", root=root, expiry=exp, strike=k, cp=cp,
                           oi=oi, volume=vol, gamma=0.002, iv=0.2)

    whole, minute = datetime(2026, 12, 17, 14, 30), datetime(2026, 12, 17, 14, 41)
    today, fri, far = date(2026, 12, 17), date(2026, 12, 18), date(2027, 1, 15)
    with S() as s:
        assert ol.spx_week_from_db(s, 5000.0, now) is None                       # nothing banked yet
        s.add_all([row(whole, today, 5010, "C", 100, 0), row(whole, fri, 5030, "C", 900, 100, root="SPX"),
                   row(whole, fri, 4990, "P", 200, 50), row(whole, far, 5050, "C", 99999, 0),     # > 7 days: out
                   row(whole, fri, 5025, "P", 5000, 0),                                          # put pile above
                   row(minute, today, 5010, "C", 100, 20000)])                    # today's expiry: newest minute wins
        s.commit()
        w = ol.spx_week_from_db(s, 5000.0, now)
    # 2026-12-21: open interest only - 20,000 traded at 5,010 today must not move the Week wall
    assert w["call_wall"] == 5030 and w["put_wall"] == 4990 and w["magnet"] == 5025
    assert w["asof"] == "2026-12-17T14:41" and w["asof_whole"] == "2026-12-17T14:30"
    assert 5050 not in dict((k, g) for k, g in w["ladder"])
