# ruff: noqa: E501
"""vol_rolloff - created 2026-12-20. Vol-control roll-off watch, posted to Discord with the morning SPX plan card.

Mithil 12/20: "I want this calculator in background and run on NAS, post in discord along with 0DTE card in AM".
No NAS task of its own: day_plan --update (the 09:05 "TI plan morning" run) calls post() after the plan card; the
12:00 / 14:00 runs do not. Picture only when a major roll-off is within 2 sessions or the funds likely just sold;
any other morning is one line. Reads stored daily closes only (rule 8), writes no table. Channel: post_routes row
"vol_rolloff". Maths and words: flows/rolloff_watch. Card: report_pages/rolloff_watch_card.

    python -m trading_intel.scheduler.jobs.vol_rolloff            # print only
    python -m trading_intel.scheduler.jobs.vol_rolloff --post     # send it
    ... [--day 2026-12-22] [--out DIR]
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

import structlog

from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)


def read(session: Any, today: date) -> dict[str, Any] | None:  # noqa: ANN401
    from trading_intel.config import get_settings
    from trading_intel.flows import flow_lean, rolloff_watch

    _, _, dates, closes = flow_lean.index_closes(session)
    n = sum(d < today for d in dates)                          # never today's own row (a re-run after the close)
    return rolloff_watch.facts(dates[:n], closes[:n], today, aum_usd=float(get_settings().VOL_CONTROL_AUM))


def build(f: dict[str, Any], out: Path) -> tuple[str, list[Path]]:
    from trading_intel.flows import rolloff_watch
    from trading_intel.report_pages import fear_kit, rolloff_watch_card

    pics: list[Path] = []
    if f["picture"] and not f["stale"]:
        pics, notes = fear_kit.shoot([(f"vol_rolloff_{f['today']}", rolloff_watch_card.page(f))], out)
        if notes:
            log.warning("vol_rolloff.card", notes=notes)
    return rolloff_watch.text(f), pics


def post(session: Any, today: date) -> bool:  # noqa: ANN401
    """Build and send. Never raises: the plan card must not depend on it."""
    from trading_intel.posts.deliver import send

    try:
        f = read(session, today)
        if not f:
            log.warning("vol_rolloff.no_closes")
            return False
        msg, pics = build(f, Path(tempfile.mkdtemp()))
        ok = send("vol_rolloff", msg, pics)
        log.info("vol_rolloff.done", ok=ok, pictures=len(pics), stale=f["stale"], majors=[str(x["date"]) for x in f["majors"]])
        return ok
    except Exception as exc:
        log.warning("vol_rolloff.failed", error=f"{type(exc).__name__}: {str(exc)[:160]}")
        return False


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="vol_rolloff")
    ap.add_argument("--post", action="store_true", help="send it (default: print only)")
    ap.add_argument("--day", type=date.fromisoformat)
    ap.add_argument("--out", type=Path, default=Path("reports/vol_rolloff"))
    a = ap.parse_args(argv)
    day = a.day or eastern_now().date()
    if a.post and not is_trading_session(day):
        print("vol_rolloff: no session today")
        return 0
    with make_session_factory(get_settings())() as s:
        if a.post:
            return 0 if post(s, day) else 1
        f = read(s, day)
        if not f:
            print("vol_rolloff: not enough closes")
            return 1
        msg, pics = build(f, a.out)
        print(msg)
        print("pictures:", *pics)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
