# ruff: noqa: N806, N812  (house style: L / W / V / X module aliases, F / K / T as in the maths)
"""vix_map (2026-11-09): VIX dealer gamma / vanna map maths - Black-76 greeks vs finite differences, the dealer
sign, the zero cross, and a column built from a synthetic VIX pull (no NAS data needed)."""
import datetime
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import cvx_collect as C
import cvx_live as L
import vix_map as V


@pytest.mark.parametrize("f,k,t,s", [(18.0, 20.0, 14 / 365, 0.95), (18.0, 15.0, 7 / 365, 1.2),
                                     (25.0, 25.0, 30 / 365, 0.8), (14.5, 22.0, 63 / 365, 1.05)])
def test_black76_gamma_and_vanna_match_finite_differences(f, k, t, s):
    h, e = 1e-3 * f, 1e-4
    for kind in ("C", "P"):
        fd_gamma = (V.b76_price(f + h, k, t, s, kind) - 2 * V.b76_price(f, k, t, s, kind)
                    + V.b76_price(f - h, k, t, s, kind)) / (h * h)
        assert V.b76_gamma(f, k, t, s) == pytest.approx(fd_gamma, rel=2e-4, abs=1e-9)
        hd = 1e-5 * f
        fd_delta = (V.b76_price(f + hd, k, t, s, kind) - V.b76_price(f - hd, k, t, s, kind)) / (2 * hd)
        assert V.b76_delta(f, k, t, s, kind) == pytest.approx(fd_delta, rel=1e-5, abs=1e-9)
        fd_vanna = (V.b76_delta(f, k, t, s + e, kind) - V.b76_delta(f, k, t, s - e, kind)) / (2 * e)
        assert V.b76_vanna(f, k, t, s) == pytest.approx(fd_vanna, rel=1e-5, abs=1e-9)


def test_put_call_parity_r0():
    f, k, t, s = 19.0, 21.0, 20 / 365, 1.0
    assert V.b76_price(f, k, t, s, "C") - V.b76_price(f, k, t, s, "P") == pytest.approx(f - k, abs=1e-12)


def test_strike_iv_uses_out_of_the_money_side():
    assert V.strike_iv(25, 18, 1.1, 0.9) == 1.1      # call side above the forward
    assert V.strike_iv(15, 18, 1.1, 0.9) == 0.9      # put side below
    assert V.strike_iv(25, 18, 0.0, 0.9) == 0.9      # fallback


def test_dealer_sign_default_is_short_calls_long_puts_and_naive_is_the_negative():
    levels = [14.0, 16.0, 18.0, 20.0, 22.0]
    calls_only = [{"F": 18.0, "T": 14 / 365, "rows": [(20.0, 1000, 0, 0, 0, 1.0, 1.0)]}]
    puts_only = [{"F": 18.0, "T": 14 / 365, "rows": [(16.0, 0, 1000, 0, 0, 1.0, 1.0)]}]
    g, _ = V.dealer_profile(calls_only, levels, 18.0)
    assert all(x < 0 for x in g)                      # dealers short calls -> short gamma
    g, _ = V.dealer_profile(puts_only, levels, 18.0)
    assert all(x > 0 for x in g)                      # dealers long puts -> long gamma
    both = [{"F": 18.0, "T": 14 / 365, "rows": [(20.0, 900, 300, 50, 70, 1.1, 1.0), (16.0, 200, 800, 30, 90, 1.0, 0.9)]}]
    gd, vd = V.dealer_profile(both, levels, 18.0, sign=V.SIGN_DEALER)
    gn, vn = V.dealer_profile(both, levels, 18.0, sign=V.SIGN_NAIVE)
    assert all(a == pytest.approx(-b) for a, b in zip(gd, gn, strict=True))
    assert all(a == pytest.approx(-b) for a, b in zip(vd, vn, strict=True))


def test_dealer_profile_units_and_forward_shift():
    # one call strike, OI 1000: gamma $k = -1000 * 100 * gamma / 1000 at the shifted forward
    ex = [{"F": 19.0, "T": 21 / 365, "rows": [(22.0, 1000, 0, 0, 0, 0.9, 0.9)]}]
    g, v = V.dealer_profile(ex, [17.0, 20.0], 17.0)
    assert g[0] == pytest.approx(-100 * V.b76_gamma(19.0, 22.0, 21 / 365, 0.9))
    assert g[1] == pytest.approx(-100 * V.b76_gamma(22.0, 22.0, 21 / 365, 0.9))   # VIX +3 -> F +3
    assert v[1] == pytest.approx(-100 * V.b76_vanna(22.0, 22.0, 21 / 365, 0.9) * 0.01)
    gv, _ = V.dealer_profile([{"F": 19.0, "T": 21 / 365, "rows": [(22.0, 1000, 0, 400, 0, 0.9, 0.9)]}], [17.0], 17.0, "vol")
    assert gv[0] == pytest.approx(0.4 * g[0])


