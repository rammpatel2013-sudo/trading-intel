"""factor_desk job: fundamentals rows keep their symbol (12/18/2026 'A' crash)."""
from datetime import date

from trading_intel.scheduler.jobs.factor_desk import _num_row


def test_num_row_keeps_symbol_and_period_end():
    r = {"symbol": "A", "period_end": date(2026, 9, 30), "revenue": "1700000000",
         "operating_income": 400000000, "eps_diluted": None}
    out = _num_row(r)
    assert out["symbol"] == "A"
    assert out["period_end"] == date(2026, 9, 30)
    assert out["revenue"] == 1.7e9 and isinstance(out["operating_income"], float)
    assert out["eps_diluted"] is None
