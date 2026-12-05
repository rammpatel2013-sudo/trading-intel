"""Ledger trust checks (2026-12-05): side labels vs price, OI agreement, whole-life share, the compare export."""

import json
from datetime import date, datetime, timedelta

from trading_intel.positions import ledger_checks as lc
from trading_intel.scheduler.jobs import ledger_checks as job

D = date(2026, 12, 4)
E1 = date(2026, 12, 11)


def _p(side, loc, price, t=0, exp=D, size=10, iv=0.2):
    return {"ts": datetime(2026, 12, 4, 10) + timedelta(seconds=t), "trade_date": D, "expiry": exp, "strike": 7300.0,
            "cp": "C", "side": side, "quote_loc": loc, "price": price, "size": size, "iv": iv}


def test_side_label_day_shares_and_buckets():
    ps = [_p("buy", "at_ask", 2.0, 1, iv=0.21), _p("sell", "at_bid", 1.8, 2, iv=0.19), _p("buy", "mid", 1.9, 3),
          _p("sell", "outside", 2.5, 4), _p("mid", "mid", 1.9, 5), _p("buy", "at_ask", 3.0, 0, exp=E1)]
    out = lc.side_label_day(ps)
    z = out["0DTE"]
    assert z["judged"] == 4 and z["own_side"] == 50.0 and z["at_mid"] == 25.0 and z["beyond"] == 25.0
    assert z["10 s"]["buckets"] == 1 and z["10 s"]["buys_above"] == 0.0     # buys avg 1.95 < sells avg 2.15
    assert out["1-30 DTE"]["own_side"] == 100.0


def test_verdict():
    assert lc.verdict(50.0, [80, 81, 79, 80, 82, 78], 100)["verdict"] == "worse than its normal"
    assert lc.verdict(80.0, [80, 81, 79, 80, 82, 78], 100)["verdict"] == "normal"
    assert lc.verdict(80.0, [80], 100)["verdict"] == "no base yet"
    assert lc.verdict(80.0, [80] * 10, 3)["verdict"] == "too few"


def test_oi_agreement_and_whole_life():
    k1, k2, k3 = ("2026-12-11", 7300.0, "C"), ("2026-12-11", 7200.0, "P"), ("2026-12-04", 7000.0, "P")
    a = {k1: 100.0, k2: -50.0, k3: 10.0}
    b = {k1: 160.0, k2: -20.0}
    oi_a, oi_b = {k1: 500, k2: 400, k3: 10}, {k1: 560, k2: 450, k3: 0}
    r = lc.oi_agreement(a, b, oi_a, oi_b, D)             # k1 add + OI up = agree (60); k2 remove + OI up = no (30)
    assert r == {"n": 2, "agree_pct": 66.7, "size": 90}
    assert lc.whole_life({k1: 100.0, k2: -100.0}, {k1: 500}) == 50.0


def test_compare_rows_and_tenors():
    k = ("2026-12-11", 7300.0, "C")
    rows = lc.compare_rows({"convex": {k: 100.0}, "tape": {k: 40.0}}, {k: 500}, {k: 0.001}, 7300.0, D)
    assert rows[0]["dealer_convex"] == -100.0 and rows[0]["dealer_tape"] == -40.0 and rows[0]["dte"] == 7
    assert rows[0]["dealer_gamma_usd_1pct_convex"] == round(-100 * 0.001 * 100 * 7300 ** 2 * 0.01)
    t = {x["tenor"]: x for x in lc.tenor_summary(rows, "convex")}
    assert t["2-7"]["dealer_net"] == -100.0 and t["2-7"]["gamma_bn_1pct"] < 0


def test_job_run_writes_json_and_replaces(tmp_path, monkeypatch):
    monkeypatch.setattr(job, "sessions", lambda s, a, b: [date(2026, 12, 3), D])
    monkeypatch.setattr(job, "load_prints", lambda s, d: [_p("buy", "at_ask", 2.0, i) for i in range(60)])
    monkeypatch.setattr(job, "load_oi", lambda s, d: {("2026-12-11", 7300.0, "C"): 100 + d.day})
    monkeypatch.setattr(job, "load_book", lambda s, r, d: {("2026-12-11", 7300.0, "C"): 5.0 * d.day})
    out = tmp_path / "lc.json"
    rows = job.run(None, days=2, today=D, out=out)
    assert [r["day"] for r in rows] == ["2026-12-03", "2026-12-04"]
    assert rows[0]["oi_agree"]["tape"]["agree_pct"] == 100.0 and "tape" not in rows[1]["oi_agree"]
    job.run(None, days=2, today=D, out=out)
    assert len(json.loads(out.read_text(encoding="utf-8"))) == 2