def test_zero_cross_linear_and_nearest():
    lv = [10.0, 11.0, 12.0, 13.0, 14.0, 15.0]
    assert V.zero_cross(lv, [2, 1, -1, -2, -3, -4], 13.0) == pytest.approx(11.5)
    assert V.zero_cross(lv, [-1, 1, 1, 1, -1, -1], 14.6) == pytest.approx(13.5)   # nearest of two
    assert V.zero_cross(lv, [1, 2, 3, 4, 5, 6], 12.0) is None
    # a real profile: puts low, calls high -> gamma flips from + (below) to - (above)
    ex = [{"F": 18.0, "T": 14 / 365, "rows": [(15.0, 0, 5000, 0, 0, 0.9, 0.9), (25.0, 5000, 0, 0, 0, 1.2, 1.2)]}]
    lv = [10 + 0.25 * i for i in range(80)]
    g, _ = V.dealer_profile(ex, lv, 17.0)
    z = V.zero_cross(lv, g, 17.0)
    assert z is not None and 13.0 < z < 24.0 and g[0] > 0 and g[-1] < 0


def test_profiles_equal_dealer_profile():
    ex = [{"F": 18.4, "T": 12 / 365, "rows": [(16.0, 300, 9000, 50, 400, 0.8, 0.85, 30, 20, 300, 100),
                                              (25.0, 20000, 100, 900, 20, 1.2, 1.1, 700, 200, 5, 15)]},
          {"F": 19.1, "T": 40 / 365, "rows": [(15.0, 100, 4000, 0, 70, 0.7, 0.8), (30.0, 9000, 0, 300, 0, 1.0, 1.0, 100, 200, 0, 0)]}]
    lv = V.grid_for(17.5)
    P = V.profiles(ex, lv, 17.5)
    for book, sel in (("f", ex[:1]), ("a", ex)):
        for b, basis in (("o", "oi"), ("v", "vol"), ("t", "sig")):
            g, v = V.dealer_profile(sel, lv, 17.5, basis)
            assert P["g" + book + b] == pytest.approx(g, rel=1e-12, abs=1e-12)
            assert P["v" + book + b] == pytest.approx(v, rel=1e-12, abs=1e-12)


def test_grid():
    g = V.grid_for(17.2)
    assert g[0] == 10.0 and g[-1] == 50.0 and g[1] - g[0] == pytest.approx(0.25)    # 2026-11-09: always reaches 50
    assert V.grid_for(9.0)[0] == 8.0 and V.grid_for(30.0)[-1] == 57.0 and V.grid_for(30.0)[0] == 10.0


def test_four_bases_and_the_sign_switch():
    """OI + vol = OI + Vol (both with the assumed sign); OI + signed = OI + measured trades, and the sign switch flips
    only the assumed part: customer buys leave the dealer short whichever rule is chosen."""
    lv = [14.0, 17.0, 20.0, 23.0]
    ex = [{"F": 18.0, "T": 14 / 365, "rows": [(20.0, 900, 300, 50, 70, 1.1, 1.0, 400, 100, 20, 50),
                                              (16.0, 200, 800, 30, 90, 1.0, 0.9, 10, 20, 300, 60)]}]
    go, vo = V.dealer_profile(ex, lv, 17.0, "oi")
    gv, _vv = V.dealer_profile(ex, lv, 17.0, "vol")
    gt, vt = V.dealer_profile(ex, lv, 17.0, "sig")
    goiv, _ = V.dealer_profile(ex, lv, 17.0, "oiv")
    gois, vois = V.dealer_profile(ex, lv, 17.0, "ois")
    assert goiv == pytest.approx([a + b for a, b in zip(go, gv, strict=True)])
    assert gois == pytest.approx([a + b for a, b in zip(go, gt, strict=True)])
    assert vois == pytest.approx([a + b for a, b in zip(vo, vt, strict=True)])
    gn, _ = V.dealer_profile(ex, lv, 17.0, "ois", sign=V.SIGN_NAIVE)
    assert gn == pytest.approx([-a + b for a, b in zip(go, gt, strict=True)])
    # customers bought 400 + 20 and sold 100 + 50 at 20 / 16 ... net dealer contracts from trades:
    assert V.signed_pos(ex[0]["rows"][0]) == (100 - 400) + (50 - 20)
    assert all(x < 0 for x in V.dealer_profile([{"F": 18.0, "T": 14 / 365, "rows": [(18.0, 0, 0, 0, 0, 1.0, 1.0, 500, 0, 0, 0)]}],
                                                lv, 17.0, "sig")[0])        # customers bought calls -> dealers short gamma


