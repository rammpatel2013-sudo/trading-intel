"""far_flow (2026-12-05): buy / sell by expiry from quote position, per-session net, packages one side each."""

from datetime import date, datetime

from trading_intel.flow import far_flow as F

D1, D2 = date(2026, 12, 3), date(2026, 12, 4)
MAR = date(2027, 3, 19)


def _p(d, k, cp, size, ql, leg=False, price=10.0, ms=0, fin=False):
    return {"fam": "SPX", "trade_date": d, "expiry": MAR, "strike": float(k), "cp": cp,
            "ts": datetime(d.year, d.month, d.day, 11, 0, 0, ms), "size": size, "price": price, "quote_loc": ql,
            "side": "", "spread_leg": leg, "is_financing": fin}


def test_build_signs_and_packages():
    ps = [_p(D1, 6000, "P", 100, "at_ask"), _p(D2, 6000, "P", 40, "at_bid"), _p(D2, 6000, "P", 7, "mid"),
          _p(D2, 6500, "P", 500, "at_ask", leg=True, price=90.0, ms=1),
          _p(D2, 6000, "P", 500, "at_bid", leg=True, price=40.0, ms=1),
          _p(D2, 6000, "P", 999, "at_ask", fin=True)]
    out = F.build(ps, [D1, D2])
    e = out["syms"]["SPX"]["exps"][0]
    assert (e["buy"], e["sell"], e["unsigned"]) == (600, 540, 7)
    assert e["net"] == [100, -40]
    assert e["spread_pct"] == round(100 * 1000 / 1147, 1)
    assert e["dte"] == (MAR - D2).days
    pk = out["syms"]["SPX"]["pkgs"][0]
    assert pk["shape"] == "vertical" and pk["side"] == "bought" and pk["lots"] == 500
    assert pk["legs"] == "-6000P / +6500P" and pk["prem"] == 500 * 50 * 100


def test_deep_itm_package_counted_not_listed():
    legs = [dict(_p(D2, 7000, "C", 300, "at_ask", leg=True, ms=9), spot=7300.0),
            dict(_p(D2, 8000, "P", 300, "at_ask", leg=True, ms=9), spot=7300.0)]
    out = F.build(legs, [D2])["syms"]["SPX"]
    assert out["pkgs"] == [] and out["deep_itm"] == {"n": 1, "lots": 300}


def test_legs_text_and_empty():
    assert F.legs_text({(5500.0, "P"): -1, (6000.0, "P"): 1}) == "-5500P / +6000P"
    assert F.build([], [])["syms"] == {}
