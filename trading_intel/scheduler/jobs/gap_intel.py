"""gap_intel job (created 2026-11-28, build-queue 0o) - NAS: NEW DSM task "TI gap intel" Mon-Fri 09:20 ET.

1. universe (trading_intel.market.gaps.universe): theme names + earnings names (AMC yesterday / BMO today) + the most
   active option-tape names of the last 5 sessions, capped at --max (default 150 = 150 CVForge calls).
2. bars: one CVForge /mas minute-bar call per name for prior close -> now (aggs, rule 1) -> bars_1m source
   cvforge_mas, only minutes inside the overnight window (market/overnight.window). Raw owner table, upsert on
   symbol + ts + source (rule 5). Same table / source as overnight_bars (SPY / QQQ / IWM).
3. page: scripts/cvxmap/data/gaps.html (trading_intel.market.gaps_page) from the stored rows.

Skips non-sessions unless --force. Descriptor only (rule 4).
Manual: ``python -m trading_intel.scheduler.jobs.gap_intel [--day YYYY-MM-DD] [--max 150] [--force] [--no-pull]``
"""

from __future__ import annotations

import argparse
import time
import uuid
from datetime import date
from pathlib import Path

import structlog
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.flow.bank import save_bars_1m
from trading_intel.market import gaps as G
from trading_intel.market import overnight as ov
from trading_intel.timeutils import eastern_today, is_trading_session

log = structlog.get_logger(__name__)
COCKPIT_DATA = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"
OUT = "gaps.html"
PAUSE_S = 0.05   # light spacing between vendor calls


def run(session: Session, settings: Settings | None = None, *, day: date | None = None, cap: int = G.GAP_MAX,
        client=None, pull: bool = True, force: bool = False, out_dir: Path | None = None) -> dict:  # noqa: ANN001
    from trading_intel.market.gaps_page import render
    from trading_intel.scheduler.jobs.overnight_bars import to_rows

    bound = log.bind(correlation_id=uuid.uuid4().hex, job="gap_intel")
    day = day or eastern_today()
    if not is_trading_session(day) and not force:
        return {"skipped": "not_a_trading_session"}
    syms = G.universe(session, day, cap)
    stored, failed = 0, []
    if pull:
        if client is None:
            from trading_intel.clients.cvforge import CVForgeClient

            client = CVForgeClient(settings or get_settings())
        frm = ov.prev_session(day).isoformat()
        for s in syms:
            try:
                df = client.aggs(s, frm=frm, to=day.isoformat(), multiplier=1, timespan="minute", limit=5000)
                res = df.to_dict("records") if hasattr(df, "to_dict") else list(df)
            except Exception as exc:  # noqa: BLE001 - one bad name must not stop the list
                failed.append(s)
                bound.warning("gap_intel.fetch_failed", symbol=s, error=str(exc)[:120])
                continue
            rows = to_rows(s, res, {day})
            if rows:
                stored += save_bars_1m(session, rows)
            if PAUSE_S:
                time.sleep(PAUSE_S)
    res = G.gaps(session, day, syms)
    path = (out_dir or COCKPIT_DATA) / OUT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(res), encoding="utf-8", newline="\n")
    out = {"day": day.isoformat(), "names": len(syms), "bars_stored": stored, "failed": len(failed),
           "up": len(res["up"]), "down": len(res["down"]), "page": str(path)}
    bound.info("gap_intel.done", **out)
    return out


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description="morning gap list: pre-market bars for ~150 names + gaps.html")
    ap.add_argument("--day")
    ap.add_argument("--max", type=int, default=G.GAP_MAX)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-pull", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    with make_session_factory(s)() as session:
        print(run(session, s, day=date.fromisoformat(a.day) if a.day else None, cap=a.max, pull=not a.no_pull,
                  force=a.force))


if __name__ == "__main__":
    main()