def make_vix_rec(ts="2026-11-06T10:35:00", vix=17.2):
    """One fake 'vix' pull: three Wednesday expiries, strikes 10..40."""
    now = datetime.datetime.fromisoformat(ts)
    params = list(C.PARAMS)
    eff = [p for p in params if p not in L.DROPPED]
    chain, d = [], now.date()
    while len(chain) < 3:
        d += datetime.timedelta(days=1)
        if d.weekday() != 2:
            continue
        T = (datetime.datetime(d.year, d.month, d.day, 9, 30) - now).total_seconds() / 60 / 525600
        F = vix + 0.6 * (len(chain) + 1)
        rows = []
        for k in [10 + 0.5 * i for i in range(61)]:
            pair = []
            for cp in "CP":
                sig = 0.9 + 0.3 * abs(math.log(k / F))
                px = V.b76_price(F, k, T, sig, cp)
                v = {p: 0.0 for p in eff}
                oi = 50000 * math.exp(-abs(k - 25) / 3) if cp == "C" else 40000 * math.exp(-abs(k - 15) / 1.5)
                v.update(bid_price=max(px - 0.02, 0.0), ask_price=px + 0.02, price=px, oi=oi, volm=oi / 20,
                         volatility=sig, volm_buy=oi / 30 if cp == "C" else oi / 60, volm_sell=oi / 60 if cp == "C" else oi / 30)
                pair.append([f".VIX{d:%y%m%d}{cp}{k}", *[v[p] for p in eff]])
            rows.append([k, *pair])
        chain.append([(d - datetime.date(1970, 1, 1)).days, rows])
    return {"ts": ts, "pull": "vix", "symbols": ["VIX"], "exps": list(range(10)), "rng": 5.0,
            "params": params, "data": [{"spot": vix, "chain": chain}]}


def test_column_from_a_vix_pull():
    rec = make_vix_rec()
    now = datetime.datetime.fromisoformat(rec["ts"])
    dv = L.decode(rec)["VIX"]
    lv = V.grid_for(17.2)
    col = V.column(dv, now, lv)
    assert col["ne"] == 3 and col["x"] == 17.2 and col["fF"] == pytest.approx(17.8, abs=0.05)
    assert col["top"]["front"] == {"call": 25.0, "put": 15.0}
    for key in ("gfo", "gfv", "gft", "gao", "gav", "gat", "vfo", "vfv", "vft", "vao", "vav", "vat"):
        assert len(col[key]) == len(lv)
    assert any(col["gat"])                         # the pull carries trade tags -> a signed-trades book
    # puts below, calls above -> dealers long gamma low, short gamma high; one zero cross between
    z = V.zero_cross(lv, col["gao"], 17.2)
    assert col["gao"][0] > 0 and col["gao"][-1] < 0 and z is not None
    vd = V.VixDay("20261106")
    assert vd.feed(dv, now) and vd.payload()["cols"][0]["t"] == "10:35" and vd.payload()["px"] == [["10:35", 17.2, col["fF"], 0, 0, 0]]
    assert vd.payload()["pre"][0] > 0 and vd.payload()["tp"]["lv"] == []   # 2026-12-10: first minute = pre-market
    assert not vd.feed(dv, datetime.datetime(2026, 11, 6, 9, 10))     # before the open: ignored


