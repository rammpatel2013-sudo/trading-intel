"""Jaguar tab data (2026-12-03): jaguar_trades + EOD prices -> data/jaguar.json (+ jaguar.html copy).

Runs at the end of letters_fetch (08:50, prior close) and can be appended to the evening equity task
(`run_job.sh jaguar_tab`) so the grades use the same day's close. Pure read of the DB; writes only the two files.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from trading_intel.jaguar.tab import build
from trading_intel.timeutils import eastern_today

ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "jaguar.html"


def run(session: Session, out_dir: Path | None = None) -> dict:
    folder = out_dir or COCKPIT_DATA
    folder.mkdir(parents=True, exist_ok=True)
    obj = build(session, eastern_today())
    tmp = folder / "jaguar.tmp"
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(folder / "jaguar.json")
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "jaguar.html")
    return {"asof": obj["asof"], "trades": len(obj["trades"]), "summary": obj["summary"]["all"]}


def main() -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as session:
        print(run(session))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
