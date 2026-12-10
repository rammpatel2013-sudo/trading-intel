"""od_positions loader (2026-12-10): parse the harvest CSV, insert once, re-load adds nothing."""

import importlib.util
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

import trading_intel.memory.models_od  # noqa: F401
from trading_intel.memory.models import Base
from trading_intel.memory.models_od import OdPosition

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("od_load", ROOT / "scripts" / "od_positions_load.py")
od_load = importlib.util.module_from_spec(spec)
spec.loader.exec_module(od_load)

CSV = (
    "expiry,as_of_et,posted_utc,chart,strike,open_start_of_day,current\n"
    "2026-12-04,2026-12-04 09:40,20261204T1443,Net,7565,-4882,-4959\n"
    "2026-12-04,2026-12-04 09:40,20261204T1443,C,7565,,-10\n"
    "2026-12-04,,20261204T1702,Net,7565,-4882,-4500\n"
)


def test_parse_and_load_once(tmp_path):
    p = tmp_path / "od.csv"
    p.write_text(CSV, encoding="utf-8", newline="")
    rows = od_load.parse(str(p))
    assert rows[0]["as_of"] == datetime(2026, 12, 4, 9, 40)
    assert rows[1]["open_pos"] is None and rows[1]["current_pos"] == -10.0
    assert rows[2]["as_of"] == datetime(2026, 12, 4, 12, 2)  # blank as-of -> post time - 5 h
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[Base.metadata.tables["od_positions"]])
    with Session(eng) as s:
        assert od_load.load(s, rows) == 3
        assert od_load.load(s, rows) == 0  # same CSV again adds nothing
        assert s.execute(select(func.count()).select_from(OdPosition)).scalar() == 3
        r = s.execute(select(OdPosition).where(OdPosition.chart == "Net", OdPosition.as_of == datetime(2026, 12, 4, 9, 40))).scalar_one()
        assert r.expiry == date(2026, 12, 4) and r.open_pos == -4882.0 and r.ingested_at is not None
