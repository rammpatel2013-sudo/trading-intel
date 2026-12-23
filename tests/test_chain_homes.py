"""One home per option chain: no new table, writer or copy without a line in memory/chain_homes.py (2026-12-23)."""
import importlib
import pkgutil
import re
import subprocess
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import trading_intel.memory as mm
from trading_intel.chain_bank import closing as K
from trading_intel.memory import chain_homes as H
from trading_intel.memory.models import GreeksChain, GreeksSnapshot, OiChainEod
from trading_intel.memory.models_equity import EquityBar

ROOT = Path(__file__).resolve().parents[1]
EXTRAS_MAX = 3          # second copies some files still read; lower it when one is gone, never raise it
TUE, MON, FRI = date(2026, 12, 22), date(2026, 12, 21), date(2027, 1, 15)
CLOSE = datetime(2026, 12, 22, 16, 5)
WRITES = re.compile(r"insert\(\s*(GreeksChain|OiChainEod)\b|(?:_insert|upsert)\(\s*\w+,\s*(GreeksChain|OiChainEod)\b"
                    r"|INSERT INTO (greeks_chain|oi_chain_eod)\b|(GreeksChain|OiChainEod)\.__table__")


def test_every_table_with_strikes_says_what_it_holds():
    for x in pkgutil.iter_modules(mm.__path__):
        if x.name.startswith("models"):
            importlib.import_module(f"trading_intel.memory.{x.name}")
    from trading_intel.memory.models import Base

    have = {n for n, t in Base.metadata.tables.items() if "strike" in t.c}
    new = sorted(have - set(H.CONTRACT_TABLES))
    assert not new, f"{new}: a pulled chain belongs in its home (memory/chain_homes.py); anything else gets a line in CONTRACT_TABLES"


def test_only_the_listed_files_write_a_chain():
    files = subprocess.run(["git", "ls-files", "--", "trading_intel", "scripts"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split()
    writes = {f for f in files if f.endswith(".py") and "/memory/" not in f and (ROOT / f).is_file()
              and WRITES.search((ROOT / f).read_text(encoding="utf-8", errors="replace"))}
    assert not writes - set(H.WRITERS), f"new chain writer {sorted(writes - set(H.WRITERS))}: read chain_bank/closing.py instead"


def test_the_extra_copies_only_get_fewer():
    assert len(H.extras()) == EXTRAS_MAX
    assert {p.kind for p in H.PLACES} == {"home", "backup", "morning", "minute", "extra", "retired"}


def test_the_nightly_look_names_each_problem():
    good = {("greeks_chain", "cvforge_bank"): 1, ("oi_chain_eod", "od_full:NVDA"): 1, ("oi_chain_eod", "convex_eod"): 1}
    assert H.judge("NVDA", good) == []
    assert "saved 2 times" in H.judge("NVDA", {**good, ("greeks_chain", "cvforge_bank"): 2})[0]
    assert "retired copy" in H.judge("NVDA", {**good, ("greeks_chain", "convex"): 1})[0]
    assert "nobody listed" in H.judge("NVDA", {**good, ("greeks_chain", "newvendor"): 1})[0]
    assert "backup is used" in H.judge("SPX", {("oi_chain_eod", "od_full:SPX"): 1})[0]
    assert H.judge("SPX", {("oi_chain_eod", "cvx_full"): 1, ("oi_chain_eod", "cvx_full_set"): 1, ("greeks_chain", "convex_min"): 405}) == []


@pytest.fixture()
def s():
    eng = create_engine("sqlite://")
    for t in (GreeksChain, GreeksSnapshot, OiChainEod, EquityBar):
        t.__table__.create(eng)
    with Session(eng) as x:
        yield x


def bank(s, sym, ts, strike, root=None, exp=FRI, oi=5):
    s.add(GreeksChain(symbol=sym, ts=ts, source="cvforge_bank", root=root or sym, expiry=exp, strike=strike, cp="C", oi=oi, spot=100.0))


def eod(s, sym, src, day, strike, exp=FRI, hour=0):
    s.add(OiChainEod(symbol=sym, ts=datetime(day.year, day.month, day.day, hour), source=src, expiry=exp, strike=strike, cp="C", oi=7))


def test_a_stock_reads_the_closing_pull_only(s):
    for ts in (datetime(2026, 12, 22, 10, 5), CLOSE):
        s.add(GreeksSnapshot(symbol="NVDA", ts=ts, source="cvforge_bank", spot=100.0))
        bank(s, "NVDA", ts, 110.0)
    bank(s, "NVDA", CLOSE, 100.0, root="NVDA1")         # adjusted contract
    bank(s, "NVDA", CLOSE, 100.0, exp=TUE)                # expired that afternoon
    bank(s, "NVDA", CLOSE, 180.0)                         # 80% away
    eod(s, "NVDA", "od_full:NVDA", MON, 120.0, hour=16)   # Monday: only the backup has it
    s.add(GreeksChain(symbol="NVDA", ts=datetime(2026, 11, 2, 19, 10), source="convex", root="", expiry=FRI, strike=90.0, cp="C"))
    s.commit()
    got = K.runs(s, "nvda", 5, today=date(2026, 12, 23))
    assert [(r.day, r.place) for r in got] == [(TUE, "bank"), (MON, "od"), (date(2026, 11, 2), "old")]
    assert [[x.strike for x in K.rows(s, "NVDA", r)] for r in got] == [[110.0], [120.0], [90.0]]


def test_an_index_reads_convex_and_falls_back_to_optionsdata(s):
    eod(s, "SPX", "cvx_full_set", TUE, 7300.0)
    eod(s, "SPX", "cvx_full", TUE, 7300.0)
    eod(s, "SPX", "cvx_full", TUE, 20000.0)
    eod(s, "SPX", "convex_eod", TUE, 7000.0, hour=16)
    eod(s, "SPX", "od_full:SPXW", TUE, 7100.0, hour=16)
    eod(s, "SPX", "od_full:SPXW", MON, 7200.0, hour=16)
    s.add(EquityBar(symbol="SPX", date=TUE, close=7318.0))
    s.commit()
    got = K.runs(s, "SPX", 2, today=TUE)
    assert [(r.day, r.place) for r in got] == [(TUE, "full"), (MON, "od")]
    assert [x.source for x in K.rows(s, "SPX", got[0])] == ["cvx_full", "cvx_full_set"]
    assert [x.strike for x in K.rows(s, "SPX", got[1])] == [7200.0]


def test_the_half_day_close_counts():
    assert K.is_close(datetime(2026, 12, 24, 13, 5)) and not K.is_close(datetime(2026, 12, 24, 16, 5))
    assert K.is_close(CLOSE) and not K.is_close(datetime(2026, 12, 22, 10, 5))
