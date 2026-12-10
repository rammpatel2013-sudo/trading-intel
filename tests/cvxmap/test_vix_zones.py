# ruff: noqa: N812  (house style: V / Z module aliases, F / K / T as in the maths)
"""2026-12-10 VIX map page (vixmap.html): charm rows, volume at the traded VIX price, graded / dated zones."""
import datetime
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import cvx_live as L
import vix_map as V
import vix_zones as Z

from .test_vix_map import make_vix_rec


@pytest.mark.parametrize("f,k,t,s", [(18.0, 20.0, 14 / 365, 0.95), (25.0, 22.0, 6 / 365, 1.1), (21.0, 21.0, 40 / 365, 0.8)])
def test_charm_is_minus_d_delta_d_t(f, k, t, s):
    h = 1e-6
    for kind in ("C", "P"):
        fd = -(V.b76_delta(f, k, t + h, s, kind) - V.b76_delta(f, k, t - h, s, kind)) / (2 * h)
        assert V.b76_charm(f, k, t, s) == pytest.approx(fd, rel=1e-5, abs=1e-9)


def test_charm_by_strike_and_in_the_book():
    ex = [{"e": "2026-12-16", "F": 24.0, "T": 6 / 365, "rows": [(26.0, 1000, 0, 0, 0, 1.1, 1.1), (20.0, 0, 500, 0, 0, 1.0, 1.0)]},
          {"e": "2027-01-20", "F": 23.0, "T": 41 / 365, "rows": [(26.0, 200, 0, 0, 0, 0.9, 0.9)]}]
    ch = V.charm_by_strike(ex)
    assert ch["k"] == [20.0, 26.0]
    c26f = -1000 * 100 * V.b76_charm(24.0, 26.0, 6 / 365, 1.1) / 365 / 1e3      # dealers short the call
    c26b = -200 * 100 * V.b76_charm(23.0, 26.0, 41 / 365, 0.9) / 365 / 1e3
    c20 = 500 * 100 * V.b76_charm(24.0, 20.0, 6 / 365, 1.0) / 365 / 1e3         # dealers long the put
    assert ch["cfo"][1] == pytest.approx(c26f) and ch["cao"][1] == pytest.approx(c26f + c26b)
    assert ch["cao"][0] == pytest.approx(c20) and c26f > 0 and c20 > 0          # OTM call short / OTM put long
    bk = V.strike_book(ex, 24.5)
    assert bk["k"] == [20.0, 26.0] and bk["hao"][1] == pytest.approx(c26f + c26b, rel=1e-3) and bk["hfv"] == [0.0, 0.0]


def test_volume_at_traded_price_and_px_minute_counts():
    vd = V.VixDay("20261106")
    t0 = datetime.datetime(2026, 11, 6, 10, 35)
    rec = make_vix_rec(t0.isoformat(), vix=17.2)
    dv = L.decode(rec)["VIX"]
    assert vd.feed(dv, t0)
    pre = vd.payload()["pre"][0]
    assert pre > 0
    # next minute: every contract's day volume +10% -> that increase sits at the new VIX price
    for _head, book in dv["exps"]:
        for k in book:
            for side in book[k]:
                for f in ("volm", "volm_buy", "volm_sell"):
                    side[f] = (side.get(f) or 0) * 1.1
    dv["spot"] = 17.9
    assert vd.feed(dv, t0 + datetime.timedelta(minutes=1))
    p = vd.payload()
    assert p["tp"]["lv"] == [17.9] and p["tp"]["n"][0] == pytest.approx(pre * 0.1, rel=0.01)
    assert p["px"][1][0] == "10:36" and p["px"][1][3] == p["tp"]["n"][0]
    assert p["px"][1][4] > 0 and p["px"][1][5] > 0
    assert p["tpf"]["lv"] == [V.vp_bin(p["px"][1][2])] and p["tpf"]["n"] == p["tp"]["n"]   # same contracts at the future
    assert set(p["cols"][0]["ch"]) == {"cfo", "cfv", "cft", "cao", "cav", "cat"} and p["cols"][0]["ch"]["cao"] != 0
    assert "hao" in p["books"][0] and len(p["books"][0]["hao"]) == len(p["books"][0]["k"])


