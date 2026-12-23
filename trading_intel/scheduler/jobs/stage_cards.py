"""Stage cards (2026-12-22): direction + boxes, once a week on Sunday (hook at the end of sunday_edition, no NAS task of
its own); the strength card only when asked (the word  stages  in Discord #stocks, or --explain).

Reads last night's stages.json (jobs/stage_scan.py) and tonight's safe-to-buy gate. Writes no table (rule 8); an old
scan is never posted as if it were new. Post name ``stage_cards`` (post_routes). Descriptive only (rule 4).

    python -m trading_intel.scheduler.jobs.stage_cards [--no-post] [--explain]
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.equity import stage_cards as SC
from trading_intel.timeutils import eastern_today

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
DATA, OUT = ROOT / "scripts" / "cvxmap" / "data" / "stages.json", ROOT / "reports" / "stage_cards"
MAX_AGE = 5                      # calendar days: Sunday reads Friday (or Wednesday before a long holiday weekend)


def gate_color(session: Session, asof: date) -> str | None:
    """The newest safe-to-buy gate, only when it is from the scan's own days (None = not known, the card says so)."""
    from trading_intel.memory.models_equity import EquityGateDaily

    r = session.execute(select(EquityGateDaily.date, EquityGateDaily.color).order_by(EquityGateDaily.date.desc()).limit(1)).first()
    return r.color if r and abs((r.date - asof).days) <= MAX_AGE else None


def changed(o: dict[str, Any]) -> list[tuple[str, int, int]]:
    """Stage number this week against the week before: index and sectors first, then themes."""
    out = []
    for r in o.get("etfs") or []:
        h = r.get("hist") or []
        if (r.get("lev") or 1) != 1 or r["sym"] in SC.TWINS or len(h) < 2:
            continue
        a, z = SC.stage_no(h[1].get("stage")), SC.stage_no(h[0].get("stage"))
        if a and z and a != z:
            out.append(({"Broad": 0, "Sectors": 1}.get(r.get("cat"), 2), r.get("rank") or 999, SC.NAMES.get(r["sym"]) or r["sym"], a, z))
    return [(n, a, z) for _, _, n, a, z in sorted(out)]


def run(session: Session | None = None, *, post: bool = True, explain: bool = False, today: date | None = None,
        path: Path = DATA, out_dir: Path = OUT) -> dict[str, Any]:
    from trading_intel.report_pages import stage_direction_card as card

    o = json.loads(path.read_text(encoding="utf-8"))
    asof = date.fromisoformat(o["asof"])
    old = ((today or eastern_today()) - asof).days
    if old > MAX_AGE:
        log.warning("stage_cards.old_scan", asof=str(asof), days=old)
        return {"skipped": "old_scan", "asof": str(asof)}
    b = SC.build(o)
    if len(b["index"]) < 4 or len(b["sector"]) < 8 or len(b["themes"]) < 10:
        log.warning("stage_cards.thin", index=len(b["index"]), sector=len(b["sector"]), themes=len(b["themes"]))
        return {"skipped": "thin", "asof": str(asof)}
    gate = gate_color(session, asof) if session is not None else None
    pngs, notes = card.write_cards(b, gate, out_dir, explain=explain)
    text = card.message(b, changed(o))
    res: dict[str, Any] = {"asof": str(asof), "text": text, "pngs": pngs, "notes": notes}
    if post:
        from trading_intel.posts.deliver import send

        res["sent"] = send("stage_cards", text, pngs)
    log.info("stage_cards.done", asof=str(asof), pictures=len(pngs), notes=notes, sent=res.get("sent"))
    return res


def with_db(**kw: Any) -> dict[str, Any]:  # noqa: ANN401
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as session:
        return run(session, **kw)


def hook() -> None:
    """Called at the end of sunday_edition. Never raises: the edition's own result must not change."""
    try:
        with_db()
    except Exception as exc:  # noqa: BLE001
        log.warning("stage_cards.failed", error=f"{type(exc).__name__}: {str(exc)[:160]}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="stage_cards", description="stage direction + boxes -> Discord")
    ap.add_argument("--no-post", action="store_true", help="only write the pictures to reports/stage_cards")
    ap.add_argument("--explain", action="store_true", help="add the strength 0 to 10 card")
    a = ap.parse_args(argv)
    r = with_db(post=not a.no_post, explain=a.explain)
    print({k: str(v) for k, v in r.items()})
    return 1 if r.get("skipped") or r.get("sent") is False or not r.get("pngs") else 0


if __name__ == "__main__":
    raise SystemExit(main())
