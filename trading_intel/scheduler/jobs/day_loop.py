"""day_loop - created 2026-12-20. Nightly learning loop: mark yesterday's plan, update the knowledge board, lock the
next plan, post the cards to Discord. Runs on the NAS only, fixed rules, no AI, no paid service.

Mithil 12/20 20:10 (learning loop, rules frozen 10 sessions, daily cards) and 20:20 ("Build them so I can ship. Must come
from NAS automated to discord"). Plan: claude/daily-learning-loop-plan-20261220.md.
Maths: strategies/day_loop.py (plan, marks, reasons, rules) + strategies/day_knowledge.py (ideas). Cards:
report_pages/day_loop_card.py.

Order (chained last on the 19:00 "TI desk brief" task, after squeezemetrics 18:xx):
  1. the stored DAY_LOOP_PLAN made for today is marked against today's SPX 15-minute bars -> DAY_LOOP_MARK
  2. knowledge: every idea re-measured on the daily history since 2011 (nothing hand-kept)
  3. tomorrow's plan is built and stored once -> DAY_LOOP_PLAN. A stored plan is never overwritten (locked).
  4. up to 4 cards + a short text -> Discord. Review night (day 10) adds the review card.
Reads the DB owners only (desk_bars, vix_data, squeezemetrics_daily, bars_15m, the auction read); writes only the
signals table. Discord channel = DISCORD_PLAN_WEBHOOK_URL from .env when it is there, else "internal".

    python -m trading_intel.scheduler.jobs.day_loop [--date 2026-12-18] [--no-discord] [--dry] [--force]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog

from trading_intel.strategies import day_knowledge as dk
from trading_intel.strategies import day_loop as dl
from trading_intel.timeutils import eastern_now, is_trading_session, session_close

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "day_loop"
HISTORY_FROM = date(2011, 5, 2)          # first SqueezeMetrics gamma day
WD = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday"}
SKIP = ("overnight", "last", "σ", "pin", "max pain", "cash close", "unfilled", "single prints")


# ---------------------------------------------------------------- reads
def daily_history(session: Any, upto: date) -> list[dict[str, Any]]:  # noqa: ANN401
    """SPX daily bars + VIX family + dealer gamma, oldest first (a missing last bar is filled from the 15-minute bars)."""
    from sqlalchemy import select

    from trading_intel.memory.models import SqueezeMetricsDaily as SQ
    from trading_intel.memory.models import VixData as V
    from trading_intel.memory.models_desk import DeskBar as B
    from trading_intel.scheduler.jobs.next_day_call import cash_bars

    bars = {d: (h, lo, c) for d, h, lo, c in session.execute(
        select(B.date, B.high, B.low, B.close).where(B.symbol == "SPX", B.date >= HISTORY_FROM, B.date <= upto)).all()
        if None not in (h, lo, c)}
    if upto not in bars:
        t = cash_bars(session, "SPX", upto)
        if len(t) >= expected_bars(upto) - 2:
            bars[upto] = (max(b["high"] for b in t), min(b["low"] for b in t), t[-1]["close"])
    vix = {r.date: r for r in session.execute(select(V).where(V.date >= HISTORY_FROM, V.date <= upto)).scalars()}
    gex = dict(session.execute(select(SQ.date, SQ.gex).where(SQ.date >= HISTORY_FROM, SQ.date <= upto)).all())
    out = []
    for d in sorted(bars):
        v = vix.get(d)
        if v is None or v.vix is None:
            continue
        h, lo, c = bars[d]
        out.append({"date": d.isoformat(), "high": h, "low": lo, "close": c, "vix": v.vix, "vix9d": v.vix9d,
                    "vix3m": v.vix3m, "gex": gex.get(d)})
    return out


def expected_bars(d: date) -> int:
    c = session_close(d)
    return ((c.hour * 60 + c.minute) - 570) // 15


def data_problems(session: Any, day: date, hist: list[dict[str, Any]]) -> list[str]:  # noqa: ANN401
    """Holes that make tonight's plan unreliable (plain words). Rule 6: any hole = no plan."""
    from sqlalchemy import func, select

    from trading_intel.memory.models import OiChainEod as O
    from trading_intel.scheduler.jobs.next_day_call import cash_bars

    out = []
    last = hist[-1] if hist else {}
    if last.get("date") != day.isoformat():
        out.append("today's SPX close or VIX is missing")
    elif last.get("gex") is None:
        out.append("today's dealer gamma is missing")
    if len(cash_bars(session, "SPX", day)) < expected_bars(day) - 2:
        out.append("SPX 15-minute bars are incomplete")
    n = session.execute(select(func.count()).select_from(O).where(
        O.symbol == "SPX", O.source == "convex_am", O.ts == datetime.combine(day, time(0)))).scalar() or 0
    if n < 1000:
        out.append("this morning's option book is missing")
    return out


