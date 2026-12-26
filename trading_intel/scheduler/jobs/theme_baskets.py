"""theme_baskets job (created 2026-11-28, build-queue 0n) - NAS: chained after "TI equity daily" (18:45, brings in
today's S&P 1500 bars): ``... ; run_job.sh theme_baskets``.

1. bars: daily equity_bars for basket names that are NOT current S&P 1500 members (small caps such as AAOI, USAR,
   LAC, SERV - [stated] 2026-11-28 include them). One CVForge FMP call per name (~25 names); the first run
   back-fills from HISTORY_START. Same owner table as the 1500 - no new table.
2. page: scripts/cvxmap/data/themes.html from trading_intel.themes.board (computed on read, nothing stored).

3. Letters > Citrini (2026-12-25): citrini_tab runs last, from main(), so it needs no NAS task.

Skips non-sessions unless --force. Descriptor only (rule 4).
Manual: ``python -m trading_intel.scheduler.jobs.theme_baskets [--day YYYY-MM-DD] [--force] [--no-bars]``
"""

from __future__ import annotations

import argparse
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.themes import all_names
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
COCKPIT_DATA = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"
OUT = "themes.html"


def outside_1500(session: Session) -> list[str]:
    """Basket names the equity pipeline does not keep fresh (not a current S&P 500 / 400 / 600 member)."""
    from trading_intel.memory.models_equity import EquityMember

    members = set(session.execute(
        select(EquityMember.symbol).where(EquityMember.end_date.is_(None),
                                          EquityMember.index_code.in_(("SP500", "SP400", "SP600")))).scalars())
    return sorted(set(all_names()) - members)   # SPY comes with the equity pipeline (BENCHMARKS)


def run(session: Session, settings: Settings | None = None, *, src: Any = None, day: date | None = None,  # noqa: ANN401
        force: bool = False, bars: bool = True, out_dir: Path | None = None) -> dict:
    from trading_intel.themes.board import board
    from trading_intel.themes.page import render

    settings = settings or get_settings()
    day = day or eastern_now().date()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="theme_baskets")
    if not is_trading_session(day) and not force:
        return {"skipped": "not_a_trading_session"}
    out: dict = {}
    if bars:
        extra = outside_1500(session)
        try:
            if src is None:
                from trading_intel.clients.equity_data import default_source

                src = default_source(settings)
            from trading_intel.equity import pipeline

            out["extra_symbols"] = len(extra)
            out["bar_rows"] = pipeline.refresh_bars(session, src, extra, day) if extra else 0
        except Exception as exc:  # noqa: BLE001 - the page still builds from what is stored
            bound.warning("theme_baskets.bars_failed", error=str(exc)[:200])
            out["bars_error"] = str(exc)[:200]
    res = board(session, day)
    path = (out_dir or COCKPIT_DATA) / OUT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(res), encoding="utf-8", newline="\n")
    out.update(day=res.get("day"), baskets=len(res.get("baskets") or []),
               no_bars=sorted({s for b in res.get("baskets") or [] for s in b.get("no_bars", [])}), page=str(path))
    bound.info("theme_baskets.done", **{k: v for k, v in out.items() if k != "no_bars"})
    return out


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description="theme baskets: bars for non-S&P 1500 names + themes.html")
    ap.add_argument("--day")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-bars", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    with make_session_factory(s)() as session:
        print(run(session, s, day=date.fromisoformat(a.day) if a.day else None, force=a.force, bars=not a.no_bars))
        if a.day is None and (a.force or is_trading_session(eastern_now().date())):
            from trading_intel.scheduler.jobs import citrini_tab

            print(citrini_tab.run(session, s, bars=not a.no_bars))


if __name__ == "__main__":
    main()
