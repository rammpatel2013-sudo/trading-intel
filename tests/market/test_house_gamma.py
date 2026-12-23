"""One gamma row per name and one unit; no weekend bars; no expired contracts after the close (2026-12-23)."""

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from trading_intel import chain_bank as cb
from trading_intel.equity import panel, store
from trading_intel.market import house_gamma as hg
from trading_intel.memory.models import GreeksChain, GreeksSnapshot
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.memory.models_equity import EquityBar
from trading_intel.scheduler.jobs import foundation_heal as fh
from trading_intel.timeutils import is_bar_day

ROOT = Path(__file__).resolve().parents[2]
TUE = date(2026, 12, 22)


@pytest.fixture()
def s():
    eng = create_engine("sqlite://")
    for t in (GreeksSnapshot, GreeksChain, EquityBar, CompassDaily):
        t.__table__.create(eng)
    with Session(eng) as x:
        yield x


def _snap(s, sym, ts, src, gex, spot=100.0):
    s.add(GreeksSnapshot(symbol=sym, ts=ts, source=src, gex_total=gex, spot=spot))
    s.commit()


def test_full_chain_wins_for_stocks_and_convex_stays_for_the_rest(s):
    _snap(s, "NVDA", datetime(2026, 12, 22, 16, 5), "cvforge_bank", 5768.0, 134.8)
    _snap(s, "NVDA", datetime(2026, 12, 22, 19, 23), "convex", -129.0, 135.6)
    _snap(s, "SPX", datetime(2026, 12, 22, 18, 10), "convex", 147.0, 7317.0)
    _snap(s, "OLD", datetime(2026, 12, 1, 16, 5), "cvforge_bank", 5.0)
    _snap(s, "OLD", datetime(2026, 12, 22, 19, 23), "convex", 7.0)
    assert hg.latest_row(s, "nvda").gex_total == 5768.0
    assert hg.latest_row(s, "SPX").source == "convex" and hg.latest_row(s, "OLD").gex_total == 7.0
    assert hg.latest_row(s, "NONE") is None


def test_dollars_per_one_percent():
    assert hg.gex_usd(5768.267638, 134.796) == pytest.approx(104.8e6, rel=1e-3)      # the audit's NVDA number
    assert hg.gex_usd(None, 5) is None and hg.gex_usd(5, None) is None and hg.gex_usd(5, 0) is None
    assert hg.gex_usd(float("nan"), 5) is None
    assert [hg.money(x) for x in (104.8e6, -1.195e9, 2.5e6, -400.0, None)] == ["+$105M", "-$1.2B", "+$2.5M", "-$0K", "n/a"]


def test_history_tool_reads_the_full_chain_in_dollars(s):
    from trading_intel.mcp.tools import get_gamma_history

    for d, g in ((21, 100.0), (22, -50.0)):
        _snap(s, "NVDA", datetime(2026, 12, d, 16, 5), "cvforge_bank", g)
        _snap(s, "NVDA", datetime(2026, 12, d, 19, 23), "convex", 1.0)
    h = get_gamma_history(s, "NVDA", days=5)
    assert [r["gex_usd"] for r in h["rows"]] == [1e6, -5e5] and h["summary"]["current_gex_usd"] == -5e5
    assert "-$0.5M per 1%" in h["rows"][-1]["regime"] and h["source"].startswith("full")


def test_expired_contracts_leave_at_the_close_not_before():
    assert cb.expiry_floor(datetime(2026, 12, 22, 15, 5)) == TUE
    assert cb.expiry_floor(datetime(2026, 12, 22, 16, 5)) == date(2026, 12, 23)
    assert cb.expiry_floor(datetime(2026, 12, 24, 13, 5)) == date(2026, 12, 25)      # half day


def _chain(sym="SPY"):
    exp = [pd.Timestamp(TUE), pd.Timestamp(TUE), pd.Timestamp(2027, 1, 15), pd.Timestamp(2027, 1, 15)]
    d = pd.DataFrame({"symbol": sym, "root": sym, "cp": ["C", "P", "C", "P"], "expiry": exp, "strike": [100.0, 100, 101, 99],
                      "iv": 0.2, "delta": [0.5, -0.5, 0.5, -0.5], "gamma": [0.1, 0.5, 0.05, 0.02], "theta": 0.0, "vega": 0.1,
                      "oi": 100.0, "volume": 10.0, "px_close": 1.0, "px_vwap": 1.0, "spot": 100.0})
    return cb.add_greeks(d, TUE, TUE)


def test_snapshot_totals_without_expired_volume_with_it():
    d = _chain()
    mid = cb.snapshot_record(d, "SPY", TUE, datetime(2026, 12, 22, 15, 5), datetime(2026, 12, 22))
    end = cb.snapshot_record(d, "SPY", TUE, datetime(2026, 12, 22, 16, 5), datetime(2026, 12, 22))
    assert mid["gex_total"] == pytest.approx(10 - 50 + 5 - 2) and end["gex_total"] == pytest.approx(3.0)
    assert end["call_volume"] == mid["call_volume"] == 20.0 and end["n_contracts"] == 4


