"""2026-12-19 hedge split / vanna fix: closing IVs, same-day closing book when the 08:35 pull is missing, the three
vanna books scored against VolSignals, the morning-book retry, data_watch entries."""

from datetime import date, datetime, time

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import OiChainEod
from trading_intel.memory.models_positions import PosBookDaily
from trading_intel.positions import book_data as D
from trading_intel.positions import labels as LB
from trading_intel.positions import vanna_book as VB
from trading_intel.positions import vs_reads as V

D0, D1, D2 = date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17)
EXP = date(2027, 1, 15)


def _eng():
    eng = create_engine("sqlite://")
    OiChainEod.__table__.create(eng)
    PosBookDaily.__table__.create(eng)
    return eng


def _chain(s, d, source, hh, rows):
    for k, cp, oi, iv in rows:
        s.add(OiChainEod(symbol="SPX", ts=datetime.combine(d, time(hh)), expiry=EXP, strike=k, cp=cp, dte=30,
                         oi=oi, iv=iv, source=source))


def test_books_naive_signed_mixed():
    rows = [{"root": "SPXW", "expiry": EXP, "strike": 7000.0, "cp": "P", "oi": 1000.0, "cust_pos": -200.0, "known": 200.0},
            {"root": "SPXW", "expiry": EXP, "strike": 7400.0, "cp": "C", "oi": 500.0, "cust_pos": 0.0, "known": 0.0}]
    b = VB.books(rows)
    assert b["naive"][("SPXW", EXP, 7000.0, "P")] == 1000.0 and b["naive"][("SPXW", EXP, 7400.0, "C")] == -500.0
    assert b["signed"] == {("SPXW", EXP, 7000.0, "P"): -200.0}
    assert b["mixed"][("SPXW", EXP, 7000.0, "P")] == pytest.approx(-200.0 + 800.0)


def test_naive_book_is_long_vanna_like_volsignals():
    """Customers long OTM puts + short OTM calls -> vol up adds customer short delta -> dealers SELL (negative)."""
    pos = {("SPXW", EXP, 6800.0, "P"): 10000.0, ("SPXW", EXP, 7400.0, "C"): -10000.0}
    ivs = {k: 0.18 for k in pos}
    assert VB.es_per_vol_pt(pos, ivs, 7100.0, D0) < 0
    assert all(v < 0 for v in LB.VS_VANNA_ES.values())
    assert "buy" in VB.plain(-3900) and "vol down" in VB.plain(-3900)


def test_close_ivs_prefers_close_then_od_then_next_morning(monkeypatch):
    monkeypatch.setattr(D, "MIN_IV_ROWS", 1)
    eng = _eng()
    with Session(eng) as s:
        _chain(s, D0, "convex_am", 0, [(7000.0, "P", 100, 0.25)])
        _chain(s, D0, "convex_eod", 16, [(7000.0, "P", 100, 0.20)])
        _chain(s, D1, "od_full:SPXW", 16, [(7000.0, "P", 100, 19.0)])
        _chain(s, D2, "convex_am", 0, [(7000.0, "P", 100, 0.22)])
        s.commit()
        iv, src = D.close_ivs(s, D0)
        assert src == "close" and iv[("SPXW", EXP, 7000.0, "P")] == pytest.approx(0.20)
        iv, src = D.close_ivs(s, D1)
        assert src == "optionsdata close" and iv[("SPXW", EXP, 7000.0, "P")] == pytest.approx(0.19)
        iv, src = D.close_ivs(s, date(2026, 12, 14))
        assert src.startswith("next 08:35")


def test_load_book_falls_back_to_same_day_closing_book():
    eng = _eng()
    with Session(eng) as s:
        _chain(s, D1, "convex_eod", 16, [(7000.0, "P", 321, 0.20)])
        s.commit()
        b = D.load_book(s, D1)
        assert b[("SPXW", EXP, 7000.0, "P")]["oi"] == 321
        assert D1 in D.book_dates(s, D0)


def _pos(s, d, spot, cust):
    s.add(PosBookDaily(date=d, symbol="SPX", root="SPXW", expiry=EXP, strike=7000.0, cp="P", oi=10000.0,
                       cust_pos=cust, known=abs(cust), spot=spot))


