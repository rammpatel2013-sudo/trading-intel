"""THE implied-vol / skew calculation, its chain reader, the owner job and the checks (2026-12-22)."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import trading_intel.memory.models_compass  # noqa: F401
from trading_intel.market.clean_book import b76
from trading_intel.memory.models import Base, IndexSkewDaily, OiChainEod, QuoteDaily, SourceCheck, VixData
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.scheduler.jobs import compass as CJ
from trading_intel.scheduler.jobs import house_vol as J
from trading_intel.scheduler.jobs import source_check as SC
from trading_intel.vol import house_chain as HC
from trading_intel.vol import house_vol as H

DAY = date(2026, 12, 21)
ASOF = datetime(2026, 12, 21, 16)
DTES = [2, 3, 4, 7, 8, 9, 10, 11, 14, 18, 25, 32, 39, 60, 74, 88, 116]
ROOT = Path(__file__).resolve().parents[2]


def true_iv(k: float, f: float, dte: float) -> float:
    """Known answer: near-dated vol 20.8, 30-day 13.7; puts dearer than calls."""
    atm = float(np.interp(dte, [3, 10, 30, 90, 180], [0.208, 0.15, 0.137, 0.156, 0.165]))
    return atm - 0.30 * np.log(k / f) * np.sqrt(30 / dte)


def chain(spot: float = 700.0, carry: float = 0.0, *, vendor_iv: float = 0.5, dtes=DTES, half: float = 0.02) -> list[dict]:
    out = []
    for n in dtes:
        e = DAY + timedelta(days=n)
        t = n / 365
        f = spot * np.exp(carry * t)
        for k in np.arange(round(spot * 0.75), round(spot * 1.2), max(1, round(spot / 350))):
            v = true_iv(float(k), f, n)
            for cp in ("C", "P"):
                m = float(b76(f, np.array([float(k)]), np.array([v]), t, np.array([cp == "C"]))[0])
                out.append({"expiry": e, "strike": float(k), "cp": cp, "bid": round(max(m - half, 0), 4), "ask": round(m + half, 4),
                            "iv": vendor_iv, "am": False})
    return out


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    T = Base.metadata.tables
    Base.metadata.create_all(eng, tables=[T[t] for t in ("oi_chain_eod", "compass_daily", "quotes_daily", "vix_data", "tickers",
                             "index_skew_daily", "greeks_snapshots", "source_checks", "vol_surface_cm", "macro_series",
                             "skew_snapshots", "iv_tenor_snapshots") if t in T])
    HC.clear()
    with Session(eng) as s:
        yield s
    HC.clear()


def store(db, sym, source, rows, *, ts=datetime(2026, 12, 21, 16), oi=100):
    for r in rows:
        db.add(OiChainEod(symbol=sym, ts=ts, source=source, expiry=r["expiry"], strike=r["strike"], cp=r["cp"], iv=r["iv"], oi=oi,
                          dte=(r["expiry"] - ts.date()).days, delta=0.9, bid_price=r["bid"], ask_price=r["ask"]))
    db.commit()


# ── the calculation ────────────────────────────────────────────────────
def test_thirty_days_is_thirty_days_not_the_nearest_expiries():
    s = H.summary(H.read_chain(chain(), ASOF))
    assert s["iv30"] == pytest.approx(0.137, abs=0.002)             # the old job answered 0.21 on this shape
    assert s["iv60"] == pytest.approx(0.147, abs=0.003) and s["iv90"] == pytest.approx(0.156, abs=0.003)
    assert s["iv30"] != s["iv60"] and s["why"] == {}


def test_skew_sign_and_size_survive_carry_and_ignore_the_vendor_iv():
    a = H.summary(H.read_chain(chain(vendor_iv=0.01), ASOF))
    b = H.summary(H.read_chain(chain(carry=-0.04, vendor_iv=3.0), ASOF))   # a stock paying 4%: a wrong forward tilts skew
    assert a["skew25_30"] > 0.01 and a["put25_30"] > a["iv30"] > a["call25_30"]
    assert b["skew25_30"] == pytest.approx(a["skew25_30"], abs=0.001) and b["iv30"] == pytest.approx(a["iv30"], abs=0.001)


def test_blank_with_a_reason_never_a_nearer_expiry():
    s = H.summary(H.read_chain(chain(dtes=[2, 3, 4]), ASOF))
    assert s["iv30"] is None and s["skew25_30"] is None and s["why"]["iv30"] == "no expiry near this date"
    one_side = [r for r in chain() if r["cp"] == "C"]
    assert H.summary(H.read_chain(one_side, ASOF))["why"]["iv30"] == "no forward"
    assert H.summary([])["iv30"] is None


def test_bad_quotes_are_not_prices():
    assert H.clean_mid(0, 1.0) is None and H.clean_mid(1.2, 1.0) is None and H.clean_mid(None, 1.0) is None
    assert H.clean_mid(0.05, 1.04) is None and H.clean_mid(1.0, 1.1) == pytest.approx(1.05)


def test_solved_rows_feed_the_old_surface_builder_the_same_answer():
    from trading_intel.greeks.surface import build_delta_surface
    from trading_intel.scheduler.jobs.iv_tenor_snapshots import cm_interp

    ex = H.read_chain(chain(), ASOF)
    df = pd.DataFrame(H.solved_rows(ex))
    df["expiration"] = pd.to_datetime(df["expiration"])
    sf = build_delta_surface(df, n_expiries=80, ref=DAY)
    i = int(np.argmin(np.abs(sf.deltas - 25)))
    p, c = cm_interp(sf.dte, sf.iv_put[:, i], 30), cm_interp(sf.dte, sf.iv_call[:, i], 30)
    s = H.summary(ex)
    assert p - c == pytest.approx(s["skew25_30"], abs=0.002)
    assert cm_interp(sf.dte, sf.atm_iv, 30) == pytest.approx(s["iv30"], abs=0.002)


# ── the reader ─────────────────────────────────────────────────────────
def test_source_order_and_never_the_morning_book_or_another_day(db):
    store(db, "SPY", "convex_am", chain(), ts=datetime(2026, 12, 21))
    assert HC.closing_rows(db, "SPY", DAY) == ([], None)
    store(db, "SPY", "cvx_full", chain(), ts=datetime(2026, 12, 21))
    assert HC.closing_rows(db, "SPY", DAY)[1] == HC.OWN_CVX
    store(db, "SPY", "od_full:SPY", chain())
    store(db, "SPY", "od_full:B1SPY", chain(spot=70))
    rows, src = HC.closing_rows(db, "SPY", DAY)
    assert src == HC.OWN_OD and min(r["strike"] for r in rows) > 500       # adjusted root left out
    assert HC.closing_rows(db, "SPY", DAY + timedelta(days=1)) == ([], None)
    assert HC.solved_chain(db, "SPY", DAY + timedelta(days=1)) is None


# ── the owner job ──────────────────────────────────────────────────────
def test_owner_row_index_extras_and_heals(db):
    store(db, "SPX", "od_full:SPXW", chain(spot=7000))
    store(db, "SPY", "od_full:SPY", chain())
    d, px = DAY, 7000.0
    rng = np.random.default_rng(2)
    n = 0
    while n < 45:
        if d.weekday() < 5:
            db.add(QuoteDaily(symbol="SPX", date=d, open=px, high=px, low=px, close=px, volume=1, rv20=0.26))
            px, n = px * float(np.exp(rng.normal(0, 0.01))), n + 1
        d -= timedelta(days=1)
    db.add(VixData(date=DAY, vix=17.0, vrp=-13.0, vvix=88.0, vix9d=15.0))
    db.add(IndexSkewDaily(date=DAY, spx_rr_25d_30d=0.0219))
    db.commit()
    out = J.early(db, DAY)
    assert out["solved"] == 2
    spx = db.get(CompassDaily, ("SPX", DAY))
    spy = db.get(CompassDaily, ("SPY", DAY))
    assert spx.iv30 == pytest.approx(0.137, abs=0.002) and spx.skew_src == "own" and spx.iv_src == "own_od"
    assert spx.close == pytest.approx(7000) and spx.hv10 and spx.hv30 and spx.carry == pytest.approx(spx.iv30 - spx.hv10)
    assert spy.close is None and abs(spx.skew25 - spy.skew25) < 0.002
    J.heal_vix(db, days=4000)
    J.heal_index_skew(db, days=4000)
    assert db.get(VixData, DAY).vrp == pytest.approx(-9.0)
    ix = db.get(IndexSkewDaily, DAY)
    assert ix.spx_rr_25d_30d == pytest.approx(spx.skew25) and ix.vvix == 88.0 and ix.vix9d == 15.0


def test_compass_overlay_own_wins_bank_keeps_the_rest():
    bank = {"AAA": pd.DataFrame({"symbol": "AAA", "date": [DAY - timedelta(days=1), DAY], "iv30": [0.30, 0.31], "iv90": [0.3, 0.3],
                                 "ts_30_90": [1.0, 1.0], "skew25_30": [-0.05, -0.05], "iv60": [0.3, 0.3], "skew25_60": [0, 0],
                                 "gex_total": [5.0, 6.0]})}
    own = pd.DataFrame([{"symbol": s, "date": DAY, "iv30": 0.25, "skew25_30": 0.03, "iv60": 0.26, "skew25_60": 0.02, "iv90": 0.27,
                         "ts_30_90": 0.93, "put25_30": 0.27, "call25_30": 0.24, "iv_src": "own_cvx", "vol_why": None}
                        for s in ("AAA", "BBB")])
    o = CJ.overlay_own(bank, own)
    a = o["AAA"].set_index("date")
    assert a.loc[DAY, "iv30"] == 0.25 and a.loc[DAY, "skew25_30"] == 0.03 and a.loc[DAY, "gex_total"] == 6.0
    assert a.loc[DAY - timedelta(days=1), "iv30"] == 0.30 and CJ._own_src(o["AAA"], DAY) == "own_cvx"
    assert CJ._own_src(o["AAA"], DAY - timedelta(days=1)) is None and len(o["BBB"]) == 1
    assert CJ.overlay_own(bank, own.iloc[:0]) is bank


def test_stock_tables_repeat_the_owner(db):
    from trading_intel.scheduler.jobs import iv_term_snapshots, skew_snapshots

    class S:
        iv_term_dtes, iv_tenor_deltas, iv_tenor_symbols = [30, 60, 90], [15.0, 25.0, 50.0], ["SPY"]

    store(db, "AAA", "convex_eod", chain(), ts=datetime(2026, 12, 21))
    db.add(CompassDaily(symbol="BBB", date=DAY, iv30=0.4, iv60=0.41, iv90=0.42, skew25=0.05, skew25_60=0.04, put25_30=0.43,
                        call25_30=0.38, skew_src="bank"))
    db.commit()
    J.fill(db, DAY, ["AAA"])
    own = db.get(CompassDaily, ("AAA", DAY))
    rows = {(r["symbol"], r["horizon_dte"]): r for r in skew_snapshots.build_rows(db, S(), as_of=DAY, symbols=["AAA", "BBB", "CCC"])}
    assert rows[("AAA", 30)]["rr_25d"] == own.skew25 and rows[("AAA", 30)]["atm_iv"] == own.iv30
    assert rows[("BBB", 30)]["rr_25d"] == 0.05 and rows[("BBB", 60)]["atm_iv"] == 0.41
    assert not any(k[0] == "CCC" for k in rows) and rows[("AAA", 90)]["rr_25d"] is not None
    assert skew_snapshots.build_rows(db, S(), as_of=DAY + timedelta(days=1), symbols=["AAA"]) == []      # never yesterday's
    t = {(r["symbol"], r["tenor_dte"]): r for r in iv_term_snapshots.build_rows(db, S(), as_of=DAY, symbols=["AAA", "BBB", "SPY"])}
    assert t[("AAA", 30)]["iv_atm"] == pytest.approx(own.iv30, abs=0.002) and t[("BBB", 90)]["iv_atm"] == 0.42
    assert not any(k[0] == "SPY" for k in t)                                # iv_tenor_snapshots owns the index rows


# ── the bank's skew ────────────────────────────────────────────────────
def test_bank_skew_has_the_call_put_gap_taken_out():
    from trading_intel.chain_bank import wings_paired

    k = np.arange(80, 121, 1.0)
    base = 0.30 - 0.2 * np.log(k / 100)
    d = np.clip(0.5 - 2.5 * (k - 100) / 100, 0.02, 0.98)

    def g(gap):
        return pd.concat([pd.DataFrame({"cp": "C", "strike": k, "iv": base - gap / 2, "delta": d}),
                          pd.DataFrame({"cp": "P", "strike": k, "iv": base + gap / 2, "delta": d - 1})])

    clean, off = wings_paired(g(0.0), 100.0), wings_paired(g(0.02), 100.0)
    assert clean[0] - clean[1] > 0 and off[0] - off[1] == pytest.approx(clean[0] - clean[1], abs=1e-6)
    assert wings_paired(g(0.06), 100.0) == (None, None)                     # gap over 10% of the IV: no skew
    broken = g(0.0)                                                         # 12/22 XLB: far calls quoted at 155%
    broken.loc[(broken["cp"] == "C") & (broken["strike"] >= 105), "iv"] = 1.55
    assert wings_paired(broken, 100.0) == (None, None)


# ── the nightly source check ───────────────────────────────────────────
def test_source_check_ok_off_and_not_checked(db):
    for s, iv, sk in (("SPX", 0.129, 0.047), ("SPY", 0.134, 0.062)):
        db.add(CompassDaily(symbol=s, date=DAY, iv30=iv, skew25=sk, skew_src="own"))
    db.commit()
    store(db, "AAPL", "od_full:AAPL", chain(spot=300))
    store(db, "AAPL", "convex_eod", chain(spot=300), ts=datetime(2026, 12, 21))
    r = {x["check_name"]: x for x in SC.run(db, DAY)}
    assert r["iv_spx_spy"]["status"] == "ok" and r["skew_spx_spy"]["status"] == "off"
    assert r["oi_od_vs_convex"]["status"] == "ok" and r["oi_od_vs_convex"]["value"] == 0
    assert r["close_fmp_vs_schwab"]["status"] == "not checked"
    SC.run(db, DAY)
    assert len(db.scalars(select(SourceCheck)).all()) == len(SC.LIMITS)


def test_schwab_replies_parse_and_odd_replies_are_empty():
    from trading_intel.clients import schwab_chain as S

    js = {"status": "SUCCESS", "callExpDateMap": {"2027-01-15:25": {"700.0": [{"bid": 1.0, "ask": 1.2, "openInterest": 5}]}},
          "putExpDateMap": {}}
    assert S.parse_chain(js)[(date(2027, 1, 15), 700.0, "C")] == {"bid": 1.0, "ask": 1.2, "oi": 5.0}
    assert S.parse_chain({"status": "FAILED"}) == {} and S.parse_chain(None) == {}
    assert S.parse_regular({"SPY": {"regular": {"regularMarketLastPrice": 731.5}}, "X": {}, "Y": None}) == {"SPY": 731.5}


def test_option_contracts_uses_buy_plus_sell():
    from types import SimpleNamespace as N

    from trading_intel.desk.metrics import option_contracts

    assert option_contracts(N(option_volume=3.1e6, call_buy=4e6, call_sell=4e6, put_buy=4e6, put_sell=4.2e6)) == 16.2e6
    assert option_contracts(N(option_volume=9.0, call_buy=0, call_sell=0, put_buy=None, put_sell=0)) == 9.0
    assert option_contracts(None) is None


# ── guards: the old mistakes can't come back ───────────────────────────
def test_no_job_builds_a_three_expiry_surface_or_reads_vendor_iv_for_skew():
    """``build_delta_surface`` without n_expiries keeps the 3 nearest expiries: fine for a front-expiry chart, never for a
    30 / 60-day number. And no nightly vol table may go back to the vendor's IV column or 'the newest chain'."""
    jobs = ROOT / "trading_intel" / "scheduler" / "jobs"
    bad = [p.name for p in jobs.glob("*.py") for m in re.finditer(r"build_delta_surface\(([^\n]*)", p.read_text(encoding="utf-8"))
           if "n_expiries" not in m.group(1)]
    assert not bad, f"pass n_expiries: {bad}"
    for f in ("vol_richness", "skew_snapshots", "iv_term_snapshots", "index_skew", "house_vol"):
        s = (jobs / f"{f}.py").read_text(encoding="utf-8")
        assert "OiChainEod.iv" not in s and "_latest_chain(" not in s, f"{f}: read vol/house_chain.py or compass_daily"


