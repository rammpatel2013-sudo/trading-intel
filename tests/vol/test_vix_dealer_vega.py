# ruff: noqa: N812  (house style: M = the module)
"""VIX-options dealer vega (2026-12-13): maths, the nightly build from stored chain rows, the draft turn rule."""

import math
from datetime import date, datetime
from statistics import NormalDist

import pytest

from trading_intel.vol import vix_dealer_vega as M

N = NormalDist()


def _b76_price(f, k, t, s, kind):
    sq = s * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * s * s * t) / sq
    d2 = d1 - sq
    return f * N.cdf(d1) - k * N.cdf(d2) if kind == "C" else k * N.cdf(-d2) - f * N.cdf(-d1)


def _delta(f, k, t, s, kind):
    d1 = (math.log(f / k) + 0.5 * s * s * t) / (s * math.sqrt(t))
    return N.cdf(d1) if kind == "C" else N.cdf(d1) - 1.0


@pytest.mark.parametrize("f,k,t,s", [(18.0, 22.0, 21 / 365, 0.9), (25.0, 25.0, 0.1, 1.1), (16.0, 14.0, 60 / 365, 0.7)])
def test_vega_matches_a_finite_difference_of_the_price(f, k, t, s):
    h = 1e-5
    fd = (_b76_price(f, k, t, s + h, "C") - _b76_price(f, k, t, s - h, "C")) / (2 * h)
    assert M.b76_vega(f, k, t, s) == pytest.approx(fd, rel=1e-6)
    fdp = (_b76_price(f, k, t, s + h, "P") - _b76_price(f, k, t, s - h, "P")) / (2 * h)
    assert M.b76_vega(f, k, t, s) == pytest.approx(fdp, rel=1e-6)          # same for a put
    assert M.b76_vega(0, k, t, s) == 0.0 and M.b76_vega(f, k, 0, s) == 0.0


def test_dealer_sign_units_and_iv_in_percent():
    # one call strike, OI 1000: dealers short it -> net = -1000 x vega x 0.01 x 100 ($ per vol point)
    v = M.b76_vega(20.0, 22.0, 30 / 365, 0.9)
    ex = [{"e": "2027-01-20", "F": 20.0, "T": 30 / 365, "rows": [(22.0, 1000, 0, 0, 0, 0.9, 0.0)]}]
    out = M.dealer_vega(ex)
    assert out["calls"] == round(1000 * v) and out["puts"] == 0 and out["net"] == -round(1000 * v)
    # the same contract with IV quoted in percent gives the same number
    assert M.dealer_vega([dict(ex[0], rows=[(22.0, 1000, 0, 0, 0, 90.0, 0.0)])])["net"] == out["net"]
    # a put only -> dealers long it -> positive; the call IV is used when the put IV is missing
    p = M.dealer_vega([dict(ex[0], rows=[(18.0, 500, 2000, 0, 0, 0.8, 0.0)])])
    assert p["puts"] == round(2000 * M.b76_vega(20.0, 18.0, 30 / 365, 0.8))
    assert p["net"] == round(p["puts"] - p["calls"])
    assert p["by_exp"][0]["e"] == "2027-01-20" and p["by_exp"][0]["T_days"] == 30.0
    # an expiry without a forward or time is skipped; volume columns never count
    assert M.dealer_vega([dict(ex[0], F=0.0)])["net"] == 0
    assert M.dealer_vega([dict(ex[0], rows=[(22.0, 0, 0, 9000, 9000, 0.9, 0.9)])])["net"] == 0


def test_forward_from_deltas_recovers_the_forward():
    f, t = 23.05, 9.5 / 365
    rows = []
    for k in (18.0, 20.0, 22.0, 23.0, 24.0, 26.0, 30.0):
        s = 0.8 + 0.02 * abs(k - f)
        for kind in "CP":
            rows.append((k, kind.lower(), _delta(f, k, t, s, kind), s * 100))      # IV stored in percent
    assert M.forward_from_deltas(rows, t) == pytest.approx(f, rel=1e-9)
    assert M.forward_from_deltas([(20.0, "c", 0.99, 0.8)], t) is None            # deep in the money: not used
    assert M.forward_from_deltas(rows, 0.0) is None


