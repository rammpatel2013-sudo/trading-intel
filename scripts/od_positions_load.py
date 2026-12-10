"""od_positions_load.py (2026-12-10) - load the OptionsDepth harvest CSV into od_positions.

CSV columns (from the Discord chart harvest): expiry, as_of_et ("YYYY-MM-DD HH:MM", may be blank),
posted_utc ("YYYYMMDDTHHMM", Discord post time), chart (Net / C / P), strike, open_start_of_day, current.
A blank as_of_et falls back to the post time minus 5 h (EST). Rows already stored are skipped (ON CONFLICT DO
NOTHING), so the same CSV or a weekly CSV that overlaps can be loaded again.

    python scripts/od_positions_load.py research/doc_od_breakdown_20261210/od_positions.csv
"""

from __future__ import annotations

import csv
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def parse(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r["as_of_et"]:
                as_of = datetime.strptime(r["as_of_et"], "%Y-%m-%d %H:%M")
            else:
                as_of = datetime.strptime(r["posted_utc"], "%Y%m%dT%H%M") - timedelta(hours=5)
            num = lambda x: float(x) if x not in ("", None) else None  # noqa: E731
            rows.append({
                "expiry": date.fromisoformat(r["expiry"]),
                "as_of": as_of,
                "chart": r["chart"],
                "strike": float(r["strike"]),
                "open_pos": num(r["open_start_of_day"]),
                "current_pos": num(r["current"]),
            })
    return rows


def load(session, rows: list[dict]) -> int:  # noqa: ANN001
    from trading_intel.memory.models_od import OdPosition
    from trading_intel.timeutils import eastern_now

    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    now, n = eastern_now(), 0
    for i in range(0, len(rows), 2000):
        chunk = [dict(r, source="optionsdepth_discord", ingested_at=now) for r in rows[i:i + 2000]]
        stmt = insert(OdPosition).values(chunk).on_conflict_do_nothing(
            index_elements=["expiry", "as_of", "chart", "strike"]).returning(OdPosition.id)
        n += len(session.execute(stmt).fetchall())
    session.commit()
    return n


def main(argv: list[str]) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    rows = parse(argv[0])
    with make_session_factory(get_settings())() as s:
        n = load(s, rows)
    print(f"od_positions: {len(rows)} rows read, {n} new")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
