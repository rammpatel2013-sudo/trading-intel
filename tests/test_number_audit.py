"""scripts/number_audit.py: one line per place, copies that disagree are counted (2026-12-23)."""
import importlib.util
import sys
from datetime import date
from pathlib import Path

import pytest

p = Path(__file__).resolve().parents[1] / "scripts" / "number_audit.py"
spec = importlib.util.spec_from_file_location("number_audit", p)
A = importlib.util.module_from_spec(spec)
sys.modules["number_audit"] = A
spec.loader.exec_module(A)

COLS = [("equity_bars", "symbol", "character varying"), ("equity_bars", "date", "date"), ("equity_bars", "close", "double precision"),
        ("desk_names", "symbol", "character varying"), ("desk_names", "price", "double precision"),
        ("newtab", "symbol", "character varying"), ("newtab", "close", "double precision"),
        ("chain", "symbol", "character varying"), ("chain", "strike", "double precision"), ("chain", "close", "double precision")]


def query(sql):
    if "information_schema" in sql:
        return COLS
    return [(134.93,)] if '"equity_bars"' in sql else [(141.44,)] if "desk_names" in sql else [(134.93,)]


def test_audit_names_owner_copy_and_the_unknown_table():
    r = A.audit(query, "NVDA", date(2026, 12, 22), {"close"})
    assert r[0]["rows"] == [("equity_bars.close", 134.93, "THE OWNER"), ("desk_names.price", 141.44, "copy, DIFFERS"),
                            ("newtab.close", 134.93, "NOT LISTED, same")]
    assert "1 second copies disagree with their owner" in A.show(r)


def test_only_tickers_reach_the_query():
    with pytest.raises(ValueError):
        A.audit(query, "X'; drop", date(2026, 12, 22))
