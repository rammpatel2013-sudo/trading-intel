"""Norseman tab data (2026-12-03): our EOD bars for the indexes / leveraged ETFs he follows + his rules measured on our data -> data/norseman.json (+ norseman.html copy).

Run by the evening equity task (`run_job.sh norseman_tab`) and at the end of letters_fetch. Pure read of the DB.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from trading_intel.market.norseman_tab import build
from trading_intel.timeutils import eastern_today

ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "norseman.html"


def run(session: Session, out_dir: Path | None = None) -> dict:
    folder = out_dir or COCKPIT_DATA
    folder.mkdir(parents=True, exist_ok=True)
    obj = build(session, eastern_today())
    tmp = folder / "norseman.tmp"
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(folder / "norseman.json")
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "norseman.html")
    return {"asof": obj["asof"], "indexes": len(obj["indexes"]), "letfs": len(obj["letfs"]), "dist": obj["nasdaq"]["dist_count"]}


def main() -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as session:
        print(run(session))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
