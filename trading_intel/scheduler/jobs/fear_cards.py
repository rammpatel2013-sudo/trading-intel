"""fear_cards - created 2026-12-20. Weekly correlation + fear cards (post ``fear_cards``). Runs on the NAS alone.

Mithil 12/20: "Yes. Rule: must be from NAS, discord push, no need for my laptop or Claude to be on."
  Sunday 17:00     all 11 cards on the week just ended (called at the end of sunday_edition; Mon / Tue night retry)
  Wednesday night  3 cards: where we stand, the map, what to watch (called at the end of data_watch, the 22:15 task:
                   Cboe's VIX / SPX / VIXEQ / DSPX files only get the day's row at about 21:20 ET; Thu night retry)
  any night        one alert card when the stress score first reaches 4+ after 10 quiet closes (about 3.6 a year)
No new DSM task, no paid AI: every line is picked by fixed rules (vol/fear_words.py). Numbers: vol/fear_facts.py.
Pictures: report_pages/fear_cards.py. Reads Cboe history + VX settlement files (clients/cboe.py) and our
vol_surface_cm (30-day rung) for the protection card. Writes no table: reports/fear_cards/ holds the numbers (JSON),
the cards and one .posted marker per message, so a re-run never posts twice (--force does).

    python -m trading_intel.scheduler.jobs.fear_cards [--set auto|full|short|alert] [--date 2026-12-18]
                                                      [--no-discord] [--force]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog

from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "fear_cards"
PER_POST = 6                            # Discord takes 10 files a message; 11 cards go out as 6 + 5


def last_session(d: date) -> date:
    while not is_trading_session(d):
        d -= timedelta(days=1)
    return d


def _week(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def due(now: datetime, posted: set[str]) -> list[tuple[str, date, str]]:
    """[(set, session to show, marker)] for this evening. ``posted`` = marker names already written."""
    if now.time() < time(16, 0):
        return []
    today, wd = now.date(), now.weekday()
    out: list[tuple[str, date, str]] = []
    if wd in (6, 0, 1):                                       # Sunday, then Monday / Tuesday as a retry
        day = last_session(today - timedelta(days=(wd + 1) % 7 + 1))      # the week that ended before that Sunday
        out.append(("full", day, f"full_{_week(day)}"))
    if wd in (2, 3):                                          # Wednesday, then Thursday as a retry
        day = last_session(today)
        if day.isocalendar()[1] == today.isocalendar()[1]:
            out.append(("short", day, f"short_{_week(day)}"))
    if wd < 5 and is_trading_session(today):
        out.append(("alert", today, f"alert_{today.isoformat()}"))
    return [x for x in out if f"{x[2]}.done" not in posted]


# ---------------------------------------------------------------- inputs
def load_history(client: Any = None) -> dict[str, list[tuple[date, float]]]:  # noqa: ANN401
    from trading_intel.clients.cboe import CboeClient
    from trading_intel.vol.fear_facts import EXTRA, NEED

    c = client or CboeClient(timeout=30.0)
    return {k: c.index_history(k) for k in (*NEED, *EXTRA)}


def load_skew(session: Any, day: date, prev: date) -> tuple[dict | None, dict | None]:  # noqa: ANN401
    """Our 30-day SPX smile {'put': {delta: iv}, 'call': {...}} for the two closes; None when a day is missing."""
    from sqlalchemy import select

    from trading_intel.memory.models import VolSurfaceCM as V

    out: list[dict | None] = []
    for d in (day, prev):
        rows = session.execute(select(V.side, V.delta, V.iv).where(V.symbol == "SPX", V.ts == d, V.dte == 30,
                                                                   V.iv.isnot(None))).all()
        r: dict[str, dict[float, float]] = {"put": {}, "call": {}}
        for side, delta, iv in rows:
            r[side][float(delta)] = float(iv)
        out.append(r if len(r["put"]) >= 6 and len(r["call"]) >= 6 else None)
    return out[0], out[1]


def facts(frame: Any, day: date, kind: str, session_factory: Any = None, client: Any = None) -> dict[str, Any] | None:  # noqa: ANN401
    """The numbers for one set; futures and our own option prices only for the full set, each optional."""
    from trading_intel.vol import fear_facts as ff

    if kind != "full":
        return ff.build(frame, day)
    fut, skew = [], (None, None)
    try:
        from trading_intel.clients.cboe import CboeClient

        fut = (client or CboeClient(timeout=30.0)).vx_settlements(day)
    except Exception as exc:  # noqa: BLE001 - the futures strip is optional
        log.warning("fear_cards.futures_failed", error=type(exc).__name__)
    try:
        if session_factory is not None:
            prev = last_session(day - timedelta(days=day.weekday() + 1))
            with session_factory() as s:
                skew = load_skew(s, day, prev)
    except Exception as exc:  # noqa: BLE001 - the protection card is left out
        log.warning("fear_cards.skew_failed", error=type(exc).__name__)
    return ff.build(frame, day, fut, skew)


# ---------------------------------------------------------------- post
def post(settings: Any, text: str, pngs: list[Path], marker: str, out: Path, force: bool) -> bool:  # noqa: ANN401
    """Send the set in messages of PER_POST pictures, one marker each. True when everything is out."""
    from trading_intel.posts.deliver import send

    if not pngs:
        ok = send("fear_cards", text + "\n(The pictures could not be drawn this time.)", settings=settings)
    else:
        ok = True
        parts = [pngs[i:i + PER_POST] for i in range(0, len(pngs), PER_POST)]
        for i, part in enumerate(parts, 1):
            m = out / f"{marker}.{i}"
            if m.exists() and not force:
                continue
            msg = text if i == 1 else f"Cards {(i - 1) * PER_POST + 1} to {(i - 1) * PER_POST + len(part)} of {len(pngs)}"
            if send("fear_cards", msg, part, settings=settings):
                m.write_text(eastern_now().isoformat(timespec="minutes"), encoding="utf-8")
            else:
                ok = False
                break
    if ok:
        (out / f"{marker}.done").write_text(eastern_now().isoformat(timespec="minutes"), encoding="utf-8")
    return ok


def make(p: dict[str, Any], kind: str, out: Path) -> tuple[str, list[Path]]:
    from trading_intel.report_pages import fear_cards as cards
    from trading_intel.report_pages.fear_kit import shoot
    from trading_intel.vol import fear_words as fw

    out.mkdir(parents=True, exist_ok=True)
    (out / f"fear_{kind}_{p['day']}.json").write_text(json.dumps(p, indent=1), encoding="utf-8", newline="\n")
    pngs, notes = shoot(cards.pages(p, kind), out)
    for n in notes:
        print("fear_cards:", n)
    return fw.text(p, kind), pngs


def run(kind: str = "auto", day: date | None = None, *, discord: bool = True, force: bool = False,
        now: datetime | None = None, out: Path | None = None) -> int:
    """Build and post what is due. Returns the number of sets made."""
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.vol import fear_facts as ff

    now, out = now or eastern_now().replace(tzinfo=None), out or OUT
    done = {f.name for f in out.glob("*.done")} if out.exists() else set()
    if kind == "auto":
        todo = due(now, done)
    else:
        d = last_session(day or (now.date() if now.time() >= time(16, 0) else now.date() - timedelta(days=1)))
        todo = [(kind, d, f"{kind}_{d.isoformat() if kind == 'alert' else _week(d)}")]
        if f"{todo[0][2]}.done" in done and discord and not force:
            print(f"fear_cards: {todo[0][2]} was already posted (use --force to post again)")
            return 0
    if not todo:
        print("fear_cards: nothing due now")
        return 0
    settings = get_settings()
    frame = ff.panel(load_history())
    have = {d.date() for d in frame.index}
    made = 0
    for k, d, marker in todo:
        if d not in have:
            print(f"fear_cards: Cboe has no full {d} row yet (latest {max(have) if have else None}) - {k} skipped")
            continue
        p = facts(frame, d, k, make_session_factory(settings))
        if p is None or (k == "alert" and kind == "auto" and not p["alert"]["today"]):
            continue
        text, pngs = make(p, k, out)
        made += 1
        state = "not posted (--no-discord)" if not discord else (
            "posted to Discord" if post(settings, text, pngs, marker, out, force) else "Discord post FAILED")
        print(f"fear_cards: {k} {d} score {p['score']}/5, {len(pngs)} cards, "
              f"futures {'yes' if p['futures'] else 'no'}, option prices {'yes' if p['skew'] else 'no'}, {state}")
    return made


def hook() -> None:
    """Called at the end of sunday_edition and data_watch. Never raises: the host job's result must not change."""
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        log.warning("fear_cards.failed", error=f"{type(exc).__name__}: {str(exc)[:160]}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set", dest="kind", default="auto", choices=("auto", "full", "short", "alert"))
    ap.add_argument("--date", help="session to show (YYYY-MM-DD); default = the last one")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--force", action="store_true", help="post again even if this set already went out")
    a = ap.parse_args(argv)
    n = run(a.kind, date.fromisoformat(a.date) if a.date else None, discord=not a.no_discord, force=a.force)
    from trading_intel.scheduler import track

    track.report(rows_attempted=n, rows_written=n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
