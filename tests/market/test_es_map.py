"""ES option map (2026-12-03): Black-76 IV round trip, symbol helpers, and a fake-quote end-to-end build."""

from datetime import date, datetime, timezone

from trading_intel.market import es_options as eo
from trading_intel.scheduler.jobs import es_map

NOW = datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc)  # 13:00 ET


def test_iv_round_trip_and_gamma_peaks_at_the_money():
    p = eo.b76_price(7400, 7450, 0.05, 0.18, "C")
    assert abs(eo.implied_vol(p, 7400, 7450, 0.05, "C") - 0.18) < 1e-6
    assert eo.b76_gamma(7400, 7400, 0.05, 0.18) > eo.b76_gamma(7400, 7600, 0.05, 0.18)


def test_symbols_and_dates():
    assert eo.option_symbol("EW1", "Z26", "C", 7400) == "./EW1Z26C7400"
    assert eo.future_symbols(date(2026, 12, 3), 2) == [("/ESZ26", date(2026, 12, 18)), ("/ESH27", date(2027, 3, 19))]
    assert eo.expiry_date(1797570000000) == date(2026, 12, 18)
    assert len(eo.discovery_symbols(date(2026, 12, 3), 7423)) == 100


def _fake(syms):
    out = {}
    for s in syms:
        if s in ("/ESZ26", "/ESH27", "/ESM27"):
            out[s] = {"sym": s, "kind": "FUTURE", "last": 7423.25, "bid": None, "ask": None, "mark": None, "oi": None, "vol": None, "strike": None, "exp_ms": None}
        elif s in ("$SPX", "SPY", "QQQ"):
            px = {"$SPX": 7413.19, "SPY": 741.3, "QQQ": 670.0}[s]
            out[s] = {"sym": s, "kind": "INDEX", "last": px, "bid": None, "ask": None, "mark": None, "oi": None, "vol": None, "strike": None, "exp_ms": None}
        elif s.startswith("./ESZ26") or s.startswith("./EW1Z26"):
            cp = "C" if "C" in s[2:] and s[2:].rfind("C") > s.rfind("Z") else "P"
            k = float(s.rsplit(cp, 1)[1])
            exp_ms = 1797570000000 if s.startswith("./ESZ26") else 1796360400000
            f = 7423.25
            t = eo.years_to(eo.expiry_date(exp_ms), NOW)
            px = eo.b76_price(f, k, t, 0.17, cp)
            if px < 0.5:
                continue
            out[s] = {"sym": s, "kind": "FUTURE_OPTION", "bid": px - 0.25, "ask": px + 0.25, "mark": px, "last": px, "oi": 1000.0 if cp == "C" else 1500.0,
                      "vol": 10.0, "strike": k, "exp_ms": exp_ms}
    return out, True


def test_end_to_end_with_fake_quotes():
    obj = es_map.build(_fake, NOW)
    assert obj["es"] == 7423.25 and obj["contract"] == "ESZ26"
    roots = {e["root"] for e in obj["expiries"]}
    assert {"ESZ26", "EW1Z26"} <= roots
    a = obj["books"]["all"]
    assert a["strikes"] and a["contracts"] > 20
    assert a["put_wall"] is not None and a["call_wall"] is not None and a["put_wall"] <= 7423 <= a["call_wall"]
    assert all(abs(e["atm_iv"] - 17.0) < 1.5 for e in obj["expiries"] if e["atm_iv"])


def test_no_login_gives_error():
    assert es_map.build(lambda syms: ({}, False), NOW) == {"error": "no_login"}


def test_vanna_flips_sign_through_the_strike_and_heat_has_all_books():
    # vanna flips sign where d2 = 0 (near the forward): positive for strikes above it, negative below
    assert eo.b76_vanna(7400, 7500, 0.05, 0.18) > 0 > eo.b76_vanna(7400, 7300, 0.05, 0.18)
    assert eo.zero_cross([1, 2, 3], [2.0, 1.0, -1.0], 2.0) == 2.5
    obj = es_map.build(_fake, NOW)
    assert set(obj["heat"]["now"]) == {"0dte", "week", "all"} == set(obj["heat"]["vanna"])
    assert len(obj["heat"]["now"]["all"]) == 101 and obj["heat"]["proj"][0]["min"] == 30
    assert "vanna_flip" in obj["books"]["all"]


def test_scale_quotes_are_carried():
    obj = es_map.build(_fake, NOW)
    assert obj["scale"] == {"spx": 7413.19, "spy": 741.3, "qqq": 670.0}