def test_only_the_owner_jobs_write_iv_and_skew():
    pat = re.compile(r'"skew25"\s*:|skew25\s*=\s*(?!None)[a-z_\[]')
    allowed = {"house_vol.py", "compass.py", "skew_history.py"}
    found = {p.name for p in (ROOT / "trading_intel" / "scheduler" / "jobs").glob("*.py")
             if pat.search(p.read_text(encoding="utf-8")) and "CompassDaily" in p.read_text(encoding="utf-8")}
    assert found - allowed - {"factor_desk.py", "convexity.py"} == set(), found


def test_repair_reports_a_skew_bigger_than_the_iv_and_a_drifted_mirror(db, monkeypatch):
    from trading_intel.memory.models import OiChainDaily

    OiChainDaily.__table__.create(db.get_bind(), checkfirst=True)
    db.add(OiChainDaily(id=1, symbol="XLB", ts=DAY, source="convex_eod"))
    db.add(CompassDaily(symbol="XLB", date=DAY, iv30=0.186, skew25=-1.353, skew_src="bank"))
    db.commit()
    monkeypatch.setattr(J, "LEFT_MAX", 0)
    monkeypatch.setattr(J, "bank_backfill", lambda s, n: {})
    monkeypatch.setattr(J, "late", lambda s, d, st: {"day": d.isoformat()})
    monkeypatch.setattr("trading_intel.memory.number_owners.mirror_check", lambda s, d: [])
    assert J.repair(db, 35)["check"].startswith("failed: 1 skews")
    db.query(CompassDaily).filter_by(symbol="XLB").update({"skew25": None})
    assert "check" not in J.repair(db, 35)


