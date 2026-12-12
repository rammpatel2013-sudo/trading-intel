"""2026-12-11 Whales tab families (SPY / QQQ / NDX / ETFs): package finder, size rule, keys."""

from __future__ import annotations

from datetime import date, datetime

from trading_intel.positions import whale_board_pk as P

D = date(2026, 12, 10)
E = date(2026, 12, 18)


def _p(t, k, cp, size, px, side, q, root="SPY", spot=700.0, e=E):
    return {"ts": datetime(2026, 12, 10, *t), "root": root, "expiry": e, "strike": k, "cp": cp, "side": side,
            "quote_loc": q, "size": size, "price": px, "spot": spot}


def test_families_and_size_rule():
    assert P.ROOT_FAMILY["SPXW"] == "SPX" and P.ROOT_FAMILY["NDXP"] == "NDX" and P.ROOT_FAMILY["GLD"] == "GLD"
    assert P.FAMILIES["GLD"]["group"] == "ETF" and P.FAMILIES["GLD"]["chain"] is None
    assert P.FAMILIES["IWM"]["chain"] == "IWM" and P.FAMILIES["SPY"]["cvx_src"] == ("cvx_full",)
    assert P.size_of(P.FAMILIES["SPX"], 3000, 7000) == 3000                # SPX: lots
    assert P.size_of(P.FAMILIES["SPY"], 10000, 700) == 700_000_000         # others: underlying notional $


def test_spy_spread_and_single_by_notional():
    cfg = P.FAMILIES["SPY"]
    ps = [_p((10, 0, 0), 700, "P", 8000, 9.0, "buy", "at_ask"), _p((10, 0, 1), 680, "P", 8000, 3.0, "sell", "at_bid"),
          _p((11, 0, 0), 720, "C", 6000, 0.5, "buy", "at_ask"),          # 6,000 x 100 x 700 = $420M < $500M, $0.3M
          _p((12, 0, 0), 690, "C", 9000, 0.6, "sell", "at_bid")]         # $630M notional -> kept
    out = P.find_packages(ps, D, cfg, "SPY")
    keys = {(r["dear"], r["cheap"], r["cp"]) for r in out}
    assert keys == {(700.0, 680.0, "P"), (690.0, None, "C")}
    sp = next(r for r in out if r["cheap"] == 680.0)
    assert sp["votes"] == {"quote": 1, "tape": 1} and sp["avg_pts"] == 6.0 and sp["fam"] == "SPY" and sp["root"] == "SPY"
    assert sp["structure"] == "vertical" and sp["dte"] == 8


def test_etf_premium_rule_and_player_key():
    cfg = P.FAMILIES["GLD"]
    ps = [_p((10, 0, 0), 350, "C", 4000, 3.0, "buy", "at_ask", root="GLD", spot=338.0, e=date(2027, 1, 15))]
    out = P.find_packages(ps, D, cfg, "GLD")                              # $1.2M premium >= $1M
    assert len(out) == 1 and out[0]["premium_usd"] == 1_200_000
    k = P.player_key("GLD", {"player_slug": out[0]["shape"]})
    assert k.startswith("GLD:auto-") and P.player_key("SPX", {"player_slug": "weekly-putspread-seller"}) == \
        "weekly-putspread-seller"