def plain(label: str) -> str:
    """Auction ladder label -> everyday words ('Fri 18 Dec value low' -> "bottom of Friday's busy zone")."""
    m = re.match(r"^(Mon|Tue|Wed|Thu|Fri) \d+ \w+ (.*)$", label)
    who, what = (WD[m[1]] + "'s", m[2]) if m else ("", label)
    if not m:
        for a, b in (("Three-week", "the 3-week"), ("This week's", "this week's"), ("Last week's", "last week's")):
            if label.startswith(a):
                who, what = b, label[len(a):].strip()
    w = what.lower()
    for key, txt in (("value high", "top of {} busy zone"), ("value low", "bottom of {} busy zone"),
                     ("poc", "{} busiest price"), ("high", "{} high"), ("low", "{} low")):
        if key in w and who:
            return txt.format(who).strip()
    if "call wall" in w:
        return "call wall"
    if "put wall" in w:
        return "put wall"
    if "gamma flip" in w:
        return "calm / wild switch"
    return label


def spx_levels(es: dict[str, Any] | None, close: float) -> dict[str, list[tuple[float, str]]]:
    """The auction ladder in SPX points, split around the close. Empty when the auction read is missing."""
    up, down = [], []
    for x in (es or {}).get("ladder") or []:
        p, lab = x.get("cash"), str(x.get("label") or "")
        if p is None or any(s in lab.lower() for s in SKIP):
            continue
        (up if p > close else down).append((float(p), plain(lab)))
    return {"up": sorted(up), "down": sorted(down, reverse=True)}


def events_for(app: Any, day: date) -> tuple[list[str], bool]:  # noqa: ANN401
    """(big US releases on ``day``, was the vendor calendar read) - ConvexValue calendar (High) + scripts/cvxmap/events.json."""
    from trading_intel.auction import context as cx

    out: list[str] = []
    ok = False
    try:
        for x in cx.calendar(app, day, [], days=14):  # 14 days: a Friday run must see Monday
            ok = ok or x.get("src") == "convex"
            if x["when"][:10] == day.isoformat() and x.get("impact") == "High":
                out.append(f"{x['event']}{' ' + x['when'][11:16] if len(x['when']) > 10 else ''}")
    except Exception as exc:  # noqa: BLE001 - no calendar never stops the plan
        log.warning("day_loop.calendar_failed", error=type(exc).__name__)
    try:
        for e in json.loads(cx.EVENTS_JSON.read_text(encoding="utf-8")).get("events") or []:
            if e.get("d") == day.isoformat() and e.get("kind") in ("Fed", "Data", "Expiry"):
                out.append(f"{e['label']}{' ' + e['t'] if e.get('t') else ''}")
    except (OSError, ValueError):
        pass
    return list(dict.fromkeys(out))[:3], ok


def swing_line(session: Any) -> str | None:  # noqa: ANN401
    """The week-swing word (GO / SMALL / WAIT) from the frozen swing gate - the same code the safety page uses."""
    from trading_intel.market import swing_gate, swing_gate_data

    try:
        return str(swing_gate.build(swing_gate_data.collect(session))["verdict"]).capitalize()
    except Exception as exc:  # noqa: BLE001 - no gate never stops the plan
        session.rollback()
        log.warning("day_loop.swing_gate_failed", error=type(exc).__name__)
        return None


# ---------------------------------------------------------------- the loop
def rows_of(session: Any, kind: str) -> list[dict[str, Any]]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import Signal

    q = select(Signal.payload).where(Signal.signal_type == kind).order_by(Signal.ts, Signal.id)
    return [p for p in session.execute(q).scalars() if p]


