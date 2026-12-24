"""House definitions (trading_intel/greeks/defs.py) - two test sets (plan v4 D13):
  * maths-correct: every greek against a finite difference of the price/delta; exposures by hand; roots on
    synthetic curves; walls, books, IV interpolation, clocks.
  * legacy match: the cockpit feed's own formulas (scripts/cvxmap/cvx_live.py tos_rows) reproduced to 1e-9 when
    the forward is S e^{rT} - so moving a caller onto defs does not change today's map.
If the two ever disagree, the maths test wins and the change is shown to Mithil, never slipped in.
"""
from __future__ import annotations

import importlib.util
import math
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pytest

from trading_intel.greeks import defs as D

S, K, T, SIG, R = 6800.0, 6900.0, 30 / 365.0, 0.18, 0.04


def _price(S_, K_, T_, sig, F, r, call=True):
    d1 = (math.log(F / K_) + 0.5 * sig * sig * T_) / (sig * math.sqrt(T_))
    d2 = d1 - sig * math.sqrt(T_)
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    df = math.exp(-r * T_)
    return df * (F * N(d1) - K_ * N(d2)) if call else df * (K_ * N(-d2) - F * N(-d1))


def _F(S_, T_, q=0.013, r=R):
    return S_ * math.exp((r - q) * T_)


@pytest.mark.parametrize("cp", ["C", "P"])
@pytest.mark.parametrize("k,t,sig", [(6900.0, 30 / 365, 0.18), (6500.0, 3 / 365, 0.25), (6800.0, 1 / 365, 0.12),
                                     (7400.0, 120 / 365, 0.15)])
def test_greeks_match_finite_differences(cp, k, t, sig):
    q = 0.013
    call = cp == "C"
    F = _F(S, t, q)
    g = {n: float(v) for n, v in D.greeks(S, k, t, sig, F, R, cp).items()}

    def px(s=S, tt=t, v=sig):          # carry yield q held fixed (F moves with spot and time)
        return _price(s, k, tt, v, _F(s, tt, q), R, call)

    def dl(s=S, tt=t, v=sig):
        return float(D.greeks(s, k, tt, v, _F(s, tt, q), R, cp)["delta"])

    def gm(s=S, v=sig):
        return float(D.greeks(s, k, t, v, _F(s, t, q), R, cp)["gamma"])

    hS, hv, ht = S * 1e-4, 1e-4, 1e-6
    assert g["delta"] == pytest.approx((px(S + hS) - px(S - hS)) / (2 * hS), rel=1e-4, abs=1e-8)
    assert g["gamma"] == pytest.approx((dl(S + hS) - dl(S - hS)) / (2 * hS), rel=1e-4, abs=1e-10)
    assert g["vega"] == pytest.approx((px(v=sig + hv) - px(v=sig - hv)) / (2 * hv), rel=1e-5)
    assert g["vanna"] == pytest.approx((dl(v=sig + hv) - dl(v=sig - hv)) / (2 * hv), rel=1e-4, abs=1e-8)
    # charm = change in delta as calendar time passes (time left shrinks), per year
    assert g["charm"] == pytest.approx(-(dl(tt=t + ht) - dl(tt=t - ht)) / (2 * ht), rel=1e-3, abs=1e-6)
    vg = lambda v: float(D.greeks(S, k, t, v, F, R, cp)["vega"])  # noqa: E731
    assert g["vomma"] == pytest.approx((vg(sig + hv) - vg(sig - hv)) / (2 * hv), rel=1e-4, abs=1e-6)
    assert g["speed"] == pytest.approx((gm(S + hS) - gm(S - hS)) / (2 * hS), rel=1e-3, abs=1e-12)
    assert g["zomma"] == pytest.approx((gm(v=sig + hv) - gm(v=sig - hv)) / (2 * hv), rel=1e-4, abs=1e-10)


def test_bad_inputs_give_no_greek():
    g = D.greeks([S, S, S], [K, K, K], [T, 0.0, T], [SIG, SIG, 0.0], [S, S, S], R, ["C", "C", "P"])
    assert np.isfinite(g["gamma"][0]) and np.isnan(g["gamma"][1]) and np.isnan(g["gamma"][2])


