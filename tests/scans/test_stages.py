from __future__ import annotations

import numpy as np

from trading_intel.equity import sata as S
from trading_intel.scans import stages as T


def _mkt(n: int = 6, t: int = 220) -> tuple[np.ndarray, ...]:
    g = np.random.default_rng(3)
    c = 50 * np.exp(np.cumsum(g.normal(0.002, 0.03, (t, n)), axis=0))
    return c * 1.01, c, g.lognormal(13, 0.4, (t, n)), 100 * np.exp(np.cumsum(g.normal(0.001, 0.01, t)))


def test_same_answer_as_the_stages_page() -> None:
    h, c, v, b = _mkt()
    r, w = T.run(h, c, v, b, carry=False), S.score(c, h, v, b, daily=False)
    st = S.stages(c, w)
    assert (r["stage"] == st["stage"]).all() and (r["label"] == st["label"]).all()


def test_up_then_down() -> None:
    c = np.concatenate([np.linspace(50, 100, 120), np.linspace(100, 40, 120)])[:, None]
    v = np.full_like(c, 1e6)
    r = T.run(c * 1.001, c, v, np.full(240, 100.0))
    assert r["stage"][115, 0] == 2 and r["stage"][-1, 0] == 4
    runs = T.runs(range(240), r["stage"][:, 0])
    assert runs[0] == [0, 0] and [s for _, s in runs][-1] == 4 and len(runs) < 8


def test_a_missed_bar_does_not_blank_the_stage() -> None:
    h, c, v, b = _mkt()
    h2, c2, v2 = h.copy(), c.copy(), v.copy()
    h2[-3, 0] = c2[-3, 0] = v2[-3, 0] = np.nan
    assert T.run(h2, c2, v2, b)["stage"][-1, 0] > 0
    c3 = c.copy()
    c3[:190, 1] = np.nan                                     # a new listing stays unknown
    assert T.run(h, c3, v, b)["stage"][-1, 1] == 0


def test_what_formulas_see() -> None:
    x = T.value(np.array([0, 1, 2, 3, 4, 13]))
    assert np.isnan(x[0]) and x[1:].tolist() == [1, 2, 3, 4, 0]


def test_20_minute_bars_and_flip_count() -> None:
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("sfc", Path(__file__).resolve().parents[2] / "scripts/stage_flip_check.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    r = [{"date": f"2026-12-21 {t}:00", "high": h, "close": c, "volume": 1} for t, h, c in
         (("09:45", 12, 11), ("09:30", 13, 10), ("09:50", 9, 9), ("15:55", 8, 8), ("16:00", 99, 99), ("08:00", 99, 99))]
    assert m.to20(r) == {("2026-12-21", 0): [13, 11, 2], ("2026-12-21", 1): [9, 9, 1], ("2026-12-21", 19): [8, 8, 1]}
    st = np.array([[4, 2]] * 20 + [[2, 2]] * 3 + [[3, 2]] * 57)
    c = np.ones((80, 2))
    c[21:, 0] = 1.02
    out = m.measure(c, st, (3,))
    assert out["flips_per_stock_per_day"] == 0.25 and out["new_stage2"] == 1 and out["lost_within_5_bars_pct"] == 100
    assert out["stage2_after_3_bars_pct"][0] == 1.0          # +2% against a sample average of +1%