def test_heal_gamma_gives_the_nightly_number(s, monkeypatch):
    ts, d = datetime(2026, 12, 22, 16, 5), _chain()
    for i, r in enumerate(cb.chain_records(d, ts, ts)):
        s.add(GreeksChain(id=i + 1, **r))
    _snap(s, "SPY", ts, "cvforge_bank", -37.0)
    s.add(CompassDaily(symbol="SPY", date=TUE, gex=-37.0))
    s.commit()
    monkeypatch.setattr(fh, "eastern_today", lambda: date(2026, 12, 23))
    want = cb.snapshot_record(d, "SPY", TUE, ts, ts)
    for _ in range(2):                                  # safe to run again
        assert fh.heal_gamma(s, 3) == {"2026-12-22": 1}
        s.expire_all()
        row = s.execute(select(GreeksSnapshot)).scalar_one()
        for k in ("gex_total", "dex_total", "vex_total", "chex_total", "atm_iv"):
            assert getattr(row, k) == pytest.approx(want[k])
        assert s.execute(select(CompassDaily.gex)).scalar_one() == pytest.approx(3.0)


def test_bar_days():
    assert not is_bar_day("LH", date(2026, 12, 6)) and not is_bar_day("TSX", date(2026, 12, 6))
    assert not is_bar_day("LH", date(2026, 11, 26)) and is_bar_day("TSX", date(2026, 11, 26))
    assert is_bar_day("BCE.TO", date(2026, 5, 25)) and is_bar_day("LH", TUE)


def _bar(sym, d, c=1.0):
    return {"symbol": sym, "date": d, "open": c, "high": c, "low": c, "close": c, "volume": 1}


def test_writers_refuse_weekend_bars(s):
    assert store.upsert(s, EquityBar, [_bar("LH", date(2026, 12, 6)), _bar("LH", date(2026, 12, 7))], ["symbol", "date"]) == 1
    assert store.upsert(s, EquityBar, [_bar("LH", date(2026, 12, 6))], ["symbol", "date"]) == 0


def test_panel_skips_stray_days(s):
    days = [date(2026, 12, 1) + timedelta(days=i) for i in range(10)]
    for d in days:
        if d.weekday() < 5:
            s.add_all(EquityBar(**_bar(f"S{i}", d)) for i in range(20))
    s.add(EquityBar(**_bar("S1", date(2026, 12, 6))))
    s.add(EquityBar(**_bar("USDE", date(2026, 12, 5))))
    s.commit()
    p = panel.load_panel(s, days[0], [], {}, extra_symbols=[f"S{i}" for i in range(20)])
    assert p.dates == [d for d in days if d.weekday() < 5]
    assert panel.session_dates([(date(2024, 5, 24), 500), (date(2024, 5, 27), 3), (date(2024, 5, 28), 480)]) == [
        date(2024, 5, 24), date(2024, 5, 28)]            # Memorial Day 2024 is older than the holiday list
    assert panel.session_dates([]) == []


def test_weekend_bars_copied_then_removed_and_back(s, tmp_path):
    s.add_all([EquityBar(**_bar("LH", date(2026, 12, 6))), EquityBar(**_bar("LH", date(2026, 12, 7))),
               EquityBar(**_bar("TSX", date(2026, 11, 26)))])
    s.commit()
    r = fh.clean_bars(s, tmp_path)
    assert r["removed"] == 1 and s.execute(select(func.count()).select_from(EquityBar)).scalar() == 2
    assert fh.clean_bars(s, tmp_path) == {"removed": 0}
    assert fh.restore_bars(s, Path(r["copy"])) == 1 and s.get(EquityBar, ("LH", date(2026, 12, 6))) is not None


# Files that may still name the Convex source for a gamma row: SPX-only reads, the collectors' own checks, spot / date look-ups.
CONVEX_OK = {"trading_intel/market/house_gamma.py", "trading_intel/market/book_spot.py", "trading_intel/market/sell_gate.py",
             "trading_intel/market/week_map.py", "trading_intel/mcp/vol_tools.py", "trading_intel/mcp/exposure_tools.py",
             "trading_intel/scheduler/jobs/gex_transition.py", "trading_intel/scheduler/jobs/letters_digest.py"}


def test_no_new_reader_of_the_narrow_gamma_row():
    pat = re.compile(r"GreeksSnapshot\.source\s*==\s*[\"']convex[\"']")
    got = {p.relative_to(ROOT).as_posix() for p in (ROOT / "trading_intel").rglob("*.py")
           if pat.search(p.read_text(encoding="utf-8"))}
    assert got <= CONVEX_OK, f"read the row through market/house_gamma instead: {sorted(got - CONVEX_OK)}"