def test_worked_example_exposures():
    # plan section 11: SPX 6800 call, 30 days, IV 18%, r 4%, OI 10k, F = S e^{rT} (no dividend carry)
    F = S * math.exp(R * T)
    g = D.greeks(S, 6800.0, T, SIG, F, R, "C")
    e = D.exposures(S, {k: np.atleast_1d(v) for k, v in g.items()}, [10_000], ["C"], 100.0)
    assert e["gex"] == pytest.approx(0.52, abs=0.01)
    assert e["vex"] == pytest.approx(-0.0057, abs=0.0003)
    assert e["chex"] == pytest.approx(-0.0040, abs=0.0003)


def test_dgex_includes_the_normalisation_term():
    F = S * math.exp(R * T)
    sig = np.array([SIG])
    k = np.array([6850.0])

    def gex(s):
        g = D.greeks(s, k, T, sig, F * s / S, R, ["C"])
        return D.exposures(s, g, [1000.0], ["C"])["gex"]

    g0 = D.greeks(S, k, T, sig, F, R, ["C"])
    e = D.exposures(S, g0, [1000.0], ["C"])
    h = S * 1e-4
    fd = (gex(S + h) - gex(S - h)) / (2 * h) * (0.01 * S)   # change in GEX per 1% move
    assert e["dgex_1pct"] == pytest.approx(fd, rel=1e-3)


def test_weights_and_signs():
    assert list(D.weight([100, 50], [10, None])) == [110, 50]
    assert list(D.weight([100, 50], [10, 5], "oi")) == [100, 50]
    assert list(D.side_sign(["C", "P", "call", "put"])) == [1, -1, 1, -1]
    with pytest.raises(ValueError):
        D.weight([1], [1], "dealer")


