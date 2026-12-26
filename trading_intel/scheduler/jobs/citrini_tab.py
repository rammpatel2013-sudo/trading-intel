"""Letters > Citrini (2026-12-25): daily bars for the listed names, then data/citrini.json + citrini.html.

Runs at the end of theme_baskets (18:45 "TI equity daily"), so no NAS task of its own. By hand: ``run_job.sh citrini_tab``.
Bars go to equity_bars (the owner table); only names without today's bar are pulled, one CVForge FMP call each.
"""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.citrini import BENCH, symbols
from trading_intel.citrini.tab import build
from trading_intel.config import Settings, get_settings
from trading_intel.timeutils import eastern_today, is_trading_session

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "citrini.html"


def need_bars(session: Session, day: date) -> list[str]:
    from trading_intel.memory.models_equity import EquityBar

    want = {*symbols(), BENCH}
    have = set(session.execute(select(EquityBar.symbol).where(EquityBar.symbol.in_(want), EquityBar.date == day)).scalars())
    return sorted(want - have)


def run(session: Session, settings: Settings | None = None, *, src: Any = None, day: date | None = None,  # noqa: ANN401
        bars: bool = True, out_dir: Path | None = None) -> dict:
    day = day or eastern_today()
    out: dict[str, Any] = {}
    if bars:
        try:
            if src is None:
                from trading_intel.clients.equity_data import default_source

                src = default_source(settings or get_settings())
            from trading_intel.equity import pipeline

            syms = need_bars(session, day)
            out["bar_rows"] = pipeline.refresh_bars(session, src, syms, day) if syms else 0
        except Exception as exc:  # noqa: BLE001 - the page still builds from what is stored
            session.rollback()
            log.warning("citrini_tab.bars_failed", error=str(exc)[:200])
            out["bars_error"] = str(exc)[:200]
    folder = out_dir or COCKPIT_DATA
    folder.mkdir(parents=True, exist_ok=True)
    obj = build(session, day)
    tmp = folder / "citrini.tmp"
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    tmp.replace(folder / "citrini.json")
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "citrini.html")
    out.update(asof=obj["asof"], session=is_trading_session(day), missing=obj["missing"], **obj["summary"])
    log.info("citrini_tab.done", **out)
    return out


def main() -> int:
    from trading_intel.memory.db import make_session_factory

    s = get_settings()
    with make_session_factory(s)() as session:
        print(run(session, s))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
