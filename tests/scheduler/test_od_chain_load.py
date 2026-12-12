"""od_chain_load - THE one optionsdata.ai loader (2026-12-12 Single Definition Plan, decision 4)."""
from __future__ import annotations

import csv
import gzip
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import Base, OiChainEod, PullCoverage
from trading_intel.scheduler.jobs import data_watch as dw
from trading_intel.scheduler.jobs import od_chain_load as L
from trading_intel.scheduler.jobs import pos_packages as pp

DAY, NXT = date(2026, 12, 10), date(2026, 12, 11)
HEAD = ["record", "iid", "symbol", "root", "expiration", "strike", "right", "iv", "mid", "delta", "gamma", "forward",
        "tau_minutes", "bid", "ask", "bid_time", "ask_time", "event_time", "vendor_day_volume", "open_interest"]


def _file(folder, sym="SPX", oi_add=0):
    folder.mkdir(parents=True, exist_ok=True)
    rows, iid = [], 0
    for root, exp in (("SPXW", "2026-12-18"), ("SPX", "2026-12-18"), ("SPXW", "2027-01-15")):
        for k in (5400, 6800, 6850, 8200):
            for right in ("C", "P"):
                iid += 1
                base = {h: "" for h in HEAD}
                rows.append({**base, "record": "contract", "iid": iid, "symbol": f"{root}{k}{right}", "root": root,
                             "expiration": exp, "strike": k, "right": right})
                rows.append({**base, "record": "option_analytics", "iid": iid, "iv": 0.2, "delta": 0.5, "gamma": 0.001})
                mid = max(6825 - k, 1) if right == "C" else max(k - 6825, 1)
                rows.append({**base, "record": "quote", "iid": iid, "bid": mid - 0.5, "ask": mid + 0.5})
                rows.append({**base, "record": "trade", "iid": iid, "vendor_day_volume": 10})
                rows.append({**base, "record": "oi", "iid": iid, "open_interest": 1000 + oi_add})
    with gzip.open(folder / f"{sym}.csv.gz", "wt", newline="") as fh:
        w = csv.DictWriter(fh, HEAD)
        w.writeheader()
        w.writerows(rows)
    with gzip.open(folder / f"{sym}_underlying.csv.gz", "wt", newline="") as fh:
        w = csv.DictWriter(fh, ["record", "expiration"])
        w.writeheader()
        for e in ("2026-12-18", "2027-01-15"):
            w.writerow({"record": "term", "expiration": e})


@pytest.fixture
def db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'od.db'}")
    Base.metadata.create_all(eng, tables=[OiChainEod.__table__, PullCoverage.__table__])
    with Session(eng) as s:
        yield s


def test_load_day_writes_contracts_and_coverage(db, tmp_path):
    _file(tmp_path / f"{DAY:%Y%m%d}")
    res = L.load_day(db, DAY, base=tmp_path)
    assert res["symbols"] == {"SPX": 24}
    rows = db.query(OiChainEod).all()
    assert {r.source for r in rows} == {"od_full:SPX", "od_full:SPXW"}          # AM monthly kept apart
    assert all(r.ts == datetime(2026, 12, 10, 16, 0) for r in rows)
    r = next(r for r in rows if r.strike == 6800 and r.cp == "C" and r.source == "od_full:SPXW")
    assert r.oi == 1000 and r.volume == 10 and r.gxoi == pytest.approx(1.0) and r.dte == 8
    cov = db.query(PullCoverage).one()
    assert cov.n_expiries == 2 and cov.n_listed == 2 and cov.strike_lo == 5400 and cov.strike_hi == 8200
    assert cov.spot == pytest.approx(6825, abs=30) and cov.lo_pct < -0.15
    L.load_day(db, DAY, base=tmp_path)                                         # re-run = same rows, no doubles
    assert db.query(OiChainEod).count() == 24


def test_pos_packages_reads_the_database_not_the_files(db, tmp_path):
    _file(tmp_path / f"{DAY:%Y%m%d}")
    _file(tmp_path / f"{NXT:%Y%m%d}", oi_add=250)
    L.load_day(db, DAY, base=tmp_path)
    L.load_day(db, NXT, base=tmp_path)
    doi = pp.oi_change(DAY, NXT, base=tmp_path / "nowhere", session=db)          # files not there: DB answers
    assert doi[("SPXW", date(2026, 12, 18), 6800.0, "C")] == 250
    assert doi[("SPX", date(2026, 12, 18), 6800.0, "C")] == 250
    assert doi == pp.oi_change(DAY, NXT, base=tmp_path)                         # same answer as the old file reader


def test_coverage_check(db, tmp_path):
    _file(tmp_path / f"{DAY:%Y%m%d}")
    L.load_day(db, DAY, base=tmp_path)
    issues = dw.coverage_issues(db, DAY)
    assert "SPY: no full-chain load" in issues and not any(i.startswith("SPX:") for i in issues)
