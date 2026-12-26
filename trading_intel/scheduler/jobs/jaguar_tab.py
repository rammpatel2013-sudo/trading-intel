"""Jaguar tab data (2026-12-03): jaguar_trades + EOD prices -> data/jaguar.json (+ jaguar.html copy).

Runs at the end of letters_fetch (weekdays 08:50) and of jaguar_brief (every day 09:05), so whatever the brief shows is
in the cockpit too, with nobody in between. It reads the Jaguar emails from Gmail itself (2026-12-24): his trades go to
``jaguar_trades``, the stocks he posted about go into the page only. By hand, `run_job.sh jaguar_tab` looks back 30 days.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import structlog
from sqlalchemy.orm import Session

from trading_intel.config import get_settings
from trading_intel.jaguar.tab import build
from trading_intel.jaguar.trade_store import log_mails
from trading_intel.timeutils import eastern_today

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "jaguar.html"


def _mails(settings: object, days: int) -> list[dict]:
    from trading_intel.jaguar.source import fetch_all

    try:
        return fetch_all(settings, days=days)
    except Exception as exc:  # noqa: BLE001 - Gmail down: the page is still rebuilt from the database
        log.warning("jaguar_tab.gmail_failed", err=str(exc))
        return []


def run(session: Session, out_dir: Path | None = None, *, settings: object | None = None, days: int = 10) -> dict:
    folder = out_dir or COCKPIT_DATA
    folder.mkdir(parents=True, exist_ok=True)
    mails = _mails(settings or get_settings(), days)
    logged = log_mails(session, mails) if mails else {}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=10)).timestamp() * 1000
    obj = build(session, eastern_today(), [m for m in mails if m["ts"] >= cutoff])
    old = folder / "jaguar.json"
    if "posts" not in obj and old.exists():  # no emails this time: keep the posts of the last good run
        try:
            obj["posts"] = json.loads(old.read_text(encoding="utf-8")).get("posts") or []
        except ValueError:
            obj["posts"] = []
    tmp = folder / "jaguar.tmp"
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(folder / "jaguar.json")
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "jaguar.html")
    return {"asof": obj["asof"], "trades": len(obj["trades"]), "posts": len(obj.get("posts") or []),
            "logged": logged, "summary": obj["summary"]["all"]}


def main() -> int:
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as session:
        print(run(session, days=30))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