def test_exps_from_chain_round_trip_and_clock():
    day = date(2026, 12, 11)
    exps = [(date(2026, 12, 16), 23.05), (date(2027, 1, 20), 24.1)]
    rows = []
    for ex, f in exps:
        t = M.years_to_settle(ex, datetime(2026, 12, 11, 16, 0))
        for k in (18.0, 21.0, 23.0, 25.0, 28.0, 35.0):
            s = 0.9
            rows.append((ex, k, "call", _delta(f, k, t, s, "C"), s, 1000.0 if k >= 25 else 10.0))
            rows.append((ex, k, "put", _delta(f, k, t, s, "P"), s, 800.0 if k <= 21 else 5.0))
    got = M.exps_from_chain(day, rows)
    assert [g["e"] for g in got] == ["2026-12-16", "2027-01-20"]
    assert got[0]["F"] == pytest.approx(23.05, rel=1e-9) and got[1]["F"] == pytest.approx(24.1, rel=1e-9)
    # 12/11 16:00 -> 12/16 09:30 = 4 days 17.5 hours
    assert got[0]["T"] * 525600 == pytest.approx((4 * 24 + 17.5) * 60)
    direct = sum((1000.0 if k >= 25 else 10.0) * M.b76_vega(23.05, k, got[0]["T"], 0.9) for k in (18.0, 21.0, 23.0, 25.0, 28.0, 35.0))
    assert M.dealer_vega(got[:1])["calls"] == round(direct)


def _ser(vals):
    """[(net $M, vix, front forward)] -> series rows, oldest first."""
    return [{"d": f"d{i:02d}", "net": -n * 1e6, "vix": v, "fF": f} for i, (n, v, f) in enumerate(vals)]


def test_turn_rule_spike_then_release_fires():
    # quiet build-up, spike day (biggest short, VIX 28), next day shrinks 40% and the front forward falls 20%
    s = M.turn_states(_ser([(5, 18, 18), (6, 19, 19), (7, 20, 20), (12, 28, 26), (7, 21, 20.5), (4, 19, 19)]))
    assert [x["state"] for x in s] == ["quiet", "quiet", "quiet", "armed", "fired", "quiet"]
    assert s[3]["spike"] and s[4]["fired"]


def test_turn_rule_needs_both_shrink_and_forward_drop_within_two_sessions():
    # shrink without the forward coming off -> no fire; window ends after 2 sessions
    s = M.turn_states(_ser([(5, 18, 18), (12, 28, 26), (8, 27, 25.5), (8, 27, 25.0), (3, 18, 18)]))
    assert [x["state"] for x in s] == ["quiet", "armed", "armed", "armed", "quiet"]
    assert not any(x["fired"] for x in s)


def test_turn_rule_not_the_biggest_short_or_calm_vix_stays_quiet():
    # a VIX 26 day whose short is smaller than an earlier one (the 12/10 case) is not a spike day
    s = M.turn_states(_ser([(14, 35, 34), (3, 19, 19), (9, 26, 25), (6, 23, 22)]))
    assert s[0]["spike"] and not s[2]["spike"] and s[3]["state"] == "quiet"
    # the biggest short with VIX calm (16, no 20% jump) is not a spike day
    assert not any(x["spike"] for x in M.turn_states(_ser([(5, 16, 17), (9, 16.5, 17.2)])))
    # a missing VIX falls back to the front forward (vix_data holes, 11/23-11/27)
    assert M.turn_states(_ser([(5, None, 18), (12, None, 27)]))[1]["spike"]