def test_hedge_split_uses_closing_ivs_and_says_skipped_session(monkeypatch):
    monkeypatch.setattr(D, "MIN_IV_ROWS", 1)
    monkeypatch.setattr(D, "spot_on", lambda s, d: {D0: 6900.0, D2: 7200.0}.get(d))
    monkeypatch.setattr(D, "close_on", lambda s, d: {D0: 6900.0, D2: 7200.0}.get(d))
    monkeypatch.setattr(V, "_vix_change", lambda s, a, b: -5.0)
    eng = _eng()
    with Session(eng) as s:
        _pos(s, D0, 6900.0, -500.0)
        _pos(s, D2, 7200.0, -600.0)
        _chain(s, D0, "convex_eod", 16, [(7000.0, "P", 10000, 0.25)])
        _chain(s, D2, "convex_eod", 16, [(7000.0, "P", 10000, 0.20)])
        _chain(s, date(2026, 12, 18), "convex_am", 0, [(7000.0, "P", 10000, 0.40)])  # pre-open marks: never used
        s.commit()
        out = V.hedge_split(s, date(2026, 12, 18))
    assert out["found"] and out["from"] == "2026-12-15" and out["to"] == "2026-12-17"
    assert out["skipped"] == ["2026-12-16"]
    assert out["iv_src"] == {"from": "close", "to": "close"}
    assert out["note"] and "2026-12-18" in out["note"]
    # naive book (customers long the put) is long vanna: vol fell 5 pts -> dealers bought
    assert out["vol_vs"] > 0 and out["vanna_vs_es_per_pt"] < 0
    assert "Missing book: 2026-12-16" in out["read"]


def test_one_read_dealers_shows_vs_sized_vanna():
    from trading_intel.synthesis.one_read import dealers

    p = dealers({"spot": 7300, "house": {"flip": 7100},
                 "hedge": {"vanna_vs_es_per_pt": -3900, "vol_vs": 8000, "from": "2026-12-15", "to": "2026-12-17",
                           "skipped": ["2026-12-16"]}})
    rows = dict(p["rows"])
    assert "buy ~3,900 ES" in rows["Vanna (sized to VolSignals)"]
    assert "+8000 ES" in rows["Last vol bucket"] and "12-16" in rows["Last vol bucket"]
    assert p["es_per_vol_pt"] == -3900


def test_index_walls_am_retries_index_root_then_fails(monkeypatch):
    from trading_intel.errors import TradingIntelError
    from trading_intel.scheduler.jobs import index_walls_am as job

    monkeypatch.setattr(job, "is_trading_session", lambda d=None: True)
    eng = _eng()
    future = pd.Timestamp(date.today()) + pd.Timedelta(days=30)
    chain = pd.DataFrame([{"expiration": future, "strike": 7500.0, "opt_kind": "call", "oi": 100, "oi_change": 1,
                           "volume": 5, "gxoi": 1.0, "dxoi": 1.0, "vxoi": 1.0, "gamma": 0.0, "delta": 0.5, "iv": 0.18}])
    tries: list[str] = []

    class _Flaky:
        def chain_long(self, symbol, **kw):
            tries.append(symbol)
            if symbol == "SPX" and tries.count("SPX") == 1:
                raise TradingIntelError("vendor timeout")
            return chain

    class _Settings:
        index_roots = ["SPX", "SPY"]
        chain_exclude_roots: set = set()

    with Session(eng) as s:
        job.run(s, _Flaky(), settings=_Settings(), include_stocks=False, retry_wait=0)
    assert tries == ["SPX", "SPY", "SPX"]

    class _Down:
        def chain_long(self, symbol, **kw):
            raise TradingIntelError("vendor down")

    with Session(eng) as s, pytest.raises(TradingIntelError, match="SPX"):
        job.run(s, _Down(), settings=_Settings(), include_stocks=False, retry_wait=0)


def test_data_watch_watches_the_morning_book_and_pos_book_lag():
    from trading_intel.scheduler.jobs import data_watch as W

    assert any(t == "oi_chain_eod" and "convex_am" in w for t, _c, w, _l, _o in W.WATCH)
    assert [lag for t, _c, _w, lag, _o in W.WATCH if t == "pos_book_daily"] == [1]


def test_vol_bucket_ignores_last_day_iv():
    near, far = ("SPX", D2 + __import__("datetime").timedelta(days=1), 6500.0, "P"), ("SPXW", EXP, 6500.0, "P")
    mix = V.vol_mix({near: 0.30, far: 0.20}, {near: 0.90, far: 0.18}, D2)
    assert mix[near] == 0.30 and mix[far] == 0.18
