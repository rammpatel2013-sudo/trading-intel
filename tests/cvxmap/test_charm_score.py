"""charm_score (2026-12-21): the five frozen books on the real 12/21 noon minute, and the rules of the 20-day test."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import charm_score as C  # noqa: E402

FIX = json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "charm_noon_20261221.json").read_text(encoding="utf-8"))


def _book():
    out = {}
    for k, call, oi, cust in FIX["book"]:
        out.setdefault(float(k), {})["C" if call else "P"] = (oi, cust)
    return out


def _vol():
    # net = sold minus bought (dealers' side); split call / put. cv - pv is all the OI + vol book needs.
    out = {}
    for k, net, call, dv, _iv in FIX["noon"]:
        put = net - call
        out[float(k)] = {"cvb": max(-call, 0), "cvs": max(call, 0), "pvb": max(-put, 0), "pvs": max(put, 0),
                         "cv": max(dv, 0), "pv": max(-dv, 0)}
    return out


def test_real_noon_minute_of_dec_21():
    iv = C.iv_curve([(float(k), v / 1000) for k, _n, _c, _d, v in FIX["noon"] if 7225 <= k <= 7425])
    got = {n: C.charm_at(p, 7326.06, iv, 720) for n, p in C.positions(_book(), _vol(), None).items()}
    assert got == pytest.approx({"map_oi": 61.4, "map_vol": 1521.9, "measured": -4.0, "closing": -0.6}, abs=0.06)
    assert C.positions(_book(), _vol(), None)["map_vol"][7360] == 2378 - 239 + 56012
    assert C.positions(_book(), _vol(), None)["closing"][7450] == pytest.approx(-(5291.1 - 2268) + 25.8 - 17)


def test_charm_is_the_drift_of_the_hedge():
    from math import erf, log, sqrt

    def delta(ty):
        d1 = (log(7330 / 7350) + 0.5 * 0.15**2 * ty) / (0.15 * sqrt(ty))
        return 0.5 * (1 + erf(d1 / sqrt(2)))
    t, h = 200 / 525600, 0.5 / 525600
    assert C.charm_unit(7330, 7350, 0.15, t) == pytest.approx(-(delta(t - h) - delta(t + h)) / (2 * h) * 5 / 525600, rel=1e-3)


def test_iv_outside_the_window_stays_real():
    iv = C.iv_curve([(7000 + 5 * i, 0.30 - 0.01 * i) for i in range(12)])
    assert iv(6900) == pytest.approx(0.40) and iv(6000) == pytest.approx(0.45) and iv(7002.5) == pytest.approx(0.295)


def test_long_strike_buys_below_and_sells_above():
    ty = 180 / 525600
    assert C.charm_unit(7300, 7325, 0.15, ty) > 0 > C.charm_unit(7350, 7325, 0.15, ty)


@pytest.mark.parametrize(("held", "net", "left"), [(5300, -2270, 3030), (5300, -9000, 0), (5300, 800, 5300), (-400, 150, -250), (0, 500, 0)])
def test_closing_shrinks_and_never_flips(held, net, left):
    assert C.after_closing(held, net) == left


def _write(data, day, prev, up):
    ks = [7000 + 5 * i for i in range(41)]
    n = len(ks)
    rows = []
    for m in range(570, 961):
        x = 7100 + (0.05 if up else -0.05) * max(0, m - 720)
        z = [0] * n
        v = [m] * n
        rows.append(json.dumps({"t": f"{m // 60:02d}:{m % 60:02d}", "s": "SPX", "x": x, "k": ks, "ci": [0.15] * n, "pi": [0.15] * n,
                                "cv": v if m != 800 else z, "pv": z, "cvb": z, "cvs": v, "pvb": z, "pvs": z}))
    (data / "test").mkdir(parents=True, exist_ok=True)
    (data / f"flow_{day.replace('-', '')}.ndjson").write_text("\n".join(rows), encoding="utf-8")
    book = {"expiries": [{"e": day, "root": "SPXW"}, {"e": day, "root": "SPX"}],
            "rows": [[0, 7125, 1, 1000, 500, 0], [1, 7050, 1, 99999, 99999, 0]]}        # customers long the 7125 calls
    (data / "test" / f"pos_strikes_{prev}.json").write_text(json.dumps(book), encoding="utf-8")
    (data / f"ledger_{day.replace('-', '')}.json").write_text(json.dumps({"rows": [{"exp": day, "k": 7125, "r": "C", "raw": -500}]}), encoding="utf-8")


def test_a_day_end_to_end(tmp_path):
    _write(tmp_path, "2026-12-22", "20261221", up=True)
    d = C.score_day("2026-12-22", tmp_path)
    r = d["reads"][0]
    assert (r["t"], r["x"], r["y"]) == (720, 7100.0, 7111.25)
    c = r["charm"]
    assert c["map_oi"] > 0 and c["measured"] < 0 and c["ledger"] > 0            # dealers short 7125: sell under it
    assert c["closing"] == 0                                                    # 720 sold against 500 held: gone
    t = C.tally([d])
    assert t["map_oi"]["hit"] == 100 and t["measured"]["hit"] == 0 and t["down"]["hit"] == 0


def test_days_that_cannot_count(tmp_path):
    assert C.score_day("2026-12-24", tmp_path)["skip"] == "half day"
    assert C.score_day("2026-12-22", tmp_path)["skip"] == "no minute file"
    _write(tmp_path, "2026-12-22", "20261218", up=True)                          # an older book is not last night's book
    assert "no position book" in C.score_day("2026-12-22", tmp_path)["skip"]


def test_scored_days_are_frozen_and_the_look_back_never_counts(tmp_path):
    _write(tmp_path, "2026-12-21", "20261218", up=True)
    _write(tmp_path, "2026-12-22", "20261221", up=True)
    a = C.update(tmp_path, "2026-12-22")
    old, new = C.split(a)
    assert [d["day"] for d in old] == ["2026-12-21"] and [d["day"] for d in new] == ["2026-12-22"]
    _write(tmp_path, "2026-12-22", "20261221", up=False)
    assert C.update(tmp_path, "2026-12-22")["days"]["2026-12-22"] == a["days"]["2026-12-22"]


def _store(n, good):
    days = {}
    for i in range(n):
        up = i < good
        rs = [{"t": t, "x": 100, "y": 101, "charm": dict.fromkeys(C.NAMES, 1.0 if up else -1.0)} for t in C.READ_AT]
        days[f"2027-0{1 + i // 28}-{1 + i % 28:02d}"] = {"day": f"2027-0{1 + i // 28}-{1 + i % 28:02d}", "reads": rs}
    return {"rules": C.RULES, "days": days}


def test_verdict_needs_twenty_days_and_fourteen_good_ones():
    v = lambda n, g: C.verdict(C.tally(C.split(_store(n, g))[1]))  # noqa: E731
    assert v(19, 19) == [] and v(20, 13) == [] and v(20, 14) == ["measured", "closing", "ledger"]
    assert v(30, 14) == ["measured", "closing", "ledger"]                       # only the first 20 count


def test_card_and_words(tmp_path):
    s = _store(3, 2)
    s["days"]["2027-01-04"] = {"day": "2027-01-04", "skip": "half day"}
    h = C.page(s, "2027-01-03")
    assert "Day 3 of 20" in h and "<script" not in h and "coin flip" in h
    assert "Half day" in C.page(s, "2027-01-04") and "not counted today" in C.words(s, "2027-01-04")
    assert "day 3 of 20" in C.words(s, "2027-01-03")
    assert "None passed" in C.page(_store(20, 5), "2027-01-20") and "none passed" in C.words(_store(20, 5), "2027-01-20")