def store(session: Any, kind: str, ts: datetime, payload: dict[str, Any]) -> None:  # noqa: ANN401
    from trading_intel.memory.models import Signal

    session.add(Signal(ts=ts, symbol="SPX", signal_type=kind, payload=json.loads(json.dumps(payload, default=str)),
                       confidence=None))
    session.commit()


def next_session(day: date) -> date:
    d = day + timedelta(days=1)
    while not is_trading_session(d):
        d += timedelta(days=1)
    return d


def build(session: Any, day: date, markets: dict[str, Any], app: Any = None, dry: bool = False) -> dict[str, Any]:  # noqa: ANN401
    """Everything the cards need for the night of ``day`` (stores the mark and the plan unless ``dry``)."""
    from trading_intel.scheduler.jobs import next_day_call as nj
    from trading_intel.strategies import next_day_call as nd
    from trading_intel.strategies.env_trade import FOMC_DAYS

    hist = daily_history(session, day)
    board = dk.board(hist)
    tbl = dk.table(hist[-260:])
    # 1 mark the plan that was locked for today
    plans, marks = rows_of(session, dl.SIGNAL_PLAN), rows_of(session, dl.SIGNAL_MARK)
    old = next((p for p in plans if p.get("for_day") == day.isoformat()), None)
    mk = next((m for m in marks if m.get("for_day") == day.isoformat()), None)
    bars = nj.cash_bars(session, "SPX", day)
    if old and mk is None and len(bars) >= expected_bars(day) - 2:
        fresh = bool(tbl) and tbl[-1]["date"] == day.isoformat()
        mk = dl.mark(old, bars, tbl[-1].get("vix_chg") if fresh else None, tbl[-1]["close"] if fresh else None)
        if mk:
            mk["mood"] = dk.mood(tbl[-2]) if len(tbl) > 1 else "normal"
            marks.append(mk)
            if not dry:
                store(session, dl.SIGNAL_MARK, datetime.combine(day, time(16)), mk)
    # 2 + 3 the next plan (locked: a stored one is reused as it is)
    nxt = next_session(day)
    plan = next((p for p in plans if p.get("for_day") == nxt.isoformat()), None)
    if plan is None:
        f = nd.features(nj.history(session, "SPX", day, {}), "vix")
        if f is not None and f["date"] == day.isoformat():
            call = nd.make_call("SPX", f, markets.get("ES"), [], None)
            fed = nxt.isoformat() in FOMC_DAYS
            events, cal_ok = events_for(app, nxt)
            plan = dl.make_plan(call, spx_levels(markets.get("ES"), f["close"]), board["active"], nxt.isoformat(),
                                events, data_problems(session, day, hist),
                                session_close(nxt) < time(16), fed)
            plan["swing"], plan["calendar_ok"] = swing_line(session), cal_ok
            if not dry:
                store(session, dl.SIGNAL_PLAN, datetime.combine(day, time(19)), plan)
    cyc = dl.cycle(day, is_trading_session)
    in_cycle = [m for m in marks if dl.cycle(date.fromisoformat(m["for_day"]), is_trading_session)["cycle"] == cyc["cycle"]]
    return {"day": day.isoformat(), "for_day": nxt.isoformat(), "old_plan": old, "mark": mk,
            "bars": [{"t": b["ts"].strftime("%H:%M"), "h": b["high"], "l": b["low"], "c": b["close"]} for b in bars],
            "plan": plan, "board": board, "learned": dl.headline(board, mk), "cycle": cyc,
            "next_cycle": dl.cycle(nxt, is_trading_session), "rules": dl.rule_state(board["ideas"], marks),
            "record": dl.record(marks), "cycle_record": dl.record(in_cycle), "mood": dk.mood(tbl[-1]) if tbl else "normal"}


def webhook_url(settings: Any) -> tuple[str, str]:  # noqa: ANN401
    """(url, which) - its own channel when DISCORD_PLAN_WEBHOOK_URL is in .env, else "internal"."""
    from trading_intel.clients.discord import webhook

    try:
        for ln in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            if ln.startswith("DISCORD_PLAN_WEBHOOK_URL="):
                u = ln.split("=", 1)[1].strip().strip("\"'")
                if u:
                    return u, "its own channel"
    except OSError:
        pass
    return webhook(settings, "DISCORD_INTERNALS_WEBHOOK_URL"), "internal"


