"""'Is it SAFE for new buying?' card (2026-11-23) - pure math + reader on SQLite + phone page."""
from __future__ import annotations

import importlib.util
import math
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.market import safe_buy as sb
from trading_intel.memory.models import BreadthSnapshot, VixData
from trading_intel.memory.models_equity import EquityBar

D0 = date(2025, 1, 6)


def _days(n):
    out, d = [], D0
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _up(n, start=100.0, step=0.004):
    return [start * (1 + step) ** i + 0.8 * math.sin(i / 3) for i in range(n)]


def test_uptrend_passes_everything():
    n = 400
    c = _up(n)
    r = sb.index_checks(_days(n), c, [1e6] * n)
    assert all(r["trend"][k] for k in ("sma13w_rising", "sma34w_rising", "ema13w_above_34w"))
    assert r["safe"]["ema8_above_20"] and r["safe"]["above_50d"] and r["safe"]["above_13w_ema"]
    assert r["safe"]["force13_pos"] is True and r["safe"]["macd_12_25_5_pos"] in (True, False)


def test_crash_fails_safe_checks():
    n = 400
    c = _up(n - 30) + [_up(n - 30)[-1] * (1 - 0.01 * i) for i in range(1, 31)]
    r = sb.index_checks(_days(n), c, [1e6] * n)
    assert r["safe_now"] is False
    assert r["safe"]["ema8_above_20"] is False and r["safe"]["above_50d"] is False
    assert r["safe"]["force13_pos"] is False and r["elder_day"] in ("red", "blue")


def test_no_volume_means_no_force_reading():
    n = 300
    r = sb.index_checks(_days(n), _up(n), [None] * n)
    assert r["safe"]["force13_pos"] is None and r["checked"] == 8 and r["safe_now"] is False


def test_atr_model_flips_bear_on_a_drop_and_back():
    up = _up(200)
    drop = [up[-1] * (1 - 0.02 * i) for i in range(1, 15)]
    hi = [x * 1.005 for x in up + drop]
    lo = [x * 0.995 for x in up + drop]
    a = sb.atr_trend(hi, lo, up + drop)
    assert a["bull"] is False and a["line"] > drop[-1]
    b = sb.atr_trend(hi[:200], lo[:200], up)
    assert b["bull"] is True and b["line"] < up[-1]


@pytest.fixture
def session():
    eng = create_engine("sqlite://")
    for t in (EquityBar, VixData, BreadthSnapshot):
        t.__table__.create(eng)
    with Session(eng) as s:
        yield s


def test_reader_and_page(session):
    n = 400
    days = _days(n)
    for sym in ("SPX", "QQQ", "SPY", "IWM"):           # TSX left out on purpose -> "no data" column
        for d, c in zip(days, _up(n)):
            session.add(EquityBar(symbol=sym, date=d, open=c, high=c * 1.004, low=c * 0.996, close=c,
                                  volume=None if sym == "SPX" else 1_000_000))
    for i, d in enumerate(days[-60:]):
        session.add(VixData(date=d, vix=30.0 - 0.1 * i))
    session.add(BreadthSnapshot(id=1, ts=days[-1], source="nyse_nasdaq", new_lows=120, n_constituents=5000))
    session.commit()
    r = sb.read(session)
    assert r["indexes"]["TSX"]["missing"] is True
    assert r["as_of"] == days[-1].isoformat()
    assert r["mood"]["atr"]["bull"] is True and r["mood"]["ret12m"]["pct"] > 0
    assert r["mood"]["vix"]["above20"] is False and r["mood"]["new_lows"]["lows"] == 120
    spec = importlib.util.spec_from_file_location(
        "safe_buy_report", Path(__file__).resolve().parents[2] / "scripts" / "safe_buy_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    page = mod.render(r)
    assert "Safe for new buying?" in page and "<script" not in page
    assert "Weekly MACD bar rising" in page and "Passed" in page   # 2026-12-04: check grid (standard look)
    assert page.count("✓") + page.count("✗") + page.count(">–<") >= 4 * (9 + 4)
