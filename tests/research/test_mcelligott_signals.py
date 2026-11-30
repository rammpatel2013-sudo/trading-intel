"""monday1 #25 (2026-11-25): McElligott signals S1-S3 as pure functions."""
from __future__ import annotations

import math
from datetime import date, timedelta

from trading_intel.research import mcelligott_signals as ms


def _days(n: int) -> list[date]:
    return [date(2010, 1, 1) + timedelta(days=i) for i in range(n)]


def test_stats_spacing_and_rank() -> None:
    assert ms.spaced([1, 2, 30, 31, 70], 21) == [1, 30, 70]
    assert ms.stats([0.01, -0.02, 0.03])["up_share"] == round(2 / 3, 3)
    xs = list(range(100))
    assert ms.pctile_rank(xs, 99) == 1.0 and ms.pctile_rank(xs, 10) is None


def test_s1_fires_on_a_skew_jump_at_the_high() -> None:
    n = 400
    spx = [100 * (1.0005 ** i) for i in range(n)]               # always at the high
    skew = [120.0 + (0.0 if i < 300 else 15.0) for i in range(n)]
    vix = [15.0] * n
    out = ms.s1_skew_steepening(_days(n), spx, skew, vix)
    assert out["n_events"] >= 1 and out["events"][0] == str(_days(n)[300])
    assert out["spx_21d"]["n"] >= 1 and "vix_21d" in out


def test_s2_vol_control_projection_buys_after_a_shock_ages_out() -> None:
    n = 300
    spx, p = [], 100.0
    for i in range(n):
        p *= math.exp(0.04 if i == 200 else (0.002 if i % 2 else -0.002))
        spx.append(p)
    proj = ms.vol_control_projection(spx)
    # the 4% day sits in the OLDEST 21 days of the 63-day window -> it rolls out next month -> projected BUY
    assert proj[250] is not None and proj[250] > 0
    out = ms.s2_vol_control_megabuy(_days(n), spx, top=3)
    assert 1 <= out["n_events"] <= 3 and "spx_21d" in out and len(out["exposure_change"]) == out["n_events"]


def test_s3_low_correlation_events() -> None:
    n = 600
    corr = [40.0 + 0.01 * i for i in range(n)]
    corr[500] = 5.0
    spx = [100.0 + i * 0.1 for i in range(n)]
    out = ms.s3_low_correlation(_days(n), spx, corr)
    assert str(_days(n)[500]) in out["events"] and out["spx_63d"]["n"] >= 1


def test_script_runs_on_sqlite_and_renders(tmp_path) -> None:  # noqa: ANN001
    import importlib.util
    from pathlib import Path

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from trading_intel.memory.models import Base, IndexSkewDaily, QuoteDaily, VixData

    spec = importlib.util.spec_from_file_location(
        "mt", Path(__file__).resolve().parents[2] / "scripts" / "mcelligott_tests.py")
    mt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mt)  # type: ignore[union-attr]
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables[t] for t in ("quotes_daily", "vix_data", "index_skew_daily")])
    s = sessionmaker(bind=eng)()
    n, p = 900, 1000.0
    for i, d in enumerate(_days(n)):
        p *= math.exp(0.01 * math.sin(i / 9))
        s.add(QuoteDaily(symbol="SPX", date=d, open=p, high=p, low=p, close=p, volume=0))
        s.add(VixData(date=d, vix=15 + 5 * math.sin(i / 30)))
        s.add(IndexSkewDaily(date=d, cor1m=30 + 0.01 * i))
    s.commit()

    class NoCboe:
        def index_history(self, name):  # noqa: ANN001, ANN202
            return [(d, 120.0 + (10.0 if i == 700 else 0.0)) for i, d in enumerate(_days(n))] if name == "SKEW" else []

    o = mt.run(s, NoCboe())
    assert o["n_days"] == n and "S1" in o and "S2" in o and "S3" in o and o["sources"]["SKEW"].startswith("Cboe")
    html = mt.render(o)
    assert "S2 · biggest projected vol-control buys" in html and "<script" not in html
