"""2026-12-04 data fixes found by the report redesign: S&P 600 rail from stored bars, CBOE SKEW backfill,
broken surface horizon not banked, LETF rows get a price."""

from __future__ import annotations

from datetime import date

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.memory.models import IndexSkewDaily
from trading_intel.scheduler.jobs import breadth, index_skew


def test_small_cap_counts_needs_today_and_the_bar_before() -> None:
    d1, d2, d3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
    bars = {"A": [(d1, 10.0), (d2, 11.0), (d3, 10.5)], "B": [(d1, 5.0), (d2, 4.0)], "C": [(d3, 7.0)]}
    out = breadth.small_cap_counts(bars, [d2, d3])
    assert out[d2] == (1, 1, 2)   # A up, B down
    assert out[d3] == (0, 1, 1)   # A down; B has no d3 bar; C has no bar before


class _Cboe:
    def index_history(self, name: str) -> list[tuple[date, float]]:
        assert name == "SKEW"
        return [(date(2026, 11, 20), 139.0), (date(2026, 11, 23), 141.5)]


def test_backfill_cboe_skew_fills_only_missing_days() -> None:
    eng = create_engine("sqlite://")
    IndexSkewDaily.__table__.create(eng)
    s = Session(eng)
    s.add_all([IndexSkewDaily(date=date(2026, 11, 20)), IndexSkewDaily(date=date(2026, 11, 23)),
               IndexSkewDaily(date=date(2026, 11, 24)), IndexSkewDaily(date=date(2026, 11, 19), cboe_skew=137.0)])
    s.flush()
    n = index_skew.backfill_cboe_skew(s, _Cboe(), as_of=date(2026, 11, 24))
    got = {r.date: r.cboe_skew for r in s.query(IndexSkewDaily)}
    assert n == 2 and got[date(2026, 11, 20)] == 139.0 and got[date(2026, 11, 23)] == 141.5
    assert got[date(2026, 11, 24)] is None and got[date(2026, 11, 19)] == 137.0


def test_letf_rows_take_the_close_when_nav_is_empty() -> None:
    import importlib.util
    import pathlib

    spec = importlib.util.spec_from_file_location("lfr2", pathlib.Path("scripts/letf_flow_report.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    class _Row:
        def __init__(self, sym: str, ts: date, so: int) -> None:
            self.symbol, self.ts, self.shares_outstanding, self.nav = sym, ts, so, None

    class _Res:
        def __init__(self, rows: list) -> None:
            self._rows = rows

        def scalars(self) -> _Res:
            return self

        def all(self) -> list:
            return self._rows

    class _S:
        def execute(self, stmt, params=None):  # noqa: ANN001, ANN201
            if params is None:
                return _Res([_Row("TQQQ", date(2026, 12, 1), 100), _Row("TQQQ", date(2026, 12, 2), 110),
                             _Row("TQQQ", date(2026, 11, 29), 100)])
            return _Res([("TQQQ", date(2026, 12, 1), 50.0), ("TQQQ", date(2026, 12, 2), 52.0)])

    by = m.load_rows(_S(), date(2026, 11, 20))
    assert [(r.ts, r.nav) for r in by["TQQQ"]] == [(date(2026, 12, 1), 50.0), (date(2026, 12, 2), 52.0)]


def test_broken_rung_is_not_banked(monkeypatch) -> None:
    from types import SimpleNamespace

    import numpy as np

    from trading_intel.scheduler.jobs import vol_surface_cm as job

    surf = SimpleNamespace(n_expiries=2, dte=np.array([20.0, 40.0]), expiries=[date(2026, 12, 21), date(2027, 1, 10)],
                           deltas=[25.0, 50.0], iv_call=np.array([[0.12, 0.52], [0.12, 0.52]]),
                           iv_put=np.array([[0.18, 0.10], [0.18, 0.10]]))
    monkeypatch.setattr(job, "build_delta_surface", lambda *a, **k: surf)
    src = SimpleNamespace(chain_long=lambda *a, **k: pd.DataFrame({"x": [1]}), spot=lambda s: 7000.0)
    st = SimpleNamespace(vol_surface_cm_symbols=["SPX"], vol_surface_cm_dtes=[30])
    assert job.build_rows(src, st, as_of=date(2026, 12, 1)) == []
    surf.iv_put = np.array([[0.18, 0.51], [0.18, 0.51]])
    assert len(job.build_rows(src, st, as_of=date(2026, 12, 1))) == 4
