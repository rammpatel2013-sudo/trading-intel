"""Scheduled job (weekly): the earnings-week signal-alignment screen -> Telegram.

Fahad/Jaguar's process, ported (see ``earnings.screen`` / ``earnings.alignment``):
this week's reporters ranked where the research ANGLE and options FLOW align,
with an upward EPS-estimate REVISION as the top-quality gate. Reads banked data
only; writes an HTML table to ``reports/`` and pushes it via Telegram.
Descriptive ranking only — never a trade signal (FlashAlpha rule 4).

Manual run:
    python -m trading_intel.scheduler.jobs.earnings_alignment
"""

from __future__ import annotations

import html as _html
import uuid
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy.orm import Session

from trading_intel.clients.telegram import TelegramClient
from trading_intel.config import Settings, get_settings
from trading_intel.earnings.screen import build_alignment_screen
from trading_intel.timeutils import eastern_today

log = structlog.get_logger(__name__)
_OUT = Path("reports")


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:+.0f}%"


def _rev(x: float | None) -> str:
    if x is None:
        return "—"
    return (f"↑ {x * 100:+.0f}%" if x > 0 else f"↓ {x * 100:+.0f}%") if x else "flat"


def _mm(x: float | None) -> str:
    return "—" if x is None else ("+" if x >= 0 else "−") + f"${abs(x) / 1e6:.1f}M"


def _line(r: dict[str, Any]) -> tuple[str, str, str, str]:
    bias = r.get("bias") or ""
    themes = ", ".join(str(t) for t in (r.get("themes") or [])[:3])
    return ("▲" if bias == "bullish" else "▼" if bias == "bearish" else "•",
            "g" if bias == "bullish" else "r" if bias == "bearish" else "n",
            f'{r["symbol"]} · {r.get("date") or ""} · {r.get("tier") or ""}',
            f'angle {r.get("angle") or 0:+.2f} · flow {_mm(r.get("flow"))} · EPS {_rev(r.get("revision"))}'
            + (f" · {themes}" if themes else ""))


def _render(rows: list[dict[str, Any]], *, as_of: str) -> str:
    """2026-12-04: the standard report look (trading_intel/report_style.py). Was a wide 8-column table."""
    from trading_intel import report_style as rs

    t1 = [r for r in rows if r["tier_rank"] == 1]
    t2 = [r for r in rows if r["tier_rank"] == 2]
    bull = sum(1 for r in rows if r.get("bias") == "bullish")
    tiles = [(str(len(rows)), "reporters with an angle"), (str(len(t1)), "tier 1: all three agree"),
             (str(len(t2)), "tier 2"), (f"{bull}/{len(rows) - bull}", "bullish / bearish")]
    head = (f"{len(t1)} name{'s' if len(t1) != 1 else ''} where angle, flow and EPS revision all agree"
            if rows else "No reporters with a research angle this week")
    hero = rs.hero(f"Earnings-week alignment · {as_of}", head, tiles)
    secs = []
    if rows:
        rest = [r for r in rows if r["tier_rank"] > 2]
        secs.append(rs.section("Ranked", "Tier 1 first. Green = bullish research angle, red = bearish.",
                               rs.rows(_line(r) for r in rows if r["tier_rank"] <= 2)
                               + rs.details(f"Other reporters ({len(rest)})", rs.rows(_line(r) for r in rest))))
        flows = [r for r in rows if r.get("flow") is not None][:12]
        if flows:
            secs.append(rs.section("Option flow by name", "Net premium change, $ millions.",
                                   rs.diverge([(r["symbol"], (r["flow"] or 0) / 1e6, "") for r in flows], unit="M",
                                              lab_w=60)))
    foot = ("Tier 1 = angle + flow + upward EPS revision all agree (highest-quality asymmetric setup). Descriptive "
            "ranking only - never a trade signal (rule 4).")
    return rs.page(f"Earnings Alignment {as_of}", hero, secs, foot)


def _summary(rows: list[dict[str, Any]], *, as_of: str) -> str:
    top = [r for r in rows if r["tier_rank"] <= 2][:8]
    lines = [f"<b>🎯 Earnings Alignment {as_of}</b>"]
    if not top:
        lines.append("No aligned reporters this week.")
    for r in top:
        arrow = "🟢" if r.get("bias") == "bullish" else "🔴"
        lines.append(
            f"{arrow} <b>{_html.escape(r['symbol'])}</b> {_html.escape(str(r.get('date') or ''))} · "
            f"{_html.escape(r.get('tier') or '')} · EPS {_rev(r.get('revision'))}"
        )
    lines.append("<i>Angle+flow+EPS-revision alignment. Descriptive only (rule 4). Full table attached ⬇️</i>")
    return "\n".join(lines)


def run(
    session: Session,
    *,
    settings: Settings | None = None,
    client: TelegramClient | None = None,
    days: int = 7,
) -> dict:
    """Build the alignment screen, write it, and push via Telegram."""
    settings = settings or get_settings()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="earnings_alignment")
    as_of = eastern_today().isoformat()
    rows = build_alignment_screen(session, settings, days=days)

    _OUT.mkdir(parents=True, exist_ok=True)
    dest = _OUT / f"earnings_alignment_{as_of}.html"
    dest.write_text(_render(rows, as_of=as_of), encoding="utf-8")

    tele = client or TelegramClient(settings)
    delivered = tele.send_message(_summary(rows, as_of=as_of)) and tele.send_document(
        dest, caption="Earnings-week alignment screen"
    )
    bound.info("earnings_alignment.done", rows=len(rows), file=str(dest), delivered=delivered)
    return {"rows": len(rows), "file": str(dest), "delivered": delivered}


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    session_factory = make_session_factory(settings)
    with session_factory() as session:
        result = run(session, settings=settings)
    print(f"Done: {result}")


if __name__ == "__main__":
    main()
