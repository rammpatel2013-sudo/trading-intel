"""2026-12-02: evening exposures from our own closing bank (no Convex call) + the nightly shadow compare."""
from __future__ import annotations

import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.chain_bank.eod_source import BankChainSource, closing_ts
from trading_intel.greeks.black_scholes import bs_charm
from trading_intel.greeks.exposures import compute_exposures
from trading_intel.memory.models import Base, GreeksChain, GreeksSnapshot
from trading_intel.scheduler.jobs import greeks_bank_shadow as job

DAY = date(2026, 12, 1)
TS = datetime(2026, 12, 1, 16, 5)
EXPS = [date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 18)]


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'b.db'}")
    Base.metadata.create_all(eng, tables=[GreeksChain.__table__, GreeksSnapshot.__table__])
    with Session(eng) as s:
        for e in EXPS:
            for k in np.arange(70, 131, 5.0):
                for cp in ("C", "P"):
                    g = 0.05 * np.exp(-((k - 100) / 12) ** 2)
                    # an OLD bank row: charm per DAY (Black-Scholes per year / 365), as written before 2026-12-12
                    ch = float(bs_charm(100.0, np.array([k]), np.array([0.3]),
                                        np.array([max((e - DAY).days, 0.04) / 365.0]))[0]) / 365.0
                    s.add(GreeksChain(symbol="AAA", ts=TS, expiry=e, strike=float(k), cp=cp, oi=1000, volume=50,
                                      delta=0.5 if cp == "C" else -0.5, gamma=g, vanna=0.1, charm=ch, iv=0.3,
                                      gxoi=g * 1000 * (1 if cp == "C" else 1.3), dxoi=(500 if cp == "C" else -600),
                                      vxoi=1.0, source="cvforge_bank", root="AAA", spot=100.0))
        s.add(GreeksChain(symbol="AAA", ts=datetime(2026, 12, 1, 11, 5), expiry=EXPS[2], strike=100.0, cp="C", oi=1,
                          source="cvforge_bank", root="AAA", spot=99.0))
        s.commit()
        yield s


def test_closing_ts_and_window(db):
    assert closing_ts(db, DAY) == TS
    src = BankChainSource(db, DAY)
    ch = src.chain("AAA")                                   # first 3 expiries AFTER the day, +-15%
    assert sorted(ch["expiration"].unique()) == ["2026-12-02", "2026-12-04", "2026-12-07"]
    assert ch["strike"].between(85, 115).all() and src._spot("AAA") == 100.0
    r0 = ch.iloc[0]
    want = bs_charm(100.0, np.array([r0["strike"]]), np.array([0.3]),
                    np.array([(date.fromisoformat(r0["expiration"]) - DAY).days / 365.0]))[0]
    assert r0["charm"] == pytest.approx(want, rel=1e-6)  # old per-day row -> per year (Convex units)


def test_exposures_use_the_locked_maths(db):
    src = BankChainSource(db, DAY)
    r = src.exposures("AAA")
    direct = compute_exposures(src.chain("AAA"), 100.0)
    assert r["gex_total"] == pytest.approx(direct["gex_total"]) and r["gex_total"] < 0     # puts heavier
    assert r["dex_total"] == pytest.approx(direct["dex_total"]) and r["spot"] == 100.0
    assert "gex_flip" in r and "dex_flip" in r


def test_shadow_writes_file_and_compares_with_convex(db, tmp_path, monkeypatch):
    monkeypatch.setattr(job, "effective_symbols", lambda s, st: ["AAA", "ZZZ"])
    out = tmp_path / "bank_eod"
    res = job.run(db, DAY, out_dir=out)
    assert set(res["names"]) == {"AAA"}                      # ZZZ not in the bank -> skipped, no crash
    assert not list(out.glob("compare_*.json"))             # no Convex rows yet -> compare waits
    b = res["names"]["AAA"]
    db.add(GreeksSnapshot(symbol="AAA", ts=datetime(2026, 12, 1, 18, 10), spot=100.2, gex_total=b["gex_total"] * 1.1,
                          dex_total=b["dex_total"], vex_total=b["vex_total"], chex_total=-b["chex_total"],
                          gex_flip=b["gex_flip"], atm_iv=0.31, source="convex"))
    db.commit()
    job.compare_pending(db, out)
    c = json.loads((out / "compare_20261201.json").read_text(encoding="utf-8"))
    assert c["names"] == 1 and c["gex_total"]["same_sign"] == 1.0
    assert c["gex_total"]["median_ratio"] == pytest.approx(1 / 1.1, abs=1e-3)
    assert c["chex_total"]["same_sign"] == 0.0
    assert job.compare_pending(db, out) == []               # done once


def test_no_bank_day_is_empty_not_an_error(db):
    assert BankChainSource(db, date(2026, 11, 30)).chain("AAA").empty
    assert job.shadow(db, date(2026, 11, 30), ["AAA"])["names"] == {}


def test_charm_per_year_tells_old_and_new_rows_apart():
    # 2026-12-12 unit fix: bank rows before it hold charm per DAY, after it per YEAR.
    from datetime import date as _d

    from trading_intel.chain_bank.eod_source import charm_per_year
    from trading_intel.greeks.black_scholes import bs_charm, years_to_expiry

    ks = np.arange(90, 111, 5.0)
    exp = pd.Series(pd.to_datetime(["2026-12-18"] * len(ks)))
    t = np.asarray(years_to_expiry(exp, _d(2026, 12, 1)), dtype=float)
    per_year = bs_charm(100.0, ks, np.full(len(ks), 0.3), t)
    base = pd.DataFrame({"expiration": exp.astype(str), "strike": ks, "spot": 100.0, "iv": 0.3})
    new = charm_per_year(base.assign(charm=per_year), _d(2026, 12, 1))
    old = charm_per_year(base.assign(charm=per_year / 365.0), _d(2026, 12, 1))
    assert np.allclose(new.to_numpy(), per_year) and np.allclose(old.to_numpy(), per_year)