# ── 2026-12-26: the tables built from the owner are refreshed after the evening compass ──
def test_after_compass_waits_for_the_solved_chains_then_refreshes(db, monkeypatch):
    calls = []
    monkeypatch.setattr(J, "follow", lambda s, d, st=None, final=False: calls.append((d, final)) or {"x": "ok"})
    db.add(CompassDaily(symbol="AAPL", date=DAY, iv30=0.2, iv_src="own_od"))
    db.commit()
    assert J.after_compass(db, DAY) == {} and calls == []            # the 16:35 run: only the index and big seven
    db.add(CompassDaily(symbol="XLB", date=DAY, iv30=0.2, iv_src="own_cvx"))
    db.commit()
    assert J.after_compass(db, DAY) == {"x": "ok"} and calls == [(DAY, True)]


def test_chain_iv_is_the_owners_and_a_vendor_iv_is_left_alone(db):
    from trading_intel.memory.models import OiChainDaily

    OiChainDaily.__table__.create(db.get_bind(), checkfirst=True)
    for i, (sym, src) in enumerate((("XLB", "own_cvx"), ("VYX", "convex_eod")), 1):
        db.add(OiChainDaily(id=i, symbol=sym, ts=DAY, source="cvforge_bank", atm_iv_30d=0.5))
        db.add(CompassDaily(symbol=sym, date=DAY, iv30=0.2, iv_src=src))
    db.commit()
    assert J.heal_chain_iv(db, DAY) == 1 and J.heal_chain_iv(db, DAY) == 0
    got = {r.symbol: float(r.atm_iv_30d) for r in db.query(OiChainDaily)}
    assert got == {"XLB": 0.2, "VYX": 0.5}


def test_signals_only_on_complete_rows(db, monkeypatch):
    from datetime import datetime

    from trading_intel.memory.models import SwingFeature
    from trading_intel.scheduler.jobs import swing_signals

    SwingFeature.__table__.create(db.get_bind(), checkfirst=True)
    monkeypatch.setattr(J, "eastern_now", lambda: datetime(DAY.year, DAY.month, DAY.day, 19, 10))
    monkeypatch.setattr(swing_signals, "run", lambda s, as_of: 3)
    db.add(SwingFeature(id=1, symbol="AAPL", ts=DAY, gex=None))
    db.commit()
    assert J._signals(db, DAY, final=False) == "waits for the evening compass"
    assert J._signals(db, DAY, final=True) == 3
    db.query(SwingFeature).update({"gex": 1.0})
    assert J._signals(db, DAY, final=False) == 3
    monkeypatch.setattr(J, "eastern_now", lambda: datetime(2030, 1, 2, 19, 10))
    assert J._signals(db, DAY, final=True) == "not today"