def test_end_to_end_realistic_raw_file(tmp_path, monkeypatch):
    """2026-11-09: the NAS path end to end. A raw file written exactly like cvx_collect.main() writes it (one gzip member per
    pull, idx and vix sharing the cycle's tz-aware timestamp, the full PARAMS list), read by wide_feed's day rebuild ->
    data/vixmap_YYYYMMDD.json with a column every 5 minutes + the newest minute, every minute's VIX in px, and the
    day listed in wide_index.json (the page's fallback)."""
    import gzip
    import json

    import wide_feed as W

    from .test_wide_feed import make_rec
    monkeypatch.setattr(W, "DATA", str(tmp_path))
    raw = tmp_path / "raw_20261106.ndjson.gz"
    vix = [17.2, 17.5, 17.1, 18.0, 18.4, 18.9, 18.6]
    for i, x in enumerate(vix):
        ts = f"2026-11-06T10:{33 + i:02d}:00-05:00"
        for rec in (make_rec(ts[:19], n_exp=2), make_vix_rec(ts[:19], vix=x)):
            rec = dict(rec, ts=ts, elapsed_s=1.1, bytes=1000)
            with gzip.open(raw, "at", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
    assert W.rebuild("20261106") == 0
    j = json.loads((tmp_path / "vixmap_20261106.json").read_text())
    assert j["v"] == 3 and j["levels"][0] == 10.0 and j["levels"][-1] == 50.0
    assert [c["t"] for c in j["cols"]] == ["10:33", "10:35", "10:39"] and j["cols"][-1]["live"] == 1
    assert [p[1] for p in j["px"]] == vix                   # the line is each minute's VIX, not one value
    assert [p[0] for p in j["px"]] == [f"10:{33 + i:02d}" for i in range(7)]
    assert all(len(c[k]) == len(j["levels"]) for c in j["cols"] for k in ("gao", "gav", "gat", "vfo", "vft"))
    assert json.loads((tmp_path / "wide_index.json").read_text())["vix_days"] == ["20261106"]
    # 2026-11-19 C1: the strike book - first minute, then the newest minute (live); 10:30 was before the first pull
    assert [b["t"] for b in j["books"]] == ["10:33", "10:39"] and j["books"][-1]["live"] == 1 and j["book_min"] == 30


def test_strike_book_rows_values_and_contracts():
    """2026-11-19 C1: one row per listed strike, drawn where the front forward reaches it, value = the strike's own
    dealer gamma / vanna at the money times its dealer contracts (same sign rule as the columns)."""
    rec = make_vix_rec()
    now = datetime.datetime.fromisoformat(rec["ts"])
    dv = L.decode(rec)["VIX"]
    ex = V.expiries(dv, now)
    bk = V.strike_book(ex, 17.2)
    assert bk["k"] == [10 + 0.5 * i for i in range(61)]
    basis = ex[0]["F"] - 17.2
    assert bk["y"][0] == pytest.approx(10 - basis, abs=1e-3) and all(i == 1 for i in bk["inf"])
    # hand check, strike 15 front expiry, open interest basis
    e = ex[0]
    r = next(r for r in e["rows"] if r[0] == 15.0)
    i = bk["k"].index(15.0)
    s = V.strike_iv(15.0, e["F"], r[5], r[6])
    sq = s * math.sqrt(e["T"])
    g = 100 * V.phi(0.5 * sq) / (15.0 * sq) / 1e3
    assert bk["gfo"][i] == pytest.approx((r[2] - r[1]) * g, rel=1e-3)          # dealers long puts, short calls
    # ATM gamma check against the Black-76 function with the forward on the strike
    assert g * 1e3 / 100 == pytest.approx(V.b76_gamma(15.0, 15.0, e["T"], s), rel=1e-9)
    assert V.b76_vanna(15.0, 15.0, e["T"], s) * 0.01 == pytest.approx(bk["vfo"][i] * 1e3 / 100 / (r[2] - r[1]), rel=1e-3)
    # put-heavy low strikes -> dealers long gamma there; call-heavy high strikes -> short
    assert bk["gao"][bk["k"].index(15.0)] > 0 and bk["gao"][bk["k"].index(25.0)] < 0
    # all >= front in size when every expiry has the same sign at that strike; contracts: all = sum over expiries
    assert abs(bk["gao"][i]) > abs(bk["gfo"][i])
    assert bk["ca"][i][0] == round(sum(next(rr for rr in x["rows"] if rr[0] == 15.0)[1] for x in ex))
    assert bk["cf"][i][1] == round(r[2]) and len(bk["cf"][i]) == 8
    assert V.strike_book([], 17.2) is None and V.strike_book(ex, 0) is None


def test_strike_book_every_30_minutes_plus_live():
    rec = make_vix_rec()
    dv = L.decode(rec)["VIX"]
    vd = V.VixDay("20261106")
    for hm in ("09:31", "09:45", "10:00", "10:17"):
        assert vd.feed(dv, datetime.datetime.fromisoformat("2026-11-06T" + hm))
    p = vd.payload()
    assert [b["t"] for b in p["books"]] == ["09:31", "10:00", "10:17"] and p["books"][-1]["live"] == 1
    assert "live" not in p["books"][1]


# ---------------------------------------------------------------- 2026-11-21 C4: volume by VIX level, zones, naked POCs
def test_volume_by_level_is_new_volume_at_the_front_forward_level():
    vd = V.VixDay("20261106")
    t0 = datetime.datetime(2026, 11, 6, 9, 30)
    r1 = make_vix_rec(t0.isoformat(), vix=17.2)
    vd.feed(L.decode(r1)["VIX"], t0)
    first = dict(vd.vp)
    tot1 = sum(v[0] for v in first.values())
    ex = V.expiries(L.decode(r1)["VIX"], t0)
    want = sum((r[3] or 0) + (r[4] or 0) for e in ex for r in e["rows"])
    assert tot1 == pytest.approx(want)                   # first minute = the whole day's volume so far
    # same counters a minute later -> nothing new
    t1 = t0 + datetime.timedelta(minutes=1)
    vd.feed(L.decode(make_vix_rec(t1.isoformat(), vix=17.2))["VIX"], t1)
    assert sum(v[0] for v in vd.vp.values()) == pytest.approx(tot1)
    # strike 25 of the front expiry sits at y = 25 - (front forward - VIX)
    basis = ex[0]["F"] - 17.2
    assert V.vp_bin(25 - basis) in first
    p = vd.payload()
    assert p["vp"]["bin"] == 0.05 and len(p["vp"]["lv"]) == len(p["vp"]["n"]) and p["rng"] == [17.2, 17.2]
    assert p["poc"] in p["vp"]["lv"] and "zones" in p


def test_vp_add_and_poc():
    vp = {}
    V.vp_add(vp, 19.12, 100, 60, 40)
    V.vp_add(vp, 19.14, 50, 10, 40)            # same 0.05 bin (19.10 / 19.15 -> 19.1 and 19.15)
    V.vp_add(vp, 22.0, 0)                      # zero volume ignored
    pl = V.vp_payload(vp)
    assert pl["lv"] == [19.1, 19.15] and pl["n"] == [100, 50]
    assert V.vp_poc(pl) == 19.1


def _day(day, pts, rng):
    lv = sorted(pts)
    return {"day": day, "vp": {"lv": lv, "n": [pts[y][0] for y in lv], "b": [pts[y][1] for y in lv],
                               "s": [pts[y][2] for y in lv]}, "rng": rng}


def test_zones_grow_label_and_gap():
    d1 = _day("2026-11-03", {19.1: (500, 400, 100), 19.15: (400, 300, 100), 19.2: (300, 200, 100), 19.25: (100, 50, 50),
                              19.35: (450, 10, 400), 22.6: (200, 20, 150)}, [18.5, 20.0])
    z = V.zones([d1])
    top = z["zones"][0]
    assert top["poc"] == 19.1 and top["kind"] == "Demand" and top["n"] == 1200       # 19.10-19.20 (19.25 < 50% of 500)
    assert (top["lo"], top["hi"]) == (19.075, 19.225)
    assert all(not (19.1 - 0.3 <= q["poc"] <= 19.2 + 0.3) for q in z["zones"][1:])      # 19.35 too close -> skipped
    assert any(q["poc"] == 22.6 and q["kind"] == "Supply" for q in z["zones"])
    assert z["poc"] == 19.1 and z["days"] == 1


def test_naked_pocs_untouched_by_later_ranges():
    a = _day("2026-11-02", {23.75: (900, 500, 400), 20.0: (10, 5, 5)}, [20.0, 24.0])
    b = _day("2026-11-03", {19.2: (800, 400, 400)}, [19.0, 21.0])      # range 19-21 does not reach 23.75
    c = _day("2026-11-04", {18.3: (700, 300, 400)}, [18.0, 19.5])      # touches 19.2 -> not naked
    z = V.zones([a, b, c])
    naked = [(n["day"], n["y"]) for n in z["naked"]]
    assert naked == [("2026-11-04", 18.3), ("2026-11-02", 23.75)]     # newest first; 11-03's 19.2 was touched on 11-04


def test_zones_from_dir_reads_earlier_days_only(tmp_path):
    import json
    for ymd, pts in (("20261102", {20.0: (100, 60, 40)}), ("20261103", {21.0: (300, 100, 200)}),
                     ("20261104", {30.0: (999, 999, 0)})):
        d = _day(f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}", pts, [19.0, 22.0])
        (tmp_path / f"vixmap_{ymd}.json").write_text(json.dumps({"day": d["day"], "vp": d["vp"], "rng": d["rng"]}))
    (tmp_path / "vixmap_20261101.json").write_text(json.dumps({"day": "2026-11-01", "cols": []}))   # no vp -> skipped
    z = V.zones_from_dir(str(tmp_path), "20261104")
    assert z["days"] == 2 and z["from"] == "2026-11-02" and z["to"] == "2026-11-03"
    assert [q["poc"] for q in z["zones"]] == [21.0, 20.0]
    assert V.zones_from_dir(str(tmp_path / "missing"), "20261104")["zones"] == []