def _day(day, pairs, rng):
    lv = sorted(pairs)
    return {"day": day, "tp": {"lv": lv, "n": [pairs[y][0] for y in lv], "b": [pairs[y][1] for y in lv],
                               "s": [pairs[y][2] for y in lv]}, "rng": rng}


def test_zones2_dates_grades_and_strongest_first():
    days = [_day("2026-11-02", {20.5: (300, 200, 100), 20.55: (200, 100, 100), 22.0: (50, 10, 40)}, [20.4, 22.1]),
            _day("2026-11-03", {22.0: (400, 100, 300), 22.05: (300, 100, 200)}, [21.8, 22.2]),
            _day("2026-11-04", {}, [20.0, 20.6]),          # back into 20.5 once
            _day("2026-11-05", {}, [21.9, 22.3]),          # 22.0 touched
            _day("2026-11-06", {}, [21.95, 22.4]),
            _day("2026-11-09", {}, [21.0, 22.5]),
            _day("2026-11-10", {}, [21.0, 22.5]),
            _day("2026-11-11", {}, [21.0, 22.5])]
    out = Z.zones2(days)
    assert out["days"] == 8 and out["from"] == "2026-11-02"
    z1, z2 = out["zones"][0], out["zones"][1]
    assert z1["poc"] == 22.0 and z1["day"] == "2026-11-03" and z1["n"] == 750 and z1["touches"] == 5 and z1["grade"] == "C"
    assert z1["lo"] == pytest.approx(21.975) and z1["hi"] == pytest.approx(22.075)
    assert z2["poc"] == 20.5 and z2["day"] == "2026-11-02" and z2["touches"] == 1 and z2["grade"] == "A"
    assert z2["buy_pct"] == 60


def test_zones2_limits_count_width_and_gap():
    pairs = {round(15 + 0.05 * i, 2): (1000 - i, 0, 0) for i in range(400)}       # flat, slowly falling
    out = Z.zones2([_day("2026-11-02", pairs, [15, 35])])
    zs = out["zones"]
    assert len(zs) == Z.ZONE_N
    assert all(z["hi"] - z["lo"] <= Z.ZONE_MAX_W + 1e-9 for z in zs)
    for i, a in enumerate(zs):
        for b in zs[:i]:                   # a weaker zone's peak sits >= ZONE_GAP from every stronger zone
            assert a["poc"] < b["lo"] + Z.BIN / 2 - Z.ZONE_GAP + 1e-9 or a["poc"] > b["hi"] - Z.BIN / 2 + Z.ZONE_GAP - 1e-9
            assert a["hi"] <= b["lo"] + 1e-9 or a["lo"] >= b["hi"] - 1e-9          # and zones never overlap


def test_zones2_from_dir_reads_only_days_before_with_tp(tmp_path):
    import json
    (tmp_path / "vixmap_20261102.json").write_text(json.dumps(dict(_day("2026-11-02", {20.0: (5, 1, 4)}, [19, 21]))))
    (tmp_path / "vixmap_20261103.json").write_text(json.dumps({"day": "2026-11-03", "vp": {}, "rng": [19, 21]}))  # no tp
    (tmp_path / "vixmap_20261104.json").write_text(json.dumps(dict(_day("2026-11-04", {30.0: (9, 9, 0)}, [29, 31]))))
    out = Z.zones2_from_dir(str(tmp_path), "20261104")
    assert out["days"] == 1 and [z["poc"] for z in out["zones"]] == [20.0]
    assert math.isclose(out["zones"][0]["lo"], 19.975)
    # front-future zones: key tpf, the day's range taken from px[2]
    (tmp_path / "vixmap_20261105.json").write_text(json.dumps({"day": "2026-11-05", "rng": [19, 21], "px": [["09:30", 20, 21.5], ["09:31", 20.2, 21.7]],
                                                              "tpf": {"lv": [21.5], "n": [7], "b": [7], "s": [0]}}))
    (tmp_path / "vixmap_20261106.json").write_text(json.dumps({"day": "2026-11-06", "rng": [19, 21], "px": [["09:30", 20, 21.51]],
                                                              "tpf": {"lv": [25.0], "n": [1], "b": [0], "s": [1]}}))
    f = Z.zones2_from_dir(str(tmp_path), "20261107", key="tpf")
    assert f["days"] == 2 and f["zones"][0]["poc"] == 21.5 and f["zones"][0]["touches"] == 1 and f["zones"][0]["grade"] == "A"