def main(argv: list[str] | None = None) -> int:
    from trading_intel.clients.cboe import CboeClient
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.scheduler.jobs import auction_read as ar

    ap = argparse.ArgumentParser(prog="day_loop", description=__doc__.splitlines()[0])
    ap.add_argument("--date", help="the close to stand on (default: today ET)")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--dry", action="store_true", help="store nothing (cards are still built)")
    ap.add_argument("--force", action="store_true", help="post again even if this night was already posted")
    a = ap.parse_args(argv)
    now, st = eastern_now(), get_settings()
    day = date.fromisoformat(a.date) if a.date else now.date()
    if not is_trading_session(day):
        print(f"day_loop: {day} is not a session - nothing to do")
        return 0
    if not a.date and now.time() < session_close(day):
        print("day_loop: the session is not over - nothing to do (evening job)")
        return 0
    t = datetime.combine(day, time(19))
    past = now.replace(tzinfo=None) >= datetime.combine(next_session(day), time(9, 30))
    if past and not a.dry:  # a plan written after the open would be hindsight - never stored, never posted
        print(f"day_loop: {next_session(day)} is already open - too late to lock a plan for it; nothing stored, nothing posted")
        return 0
    app = None
    try:
        from trading_intel.clients.convex_app import ConvexAppClient

        app = ConvexAppClient(st)
        app.login()
    except Exception as exc:  # noqa: BLE001 - events.json still gives Fed / data days
        log.warning("day_loop.convex_app_failed", error=type(exc).__name__)
        app = None
    with make_session_factory(st)() as s:
        if not a.dry:
            try:
                from trading_intel.clients.cvforge import CVForgeClient
                from trading_intel.scheduler.jobs import futures_bars

                futures_bars.bank(s, CVForgeClient(st, timeout=60.0), days=3)
            except Exception as exc:  # noqa: BLE001 - uses the bars already banked
                s.rollback()
                log.warning("day_loop.bank_failed", error=type(exc).__name__)
        try:
            data = ar.build(s, None, CboeClient(), None, now=t if past else None, bank=False, replay=past)
            markets = {k: ar.slim(m) for k, m in data["markets"].items()}
        except Exception as exc:  # noqa: BLE001 - the plan then uses distances instead of levels
            s.rollback()
            log.warning("day_loop.auction_failed", error=str(exc)[:160])
            markets = {}
        res = build(s, day, markets, app, dry=a.dry)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"day_loop_{day}.json").write_text(json.dumps(res, default=str, indent=1), encoding="utf-8")
    p, m = res["plan"], res["mark"]
    print(f"day_loop {day}: mark {m['n_passed']}/{m['n_tested']} (dumb {m['dumb']})" if m else f"day_loop {day}: no plan to mark")
    print(f"learned: {res['learned'][0]} | plan {res['for_day']}: "
          + (f"{p['stance']} | go {p['go']['price']}>{p['go_target']['price']} floor {p['floor']['price']}>"
             f"{p['floor_target']['price']} | {p['size']} | lean {p['lean']}" if p else "none (inputs missing)"))
    from trading_intel.report_pages.day_loop_card import discord_text, write_cards

    pngs = write_cards(res, OUT)
    if not a.no_discord:
        done = OUT / f"day_loop_{day}.posted"
        if done.exists() and not a.force:
            print("day_loop: already posted for this night (use --force)")
        else:
            from trading_intel.clients.discord import post_files

            url, where = webhook_url(st)
            ok = bool(url) and post_files(url, discord_text(res), pngs, username="SPX daily loop")
            print(f"day_loop: Discord ({where}) {'posted ' + str(len(pngs)) + ' cards' if ok else 'NOT posted'}")
            if ok:
                done.write_text(now.isoformat(timespec="minutes"), encoding="utf-8")
    from trading_intel.scheduler import track

    track.report(rows_attempted=2, rows_written=0 if a.dry else int(bool(m)) + int(bool(p)))
    return 0 if p else 1


if __name__ == "__main__":
    sys.exit(main())