# ---------------------------------------------------------------- legacy match (the cockpit feed's formulas)
def _cvx_live():
    p = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
    spec = importlib.util.spec_from_file_location("cvx_live", p / "cvx_live.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_legacy_match_with_the_feed_rows():
    L = _cvx_live()
    spot, sig, t = 6812.0, 0.16, 120 / 525600.0
    book = {}
    for k in np.arange(6700, 6925, 5.0):
        book[float(k)] = ({"oi": 1000 + k % 7, "volm": 50, "delta": 0.5, "bid_price": 1, "ask_price": 1.2},
                          {"oi": 900 + k % 5, "volm": 40, "delta": -0.5, "bid_price": 1, "ask_price": 1.2})
    rows, _ = L.tos_rows("SPX", spot, book, t, sig, {})
    F = spot * math.exp(L.R_RATE * t)                       # the feed: r = R_RATE, q = 0
    for r in rows:
        k = r["k"]
        g = D.greeks(np.array([spot, spot]), np.array([k, k]), t, sig, F, L.R_RATE, ["C", "P"])
        cOI, pOI = r["cOI"], r["pOI"]
        gex = (g["gamma"][0] * cOI - g["gamma"][1] * pOI) * 100 * spot * spot * 0.01 / 1e9
        van = (g["vanna"][0] * cOI - g["vanna"][1] * pOI) * 100 * spot * 0.01 / 1e9
        chm = (g["charm"][0] * cOI - g["charm"][1] * pOI) * 100 * spot / 365.0 / 1e9
        assert gex == pytest.approx(r["gex"], rel=1e-9, abs=1e-15)
        assert van == pytest.approx(r["vanna"], rel=1e-9, abs=1e-15)
        assert chm == pytest.approx(r["charm"], rel=1e-9, abs=1e-15)


# ---------------------------------------------------------------- flip engine on synthetic books
def _book(strikes, cp, w, S_=100.0, t=10 / 365, iv=0.2):
    n = len(strikes)
    return D.Book.build(strikes, [t] * n, [iv] * n, cp, w, [S_] * n, [0.0] * n, S_)


def test_no_crossing_no_flip():
    b = _book(np.arange(80, 121, 1.0), ["C"] * 41, [100] * 41)       # all calls: GEX > 0 everywhere
    r = D.flip_scan(b, 1.0, em=3.0)
    assert r.official is None and r.note.startswith("NO FLIP") and r.crossings == []


def test_one_crossing_found_and_refined():
    ks = np.arange(70, 131, 1.0)
    cp = ["P" if k < 100 else "C" for k in ks]
    w = [300 if k < 100 else 100 for k in ks]                       # heavy puts below: flip above 100
    b = _book(ks, cp, w)
    r = D.flip_scan(b, 1.0, em=4.0)
    assert r.official is not None
    o = r.official
    assert o.converged and abs(o.brent - o.price) < 0.5 and abs(o.fine - o.brent) < 0.1
    assert abs(float(D.gex_at(b, o.brent)[0]) / o.slope) < 0.01      # within the 0.01-point Brent tolerance


def test_outside_window_listed_not_official():
    ks = np.arange(60, 141, 1.0)
    cp = ["P" if k < 118 else "C" for k in ks]
    b = _book(ks, cp, [100] * len(ks))
    r = D.flip_scan(b, 1.0, em=1.0)                                 # window 97-103
    assert r.official is None and any(not c.in_window for c in r.crossings)


def test_nearest_inside_window_and_zone():
    # two put piles either side -> two crossings; official = nearest to spot
    ks = np.arange(70, 131, 1.0)
    cp = ["C"] * len(ks) + ["P"] * 2
    ks2 = np.concatenate([ks, [98.0, 104.0]])
    w = [5] * len(ks) + [900, 900]
    b = _book(ks2, cp, w)
    r = D.flip_scan(b, 0.5, em=5.0)
    ins = [c for c in r.crossings if c.in_window]
    assert len(ins) >= 2 and r.official is min(ins, key=lambda c: (c.dist_pts, c.price))


def test_edge_flag_when_strikes_stop_short():
    ks = np.arange(95, 106, 1.0)                                    # strikes only +-5
    cp = ["P" if k < 101 else "C" for k in ks]
    b = _book(ks, cp, [100] * len(ks))
    r = D.flip_scan(b, 1.0, em=4.0)
    assert r.crossings and all(c.edge for c in r.crossings)


def test_deterministic_replay():
    ks = np.arange(70, 131, 1.0)
    cp = ["P" if k < 100 else "C" for k in ks]
    b = _book(ks, cp, [300 if k < 100 else 100 for k in ks])
    a, c = D.flip_scan(b, 1.0, em=4.0), D.flip_scan(b, 1.0, em=4.0)
    assert a.official.price == c.official.price and a.official.brent == c.official.brent


# ---------------------------------------------------------------- walls
def test_walls_official_raw_oi_plus_volume_and_matched_view():
    ks = [100, 100, 105, 105, 95, 95]
    cp = ["C", "P", "C", "P", "C", "P"]
    oi = [5000, 5000, 1000, 0, 0, 1500]                           # 100: a big matched pair
    vol = [0, 0, 100, 0, 0, 0]
    gam = [0.05, 0.05, 0.04, 0.04, 0.04, 0.04]
    w = D.walls(ks, cp, oi, vol, gam, S=100.0)
    assert w["official"] == {"call_wall": 100, "put_wall": 95}      # Mithil 12/23: put wall always below the call wall
    assert w["matched_removed"] == {"call_wall": 105, "put_wall": 95}
    assert w["basis"] == "raw open interest"


def test_walls_never_net_and_spot_side():
    w = D.walls([90, 110], ["C", "P"], [1000, 1000], [0, 0], [0.05, 0.05], S=100.0)
    assert w["official"] == {"call_wall": None, "put_wall": None}  # call below spot / put above spot never win


# ---------------------------------------------------------------- IV, RV, books, clocks, rate
def test_iv_at_horizon_total_variance():
    v, how = D.iv_at_horizon(0.5, [(0.25, 0.20), (1.0, 0.30)])
    w = 0.04 * 0.25 + (0.09 - 0.01) * (0.25 / 0.75)
    assert how == "interp" and v == pytest.approx(math.sqrt(w / 0.5))
    assert D.iv_at_horizon(2.0, [(0.25, 0.2), (1.0, 0.3)]) == (None, "not bracketed")
    assert D.iv_at_horizon(1.01, [(0.25, 0.2), (1.0, 0.3)])[1] == "near"


def test_iv_at_horizon_drops_a_broken_term_point():
    good = [(0.02, 0.15), (0.05, 0.16), (0.1, 0.17), (0.2, 0.17)]
    v, how = D.iv_at_horizon(0.15, good + [(0.12, 0.95)])        # one broken far IV (the 12/01 08:35 case)
    assert how == "interp" and 0.16 < v < 0.18


def test_atm_iv_at_forward_pair_average():
    assert D.atm_iv_at_forward([95, 100, 105], [0.22, 0.20, 0.18], [0.24, 0.21, 0.19], 102.0) == pytest.approx(
        (0.192 + 0.202) / 2)


def test_realized_vol():
    closes = [100 * math.exp(0.01 * ((-1) ** i)) for i in range(25)]
    rv = D.realized_vol(closes, 20)
    r = np.diff(np.log(closes[-21:]))
    assert rv == pytest.approx(np.std(r, ddof=1) * math.sqrt(252))
    assert D.realized_vol(closes[:5], 20) is None


def test_books():
    asof = datetime(2026, 12, 14, 10, 0)                            # Monday
    exps = [(date(2026, 12, d), "PM") for d in (14, 15, 16, 17, 18, 21, 31)] + [(date(2026, 12, 18), "AM"),
                                                                                 (date(2027, 1, 15), "PM")]
    assert D.book_expiries(exps, asof, "0dte") == [(date(2026, 12, 14), "PM")]
    assert D.book_expiries(exps, asof, "next") == [(date(2026, 12, 15), "PM")]
    wk = D.book_expiries(exps, asof, "week")
    assert max(e for e, _ in wk) == date(2026, 12, 18) and (date(2026, 12, 18), "AM") in wk
    mo = D.book_expiries(exps, asof, "month")
    assert max(e for e, _ in mo) == date(2026, 12, 18)             # December monthly = 12/18
    assert len(D.book_expiries(exps, asof, "all")) == len(exps)
    # 12/18 09:31: the AM monthly has settled and is out of every book
    late = datetime(2026, 12, 18, 9, 31)
    assert (date(2026, 12, 18), "AM") not in D.book_expiries(exps, late, "all")
    assert D.monthly_expiry(date(2026, 12, 19)) == date(2027, 1, 15)


def test_clock_half_day_and_session_of():
    assert D.years_to_settlement(date(2026, 12, 24), datetime(2026, 12, 24, 12, 0)) == pytest.approx(60 / 525600)
    assert D.years_to_settlement(date(2026, 12, 24), datetime(2026, 12, 24, 13, 0)) is None
    assert D.years_to_settlement(date(2026, 12, 18), datetime(2026, 12, 18, 9, 0), "AM") == pytest.approx(
        30 / 525600)
    assert D.session_of(datetime(2026, 12, 12, 0, 30)) == date(2026, 12, 11)   # Saturday pull = Friday
    assert D.session_of(datetime(2026, 12, 14, 8, 35)) == date(2026, 12, 11)   # pre-open = last session's data
    assert D.session_of(datetime(2026, 12, 14, 9, 30)) == date(2026, 12, 14)


def test_trading_sessions_overnight_counts():
    n = D.trading_sessions_between(datetime(2026, 12, 14, 12, 45), date(2026, 12, 18))
    assert n == pytest.approx(0.5 + 4)
    assert D.expected_move(6800, 0.16, 1.0) == pytest.approx(6800 * 0.16 / math.sqrt(252))


def test_rate_curve_interp_and_fallback(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.memory.models import Base, MacroSeries

    eng = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    Base.metadata.create_all(eng, tables=[MacroSeries.__table__])
    with Session(eng) as s:
        assert D.load_rate_curve(s, date(2026, 12, 12)).fallback
        for sid, v in (("DTB3", 3.6), ("DGS1", 3.4)):
            s.add(MacroSeries(series_id=sid, date=date(2026, 12, 10), value=v, available_date=date(2026, 12, 11),
                              ingested_at=datetime(2026, 12, 11)))
        s.commit()
        c = D.load_rate_curve(s, date(2026, 12, 12))
        assert not c.fallback and c.asof == date(2026, 12, 10)
        assert c.rate(0.25) == pytest.approx(0.036) and c.rate(0.625) == pytest.approx(0.035)
        assert c.rate(0.01) == pytest.approx(0.036)                  # flat beyond the ends
        assert D.load_rate_curve(s, date(2026, 12, 30)).fallback     # last stored value, labelled old


def test_quote_quality():
    now = datetime(2026, 12, 14, 10, 0)
    assert D.quote_quality(1.0, 1.1, now, now).valid
    assert not D.quote_quality(1.2, 1.0, now, now).valid
    assert "stale" in D.quote_quality(1.0, 1.1, datetime(2026, 12, 14, 9, 50), now).flags
    assert "wide" in D.quote_quality(0.5, 2.0, now, now).flags
    assert not D.quote_quality(None, 1.0, now, now).valid
