from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from trading_intel.scans import fields as F
from trading_intel.scans.formula import Bars, FormulaError, compile_formula
from trading_intel.scans.registry import FIELDS, SCANS


def _bars(c: list[float], v: list[float] | None = None) -> Bars:
    a = np.array(c, dtype=float)[:, None]
    return Bars(a * 0.99, a * 1.01, a * 0.98, a, np.array(v or [1e6] * len(c), dtype=float)[:, None])


def test_up_4_percent_on_volume() -> None:
    f = compile_formula("c/c1>=1.04 and v>avgv50.1")
    assert f.run(_bars([10.0] * 60 + [10.5], [1e6] * 60 + [2e6]))[0]
    assert not f.run(_bars([10.0] * 60 + [10.5], [1e6] * 61))[0]          # same volume
    assert not f.run(_bars([10.0] * 60 + [10.3], [1e6] * 60 + [2e6]))[0]  # only 3%
    assert not f.run(_bars([10.0] * 20 + [10.5], [1e6] * 20 + [2e6]))[0]  # too young for a 50-day average: not a hit


@pytest.mark.parametrize("bad", ["", "c>", "c>1)", "foo>1", "avg(c)>1", "ref(c,-1)>1", "c ~ 1", "avgc999>1"])
def test_bad_formulas_say_so(bad: str) -> None:
    with pytest.raises(FormulaError):
        compile_formula(bad).run(_bars([1.0] * 5))


def test_registry_is_clean() -> None:
    assert len({s.id for s in SCANS}) == len(SCANS)
    for s in SCANS:
        assert compile_formula(s.formula).fields <= set(FIELDS), s.id
        assert s.note and s.who and s.name


def test_green_line() -> None:
    m = [(date(2026, k, 28), h) for k, h in enumerate([10, 12, 11, 11, 11.5, 11], 1)]
    assert F.green_line(m, date(2026, 7, 5)) == (12, date(2026, 2, 28))
    assert F.green_line([*m, (date(2026, 7, 3), 13)], date(2026, 7, 5))[0] == 12       # broken this month: still the line
    assert F.green_line([*m, (date(2026, 7, 3), 13)], date(2026, 8, 5))[0] is None     # new high has not held 3 months
    assert F.green_line(m[:4], date(2026, 5, 1))[0] is None                            # two months only


def test_strength_matches_the_excel_rank() -> None:
    up = [100 + k for k in range(21)]
    assert F.strength(up, [100.0] * 21) == (100, 100)
    assert F.strength(up[::-1], [100.0] * 21) == (0, 0)
    assert F.strength(up[:20], [100.0] * 20) is None


def test_growth_and_stretch() -> None:
    q = [(date(2025, 9, 30), 100.0), (date(2025, 12, 31), 90.0), (date(2026, 9, 30), 130.0)]
    assert F.yoy(q) == 30.0
    assert F.yoy([(date(2025, 9, 30), -1.0), (date(2026, 9, 30), 2.0)]) is None        # last year was a loss
    p = F.atr_level(100.0, 5.0, 4)
    assert (p / 100 - 1) / (5 / p) == pytest.approx(4)


def test_rwb() -> None:
    assert F.rwb([10 * 1.01**k for k in range(80)]) == 1
    assert F.rwb([10 * 0.99**k for k in range(80)]) == 0
    assert F.rwb([10.0] * 40) is None
