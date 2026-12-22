"""Top-1,000 breadth line + its one alert, and the Stock page GEX / dark pool block (2026-12-21)."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.market import breadth_thrust as bt
from trading_intel.market import gex_dark as gd
from trading_intel.memory.models import BreadthSnapshot, Signal
from trading_intel.memory.models_equity import EquityBar
from trading_intel.posts import deliver, registry
from trading_intel.report_pages import breadth_thrust_card, fear_kit
from trading_intel.scheduler.jobs import exchange_breadth as job


def _rows(vals, start=date(2026, 1, 1), n=1000):
    return [{"ts": start + timedelta(days=i), "advancers": v, "n": n} for i, v in enumerate(vals)]


def test_count_uses_yesterdays_size_and_only_the_top_names(monkeypatch):
    monkeypatch.setattr(bt, "TOP", 2)
    ds = [date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18)]
    b = [(s, d, c, m) for s, cs, ms in (("A", (1, 2, 1), (9, 9, 9)), ("B", (1, 1, 2), (8, 8, None)), ("C", (1, 2, 3), (1, 1, 99)))
         for d, c, m in zip(ds, cs, ms, strict=True)]
    r = bt.count_days(pd.DataFrame(b, columns=["symbol", "date", "close", "market_cap"]), ds)
    assert [(x["advancers"], x["decliners"], x["n"]) for x in r] == [(0, 0, 0), (1, 0, 2), (1, 1, 2)]   # C is big only from the 18th on


def test_line_is_a_5_day_ema_and_fires_once():
    vals = [500] * 70 + [900] * 4 + [400] * 10 + [950] * 4
    ln = bt.line(_rows(vals))
    want = pd.Series(vals, dtype=float).ewm(span=5, adjust=False).mean()
    assert np.allclose([x["avg"] for x in ln], want)
    assert [i for i, x in enumerate(ln) if x["trigger"]] == [71]           # the second push within 63 sessions is not "first"
    assert not any(x["trigger"] for x in bt.line(_rows([500] * 20 + [900] * 5)))   # too little history to call it first
    assert len(bt.line(_rows([500, 600], n=900))) == 0                      # thin days never count


def test_washout_needs_a_correction_and_rearms_above_500():
    vals = [500] * 20 + [100] * 6 + [450] * 6 + [100] * 6 + [900] * 6 + [100] * 6
    rows = _rows(vals)
    off = {r["ts"]: -8.0 for r in rows}
    w = [i for i, x in enumerate(bt.line(rows, off)) if x["washout"]]
    assert len(w) == 2 and 20 <= w[0] < 26 and w[1] >= 44                     # the bounce to 450 did not re-arm it
    assert not any(x["washout"] for x in bt.line(rows, {k: -3.0 for k in off}))   # near the high: no alert
    assert not any(x["washout"] for x in bt.line(rows))
    late = {r["ts"]: (-8.0 if i >= 23 else -3.0) for i, r in enumerate(rows)}     # the correction starts while it is already low
    assert [i for i, x in enumerate(bt.line(rows, late)) if x["washout"]][0] == 23
    r = bt.read(bt.line(rows, off)[:w[0] + 1])
    assert r["state"] == "washout" and "Where this comes from" in bt.text_low(r) and "not a buy" in bt.text_low(r)
    h = breadth_thrust_card.card_low(r)
    assert "Where this comes from" in h and "<script" not in h


def test_need_and_read():
    assert bt.need(603) == pytest.approx(894, abs=1)
    a = 603 * (2 / 3) + bt.need(603) / 3
    assert a == pytest.approx(700)
    r = bt.read(bt.line(_rows([500] * 70)))
    assert r["state"] == "below" and "Not triggered" in r["say"] and r["last"] is None


def test_alert_goes_to_risk_once_with_its_source(monkeypatch):
    p = registry.BY_NAME["breadth_thrust"]
    assert p.first_to == registry.BY_NAME["breadth_washout"].first_to == "risk" and "risk" in {c[0] for c in registry.CHANNELS}
    eng = create_engine("sqlite://")
    for t in (BreadthSnapshot, Signal, EquityBar):
        t.__table__.create(eng)
    sent, ok = [], [False]
    monkeypatch.setattr(fear_kit, "shoot", lambda pages, out: ([out / "x.png"], []))
    monkeypatch.setattr(deliver, "send", lambda post, text, files=(), settings=None: sent.append((post, text, len(files))) or ok[0])
    with Session(eng) as s:
        for i, r in enumerate(_rows([500] * 70 + [900, 900, 600])):
            s.add(BreadthSnapshot(id=i + 1, ts=r["ts"], source="top1000", advancers=r["advancers"], n_constituents=1000))
        for i in range(-90, 74):                                   # S&P 10% under its high at the end
            s.add(EquityBar(symbol="SPY", date=date(2026, 1, 1) + timedelta(days=i), close=100.0 if i < 60 else 90.0))
        s.add(Signal(id=1, ts=datetime(2020, 1, 1), symbol="X", signal_type="OTHER", payload={}))
        s.commit()
        d = date(2026, 1, 1) + timedelta(days=70)
        assert job.thrust_alert(s, None, d) == "" and sent == []
        assert job.thrust_alert(s, None, d + timedelta(days=1)) == "BREADTH_700"      # Discord did not take it
        ok[0] = True
        job.thrust_alert(s, None, d + timedelta(days=2))                          # tried again
        job.thrust_alert(s, None, d + timedelta(days=2))
        assert len(sent) == 2 and sent[0][0] == "breadth_thrust" and sent[0][2] == 1
        assert "Where this comes from" in sent[0][1] and "Signal Sigma" in sent[0][1]


def test_card_has_the_source_and_no_script():
    r = bt.read(bt.line(_rows([500] * 70 + [900, 900])), 60)
    h = breadth_thrust_card.card(r)
    assert "Where this comes from" in h and "Signal Sigma" in h and "<script" not in h and "87% up" in h


def test_expiry_days_third_friday():
    ds = [date(2026, 11, 2) + timedelta(days=i) for i in range(60)]
    assert gd.expiry_days(ds) == [date(2026, 11, 20), date(2026, 12, 18)]


def test_payload_band_needs_60_days_and_says_it_plainly():
    d0 = date(2026, 8, 3)
    ds = [d0 + timedelta(days=i) for i in range(139) if (d0 + timedelta(days=i)).weekday() < 5]
    dark = {d: (40.0 + (i % 5), 100.0) for i, d in enumerate(ds)}
    dark[ds[-1]] = (80e6, 100e6)
    p = gd.payload({ds[-3]: -5.0, ds[-2]: 1200.0, ds[-1]: 7000.0}, dark)
    assert p["gb"] is None and p["ng"] == 3 and p["sb"][1] == pytest.approx(0.42, abs=.011)
    assert p["say"].startswith("GEX +$7.0B, above zero for 2 days: moves tend to stay smaller.") and "80%, unusually high" in p["say"]
    assert p["d"][-1] == [ds[-1].isoformat(), 7000.0, 80.0, 0.8]
    assert gd.payload({}, {}) is None


def test_washout_card_goes_out_once(monkeypatch):
    eng = create_engine("sqlite://")
    for t in (BreadthSnapshot, Signal, EquityBar):
        t.__table__.create(eng)
    sent = []
    monkeypatch.setattr(job, "is_trading_session", lambda d: True)
    monkeypatch.setattr(fear_kit, "shoot", lambda pages, out: ([out / "x.png"], []))
    monkeypatch.setattr(deliver, "send", lambda post, text, files=(), settings=None: sent.append(post) or True)
    with Session(eng) as s:
        rows = _rows([500] * 70 + [100, 100, 100])
        for i, r in enumerate(rows):
            s.add(BreadthSnapshot(id=i + 1, ts=r["ts"], source="top1000", advancers=r["advancers"], n_constituents=1000))
        for i in range(-90, 73):
            s.add(EquityBar(symbol="SPY", date=date(2026, 1, 1) + timedelta(days=i), close=100.0 if i < 60 else 90.0))
        s.commit()
        got = [job.thrust_alert(s, None, r["ts"]) for r in rows[-3:]]
        assert got[-1] == "BREADTH_300" and sent == ["breadth_washout"]
