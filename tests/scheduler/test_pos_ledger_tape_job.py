"""pos_ledger_tape on a scratch SQLite DB (2026-12-05): both rules, OI scoring, Convex agreement, idempotent re-run."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

import trading_intel.memory.models_ledger_tape  # noqa: F401
from trading_intel.memory.models import Base, OiChainEod, TasPrint
from trading_intel.memory.models_ledger_tape import PosTapeHealth, PosTapeLedger
from trading_intel.scheduler.jobs import pos_ledger_full as full
from trading_intel.scheduler.jobs import pos_ledger_tape as job

D1, D2 = date(2026, 11, 23), date(2026, 11, 24)
DEC18 = date(2026, 12, 18)


@pytest.fixture()
def s(monkeypatch):
    monkeypatch.setattr(full, "MIN_PM", 2)
    monkeypatch.setattr(full, "MIN_AM", 1)
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables[n] for n in
                                          ("oi_chain_eod", "tas_prints", "pos_tape_ledger", "pos_tape_health")])
    with Session(eng) as ses:
        yield ses


def _chain(s, d, k, cp, oi, vb, vs, src="cvx_full"):
    s.add(OiChainEod(symbol="SPX", ts=datetime(d.year, d.month, d.day), source=src, expiry=DEC18, strike=k, cp=cp,
                     dte=(DEC18 - d).days, oi=oi, vol_buy=vb, vol_sell=vs))


def _print(s, d, k, cp, size, ql, side, leg, ms):
    s.add(TasPrint(captured_at=datetime(2026, 12, 5), ts=datetime(d.year, d.month, d.day, 10, 0, 0, ms), trade_date=d, symbol=f"SPXW{k}{cp}", root="SPXW",
                   expiry=DEC18, strike=k, cp=cp, side=side, price=1.0, size=size, source="t", quote_loc=ql,
                   spread_leg=leg, is_financing=False))


def _fill(s):
    for d in (D1, D2):
        _chain(s, d, 6800.0, "P", 1000 if d == D1 else 150, 100, 0)
        _chain(s, d, 6700.0, "P", 1000, 0, 100)
        _chain(s, d, 7000.0, "C", 10, 0, 0, src="cvx_full_set")
    # D1: a put vertical bought; the long leg prints at MID, so only the package rule signs it
    _print(s, D1, 6800.0, "P", 200, "mid", "buy", True, 1000)
    _print(s, D1, 6700.0, "P", 200, "at_bid", "sell", True, 1000)
    _print(s, D2, 6800.0, "P", 5, "at_ask", "buy", False, 2000)
    s.commit()


def test_both_rules_scored(s):
    _fill(s)
    out = job.run(s)
    assert [r["day"] for r in out] == ["2026-11-23", "2026-11-24"]
    led = {(r.trade_date, r.rule, r.strike): r for r in s.scalars(select(PosTapeLedger))}
    assert led[(D1, "pkg", 6800.0)].net == 200 and led[(D1, "pkg", 6700.0)].net == -200
    assert (D1, "leg", 6800.0) not in led and led[(D1, "leg", 6700.0)].net == -200
    assert led[(D2, "pkg", 6800.0)].pos == 205 and led[(D2, "pkg", 6800.0)].cvx_net == 100
    h = {(r.as_of_date, r.rule, r.grp, r.book): r for r in s.scalars(select(PosTapeHealth))}
    # morning D2: pkg book 200 long the 6800P vs OI 150 -> that contract is above OI
    assert h[(D2, "pkg", "all", "pos")].impossible_n == 1
    assert h[(D2, "leg", "all", "pos")].impossible_n == 0
    # D1 agreement with Convex: pkg 400 of 400 contracts agree, leg 200 of 200
    assert h[(D1, "pkg", "all", "pos")].agree_cvx_pct == 100.0
    assert job.show(s)[0].startswith("all mornings")


def test_rerun_changes_nothing(s):
    _fill(s)
    job.run(s)
    n = s.scalar(select(func.count()).select_from(PosTapeLedger))
    assert job.run(s) == []
    assert s.scalar(select(func.count()).select_from(PosTapeLedger)) == n
    job.run(s, rebuild_from=D2)
    assert s.scalar(select(func.count()).select_from(PosTapeLedger)) == n
