"""Sunday edition of the brief (2026-11-13 overnight; backlog #42, brief item 5).

A weekly roll-up sent Sunday instead of a daily: how SPX and breadth moved over the week,
where the tape pillar stands (posture + bottom checklist), and what the coming week's
expiry calendar looks like. Banked rows only, no vendor calls. NAS DSM: Sun 17:00 ET
(`run_job.sh sunday_edition`). Idempotent: rewrites the same reports/sunday_<date>.html.
Descriptive regime context only (rule 4).
"""
from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.clients.telegram import TelegramClient
from trading_intel.config import Settings, get_settings
from trading_intel.memory.models import BreadthSnapshot, QuoteDaily
from trading_intel.synthesis.brief_tape import tape_context
from trading_intel.synthesis.brief_tape_render import tape_section
from trading_intel.synthesis.render_utils import _esc, _fmt
from trading_intel.timeutils import eastern_today

log = structlog.get_logger(__name__)
_OUT = Path("reports")
_DATA = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"


def _json(name: str) -> dict:
    try:
        return json.loads((_DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def coming_week(today: date) -> list[str]:
    """2026-11-22: the expiry clock's reads (it returns ``reads``, not ``read`` - the line was always blank)
    plus closed days / early closes and the cycle events of the next 7 days."""
    from trading_intel.etf_flows.close_flow import EARLY_CLOSE
    from trading_intel.expiry_clock import phase
    from trading_intel.timeutils import is_trading_session

    mon = today + timedelta(days=(7 - today.weekday()) % 7 or 7) if today.weekday() >= 5 else today
    lines: list[str] = []
    for i in range(7):
        d = mon + timedelta(days=i)
        if d.weekday() < 5 and not is_trading_session(d):
            lines.append(f"{d:%a %b %d}: market closed (holiday).")
        elif d in EARLY_CLOSE:
            h, m = EARLY_CLOSE[d] if isinstance(EARLY_CLOSE, dict) else (13, 0)
            lines.append(f"{d:%a %b %d}: early close {h}:{m:02d} ET - thin volume, the day's book expires early.")
    try:
        ph = phase(mon)
        lines += list(ph.get("reads") or [])
        for e in ph.get("events") or []:
            if e.get("days_to", 99) <= 21:
                lines.append(f"{e['label']} (in {e['days_to']} days).")
    except Exception:  # noqa: BLE001
        log.warning("sunday_edition.clock_failed", exc_info=True)
    return lines


def where_we_stand(tape: dict[str, Any]) -> list[tuple[str, str]]:
    """2026-11-22: the reads we already compute every night, in one place (each fails soft)."""
    out: list[tuple[str, str]] = []
    risk = (_json("risktab.json").get("score") or {})
    if risk.get("p5") is not None:
        out.append(("Chance of a 3%+ drop within 5 days",
                    f"{risk['p5']:.0%} ({risk.get('band_label', '')}; normal is {risk.get('base5', 0):.0%})"))
    fuse = _json("fusetab.json")
    if fuse.get("phase"):
        sc = fuse.get("score") or {}
        out.append(("Correlation fuse", f"{fuse['phase']} - fragility {sc.get('F')}/8, move-on {sc.get('T')}/7, "
                                        f"move-ending {sc.get('R')}/7"))
    td = fuse.get("tdex") or {}
    if td.get("read"):
        out.append(("Tail insurance (TailDex)", f"{td['read']} - TailDex {td.get('tdex')}, "
                                                f"TailDex/VIX {td.get('tv')} (usual {td.get('tv_med')})"))
    wd = fuse.get("width") or {}
    if wd.get("read"):
        out.append(("Is the fear broad or narrow?", f"{wd['read']} - stocks priced to move together "
                                                    f"{wd.get('cor1m')} at VIX {wd.get('vix')}"))
    mix = (_json("stagetab.json").get("mix") or {})
    try:
        out.append(("Where stocks are in their cycle (S&P 1500)",
                    f"{mix['s2'][-1]:.0f}% rising, {mix['s4'][-1]:.0f}% falling, {mix['s3'][-1]:.0f}% topping"))
    except (KeyError, IndexError, TypeError):
        pass
    sp = tape.get("spike") or {}
    if sp.get("latest_lows") is not None:
        out.append(("NYSE+Nasdaq new 52-week lows", f"{sp['latest_lows']} (10-session peak {sp.get('peak_lows')})"))
    pc = tape.get("put_call") or {}
    if pc.get("avg5") is not None:
        out.append(("Cboe equity put/call, 5-day avg", f"{pc['avg5']:.2f}"
                    + (f" (higher than {pc['rank']:.0%} of the past year)" if pc.get("rank") is not None else "")))
    fb = tape.get("full_book") or {}
    if fb.get("label"):
        out.append(("Dealer gamma, full SPX book", f"{fb['label']} at {fb.get('spot')}, flip {fb.get('flip')}"))
    return out


def _week_change(session: Session, sym: str, today: date) -> dict[str, Any] | None:
    rows = session.execute(select(QuoteDaily).where(QuoteDaily.symbol == sym,
                                                    QuoteDaily.date <= today)
                           .order_by(QuoteDaily.date.desc()).limit(10)).scalars().all()
    if len(rows) < 6:
        return None
    last = rows[0]
    prev = next((r for r in rows if r.date <= last.date - timedelta(days=6)), rows[-1])
    return {"symbol": sym, "close": last.close, "prev": prev.close,
            "chg": 100 * (last.close / prev.close - 1) if prev.close else None}


def _breadth_week(session: Session, today: date) -> dict[str, Any] | None:
    rows = session.execute(select(BreadthSnapshot).where(BreadthSnapshot.source == "fmp_sp500",
                                                         BreadthSnapshot.ts <= today)
                           .order_by(BreadthSnapshot.ts.desc()).limit(6)).scalars().all()
    if len(rows) < 2:
        return None
    a, b = rows[0], rows[-1]
    return {"from": b.ts.isoformat(), "to": a.ts.isoformat(),
            "pct50": (b.pct_above_50, a.pct_above_50), "pct200": (b.pct_above_200, a.pct_above_200),
            "ad": (a.ad_line or 0) - (b.ad_line or 0),
            "net_highs": sum((r.new_highs or 0) - (r.new_lows or 0) for r in rows[:-1])}


def build_html(session: Session, today: date | None = None) -> tuple[str, dict[str, Any]]:
    today = today or eastern_today()
    weeks = [w for s in ("SPX", "QQQ", "IWM", "RSP") if (w := _week_change(session, s, today))]
    bw = _breadth_week(session, today)
    tape = tape_context(session)
    try:
        from trading_intel.synthesis.brief_tape import full_book_regime
        tape["full_book"] = full_book_regime(session, "SPX")
    except Exception:  # noqa: BLE001
        log.warning("sunday_edition.full_book_failed", exc_info=True)
    week_lines = coming_week(today)
    stand = where_we_stand(tape)
    rows = "".join(f'<tr><td><b>{_esc(w["symbol"])}</b></td><td>{_fmt(w["close"], 2)}</td>'
                   f'<td style="color:{"#16a34a" if (w["chg"] or 0) >= 0 else "#dc2626"}">'
                   f'{(w["chg"] or 0):+.2f}%</td></tr>' for w in weeks)
    bl = ""
    if bw:
        bl = (f'<p>Breadth {bw["from"]} → {bw["to"]}: above 50-day {bw["pct50"][0]}% → {bw["pct50"][1]}%, '
              f'above 200-day {bw["pct200"][0]}% → {bw["pct200"][1]}%, A-D line {bw["ad"]:+.0f}, '
              f'net new highs over the week {bw["net_highs"]:+d}.</p>')
    cl = ('<p><b>Coming week:</b></p><ul>' + "".join(f"<li>{_esc(x)}</li>" for x in week_lines) + "</ul>"
          if week_lines else "")
    ws = ""
    if stand:
        ws = ('<div class="card"><b>Where we stand</b><table>'
              + "".join(f'<tr><td class="note">{_esc(k)}</td><td><b>{_esc(v)}</b></td></tr>' for k, v in stand)
              + "</table></div>")
    html = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sunday edition {today}</title><style>body{{font-family:system-ui;margin:16px;font-size:16px;color:#1a2027}}
td{{padding:4px 10px}} .card{{background:#fff;border:1px solid #e2e7ee;border-radius:11px;padding:14px;margin:10px 0}}
.note{{color:#475569;font-size:14px}} .lvl{{display:flex;flex-wrap:wrap;gap:8px}} .chip{{border:1px solid #e2e7ee;border-radius:8px;padding:6px 10px}}
.chip .lab{{display:block;color:#64748b;font-size:12px}}</style></head><body>
<h1>Sunday edition - week to {today - timedelta(days=2)}</h1>
<div class="card"><b>The week</b><table>{rows}</table>{bl}{cl}</div>
{ws}
{tape_section({"tape": tape})}
<p class="note">Descriptive regime context only - not trading signals (rule 4).</p></body></html>"""
    return html, {"weeks": weeks, "breadth": bw, "posture": tape.get("posture")}


def run(session: Session, *, settings: Settings | None = None,
        client: TelegramClient | None = None) -> dict:
    settings = settings or get_settings()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="sunday_edition")
    today = eastern_today()
    html, ctx = build_html(session, today)
    _OUT.mkdir(parents=True, exist_ok=True)
    dest = _OUT / f"sunday_{today.isoformat()}.html"
    dest.write_text(html, encoding="utf-8")
    p = ctx.get("posture") or {}
    msg = f"Sunday edition {today}: posture {str(p.get('word', '-')).upper()} - " + "; ".join(p.get("why") or [])
    tele = client or TelegramClient(settings)
    delivered = tele.send_message(msg) and tele.send_document(dest, caption="Trading-Intel Sunday edition")
    bound.info("sunday_edition.done", file=str(dest), delivered=delivered)
    return {"file": str(dest), "delivered": delivered}


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    with make_session_factory(settings)() as session:
        run(session, settings=settings)


if __name__ == "__main__":
    main()