def test_turn_rule_on_the_real_series():
    """Dealer net vega ($M) from the stored chain 10/26-12/11 (computed 12/13 from vix_options_chain; 11/04 left out
    as a broken pull): the rule arms on 11/05 and 11/19-11/20 and fires on 11/09 and 11/23; 12/10-12/11 stay quiet."""
    rows = [("10-26", 6.03, 18.39, 18.28), ("10-27", 5.47, 17.52, 17.91), ("10-28", 5.54, 16.91, 18.07),
            ("10-29", 4.90, 17.2, 17.9), ("10-30", 7.02, 19.42, 20.15), ("11-02", 6.87, 21.15, 20.79),
            ("11-03", 6.23, 20.83, 20.47), ("11-05", 10.70, 28.18, 25.12), ("11-06", 8.57, 25.64, 25.05),
            ("11-09", 3.63, 19.92, 20.12), ("11-10", 2.85, 19.46, 19.89), ("11-11", 1.66, 17.49, 18.11),
            ("11-12", 2.16, 18.7, 18.65), ("11-13", 3.51, 19.3, 20.05), ("11-16", 7.38, 22.91, 22.13),
            ("11-17", 8.95, 25.46, 24.05), ("11-18", 8.69, 24.56, 23.02), ("11-19", 11.27, 28.44, 26.42),
            ("11-20", 13.97, 35.89, 34.03), ("11-23", 8.78, None, 26.48), ("11-24", 8.63, None, 25.69),
            ("11-25", 9.05, None, 27.35), ("11-27", 6.23, None, 24.43), ("11-30", 4.51, 21.96, 24.99),
            ("12-01", 2.76, 19.26, 20.03), ("12-02", 2.63, 18.38, 19.45), ("12-03", 2.88, 18.46, 19.37),
            ("12-04", 5.55, 21.67, 21.48), ("12-07", 6.92, 23.26, 22.52), ("12-08", 5.91, 21.83, 21.85),
            ("12-09", 4.86, 20.73, 20.51), ("12-10", 8.73, 26.23, 25.17), ("12-11", 6.81, 23.25, 23.05)]
    s = M.turn_states([{"d": d, "net": -n * 1e6, "vix": v, "fF": f} for d, n, v, f in rows])
    by = {x["d"]: x for x in s}
    assert [x["d"] for x in s if x["spike"]] == ["11-05", "11-19", "11-20"]
    assert [x["d"] for x in s if x["fired"]] == ["11-09", "11-23"]
    assert by["12-10"]["state"] == "quiet" and by["12-11"]["state"] == "quiet"


def test_build_skips_a_broken_day_and_writes_the_file(monkeypatch, tmp_path):
    f, ex1 = 20.0, date(2026, 12, 16)

    def day_rows(d, fwd):
        t = M.years_to_settle(ex1, datetime(d.year, d.month, d.day, 16, 0))
        out = []
        for k in (16.0, 18.0, 20.0, 22.0, 25.0, 28.0, 30.0, 33.0):
            out.append((ex1, k, "call", _delta(fwd, k, t, 0.9, "C"), 0.9, 1000.0))
            out.append((ex1, k, "put", _delta(fwd, k, t, 0.9, "P"), 0.9, 500.0))
        return out

    days = {date(2026, 12, 9): day_rows(date(2026, 12, 9), f), date(2026, 12, 10): day_rows(date(2026, 12, 10), 30.0),
            date(2026, 12, 11): day_rows(date(2026, 12, 11), f)}
    monkeypatch.setattr(M, "load_days", lambda s, since=M.HISTORY_FROM: days)
    monkeypatch.setattr(M, "load_vix", lambda s, since=M.HISTORY_FROM: {d: 19.0 for d in days})
    obj = M.run(object(), data_dir=tmp_path)
    assert [x["d"] for x in obj["series"]] == ["2026-12-09", "2026-12-11"] and obj["skipped"] == ["2026-12-10"]
    assert obj["series"][-1]["net"] < 0 and obj["asof"] == "2026-12-11" and obj["state"] == "quiet"
    assert obj["by_exp"][0]["e"] == "2026-12-16" and obj["max60_short"] == -min(x["net"] for x in obj["series"])
    import json
    j = json.loads((tmp_path / "vix_dvega.json").read_text(encoding="utf-8"))
    assert j["series"] == obj["series"] and j["units"].startswith("$ per 1 vol point")
