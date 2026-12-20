#!/usr/bin/env python
"""flow_alerts.py - 2026-12-20, Claude for Mithil. Option-flow alerts (Judah Rhodie style): sort -> alert -> confirm
-> compile. Logic: trading_intel/flow/flow_alerts.py (rule fa1; test claude/flow-alert-sort-test-20261219.md).

Three posts to Discord #optionflow (DISCORD_FLOW_WEBHOOK_URL - [stated] 12/17 + 12/19 webhook check):
  LIVE      every minute 09:32-16:05: one line per new single-leg sure-side big print contract (~45 a day in the
            9/22-12/11 test), at most 6 lines a minute, ~2 minutes after the print (its other legs must be in).
            Rolls, spreads and spread legs are never posted - they are shown grey on the Unusual tab.
  MORNING   first pass of the day (09:32, once OCC's overnight open interest is in): did yesterday's posted alerts
            open? ✓ opened / ✗ closed / ~ mixed. Open interest for EVERY stored contract of yesterday is filled.
  EVENING   16:06, once the day's prints are final: names building (same side 3+ of the last 5 sessions, no
            other-side day) with a 5-day dot strip, net $, lots, OI built, NEW / still building / broken; bearish =
            "distribution - watch" (bearish builds went the wrong way in the Sep-Dec test). One self-check line:
            every stored alert's 5-day move vs SPY by label, recomputed nightly.
Files for the cockpit Unusual tab -> Flow alerts (scripts/cvxmap/unusual_page.html):
  scripts/cvxmap/data/unusual/flow_<YYYYMMDD>.json   the session's rows (alerts + grey rows) + builds
  scripts/cvxmap/data/unusual/flow_index.json        sessions on file
  scripts/cvxmap/data/unusual/flow_score.json        the nightly self-check

RUN: called every minute by scripts/whales_feed.py (DSM "TI whales feed" 09:31-16:20) - NO new DSM task.
    python scripts/flow_alerts.py --backfill 2026-09-22 2026-12-18   labels for past sessions (no Discord)
    python scripts/flow_alerts.py --date 2026-12-18 [--post]         rebuild one day (+ post its evening card)
    python scripts/flow_alerts.py --morning [--post]                 the OI fill + ✓/✗ card now
    python scripts/flow_alerts.py --dry                              one live pass, print instead of posting
Vendor: optionsdata.ai for open interest only (a few hundred look-ups a morning). Descriptive flow only (rule 4).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

DIR = HERE / "cvxmap" / "data" / "unusual"
STATE = DIR / "flow_posts.json"          # which morning / evening cards went out (restart-safe)
OPEN = time(9, 30)
LAG_S = 120                              # a print is sorted 2 minutes after it prints (its other legs must be in)
LIVE_MAX = 6                             # lines per minute at most
# Dec 2026 runs ~80-100 alerts a session (the 9/22-12/11 average was ~46). True = post only the ones bigger than the
# contract's open interest at the open (about a third; +1.25% vs +0.09% 5-day in the test, small sample) - the rest
# stay on the Unusual tab. Mithil's call; default = the agreed rule (every single-leg sure-side alert).
LIVE_OPENING_ONLY = False
FRESH_MIN = 15                           # never post a line older than this (restart / catch-up)
EVENING_AT = time(16, 6)
MORNING_GIVE_UP = time(10, 30)           # no OCC OI by then: post what is in (?) rather than nothing
OD_PER_PASS = 20                         # live open-interest look-ups per minute (start-of-day OI for the line)
WEBHOOK = "DISCORD_FLOW_WEBHOOK_URL"
_MEM: dict = {}                          # {"day": date, "wm": datetime, "prints": {id: print}}


def _now() -> datetime:
    from trading_intel.timeutils import eastern_now

    return eastern_now()


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(path)


def _state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _mark(key: str, day: date) -> None:
    st = _state()
    st[key] = day.isoformat()
    write_json(STATE, st)


def _od() -> object | None:
    try:
        from trading_intel.clients.optionsdata import OptionsDataClient
        from trading_intel.config import get_settings

        return OptionsDataClient(get_settings(), timeout=15.0)
    except Exception:
        return None


def _post(text: str, dry: bool) -> bool:
    if dry:
        print(text, flush=True)
        return True
    from trading_intel.clients.discord import post_text, webhook
    from trading_intel.config import get_settings

    url = webhook(get_settings(), WEBHOOK)
    if not url:
        print(f"flow_alerts: {WEBHOOK} not set - not posted", flush=True)
        return False
    return post_text(url, text, username="Option flow")


# ---------------------------------------------------------------- page files
def row_json(r: dict) -> dict:
    from trading_intel.flow import flow_alerts as F

    t = r.get("first_ts")
    out = {"s": r["symbol"], "exp": r["expiry"].isoformat(), "k": r["strike"], "cp": r["cp"], "kind": r["kind"],
           "dir": r["direction"], "sure": r.get("sure_pct"), "tier": r.get("tier"), "lots": r.get("lots"),
           "prem": round(float(r.get("premium_usd") or 0)), "px": r.get("avg_price"), "buy": r.get("buy_lots"),
           "sell": r.get("sell_lots"), "n": r.get("n_prints"), "spot": r.get("spot"),
           "t": t.strftime("%H:%M") if isinstance(t, datetime) else None,
           "posted": r["posted_ts"].strftime("%H:%M") if isinstance(r.get("posted_ts"), datetime) else None,
           "oi": r.get("oi_prev"), "oi_next": r.get("oi_next"), "oi_read": r.get("oi_read"),
           "alert": F.is_alert(r), "dte": (r["expiry"] - r["trade_date"]).days}
    return {k: v for k, v in out.items() if v is not None}


def write_day(sf: Callable, day: date, bl: list[dict] | None = None) -> dict:
    from trading_intel.flow import flow_alerts as F

    with sf() as s:
        rows = F.rows_for(s, [day])
        if bl is None:
            days = F.sessions_before(s, day, F.BUILD_DAYS + 1)
            by = {d: F.name_day(F.rows_for(s, [d])) for d in days}
            bl = F.builds(days, by)
            strip_days = days[-F.BUILD_DAYS:]
        else:
            strip_days = F.sessions_before(s, day, F.BUILD_DAYS)
    rows.sort(key=lambda r: (not F.is_alert(r), -float(r.get("premium_usd") or 0)))
    obj = {"day": day.isoformat(), "asof": _now().strftime("%H:%M"), "rule": F.RULE,
           "n": len(rows), "alerts": sum(1 for r in rows if F.is_alert(r)),
           "posted": sum(1 for r in rows if r.get("posted_ts")),
           "opened": sum(1 for r in rows if F.is_alert(r) and r.get("oi_read") == "opened"),
           "strip_days": [d.isoformat() for d in strip_days],
           "builds": bl, "rows": [row_json(r) for r in rows]}
    write_json(DIR / f"flow_{day.strftime('%Y%m%d')}.json", obj)
    try:
        idx = json.loads((DIR / "flow_index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        idx = {"days": []}
    keep = {x["day"]: x for x in idx.get("days", [])}
    keep[day.isoformat()] = {"day": day.isoformat(), "alerts": obj["alerts"], "n": obj["n"],
                             "builds": sum(1 for b in bl if b["status"] != "broken")}
    idx["days"] = sorted(keep.values(), key=lambda x: x["day"], reverse=True)[:400]
    write_json(DIR / "flow_index.json", idx)
    return obj


# ---------------------------------------------------------------- the three steps
def live_pass(sf: Callable, day: date, now: datetime, dry: bool = False, client: object | None = None) -> int:
    """Sort the new prints, grow the contract rows, post fresh alerts. Returns lines posted."""
    from trading_intel.flow import flow_alerts as F

    if _MEM.get("day") != day:
        _MEM.clear()
        _MEM.update(day=day, wm=datetime.combine(day, OPEN), prints={})
    hi = now - timedelta(seconds=LAG_S)
    if hi <= _MEM["wm"]:
        return 0
    with sf() as s:
        new = F.big_prints(s, day, _MEM["wm"], hi)
        _MEM["wm"] = hi
        touched = set()
        for p in new:
            _MEM["prints"][p["id"]] = p
            touched.add((p["root"], p["expiry"], float(p["strike"]), p["cp"]))
        if not touched:
            return 0
        allrows = F.group(_MEM["prints"].values())
        F.upsert(s, day, [allrows[k] for k in touched])
        F.fill_oi(s, day, which="prev", client=client, budget=OD_PER_PASS, only_alerts=True)
        fresh = now - timedelta(minutes=FRESH_MIN)
        from sqlalchemy import select

        from trading_intel.memory.models import FlowAlert

        cand = [r for r in s.execute(select(FlowAlert).where(FlowAlert.trade_date == day,
                                                             FlowAlert.posted_ts.is_(None))).scalars()
                if F.is_alert({"kind": r.kind, "sure_pct": r.sure_pct, "direction": r.direction})
                and r.last_ts is not None and r.last_ts >= fresh
                and (not LIVE_OPENING_ONLY or (r.oi_prev is not None and (r.lots or 0) > r.oi_prev))]
        if not cand:
            return 0
        cand.sort(key=lambda r: r.first_ts or r.last_ts)
        go, extra = cand[:LIVE_MAX], len(cand) - LIVE_MAX
        cols = FlowAlert.__table__.c.keys()
        dicts = [{k: getattr(r, k) for k in cols} for r in go]
        text = F.live_text(dicts, max(0, extra), F.rare_keys(s, day),
                           F.next_earnings(s, day, {d["symbol"] for d in dicts}))
        if _post(text, dry):
            stamp = _now()
            for r in cand:                       # the overflow was announced on the "+N more" line
                r.posted_ts = stamp
            s.commit()
        return len(go)


def morning(sf: Callable, today: date, now: datetime, dry: bool = False, client: object | None = None,
            force: bool = False) -> bool:
    """Fill next-day open interest for the previous session's rows, then the ✓ / ✗ card (once a day)."""
    from trading_intel.flow import flow_alerts as F

    if not force and _state().get("morning") == today.isoformat():
        return False
    with sf() as s:
        prev = [d for d in F.sessions_before(s, today - timedelta(days=1), 1)]
        if not prev:
            _mark("morning", today)
            return False
        d = prev[0]
        if not force and _state().get("morning_for") == d.isoformat():     # a holiday: that card already went out
            _mark("morning", today)
            return False
        # optionsdata.ai (~0.3 s a look-up) for the alerts, the chain bank for the grey rows: keeps this pass short
        F.fill_oi(s, d, which="prev", client=client, budget=150, only_alerts=True)
        F.fill_oi(s, d, which="next", client=client, budget=150, only_alerts=True)
        F.fill_oi(s, d, which="prev", client=None)
        F.fill_oi(s, d, which="next", client=None)
        rows = F.rows_for(s, [d])
    alerts = [r for r in rows if F.is_alert(r)]
    shown = [r for r in alerts if r.get("posted_ts")] or alerts
    have = sum(1 for r in shown if r.get("oi_next") is not None)
    if shown and have < 0.5 * len(shown) and now.time() < MORNING_GIVE_UP and not force:
        print(f"flow_alerts.morning {d}: OCC open interest not in yet ({have}/{len(shown)}) - retry next pass",
              flush=True)
        return False
    write_day(sf, d)
    ok = True
    if shown:
        ok = _post(F.morning_text(d, shown), dry)
    if ok:
        _mark("morning", today)
        _mark("morning_for", d)
    print(f"flow_alerts.morning {d}: {len(shown)} alerts, OI read {have}, posted={ok and bool(shown)}", flush=True)
    return ok


def evening(sf: Callable, day: date, dry: bool = False, client: object | None = None, force: bool = False,
            post: bool = True) -> dict:
    """Final rebuild of the day, Building card + self-check (once a day)."""
    from trading_intel.flow import flow_alerts as F

    if not force and _state().get("evening") == day.isoformat():
        return {}
    with sf() as s:
        if not F.build_day(s, day) and not F.rows_for(s, [day]):   # no session today (holiday): nothing to post
            _mark("evening", day)
            print(f"flow_alerts.evening {day}: no big prints - no card", flush=True)
            return {}
        # the whole session was sorted again above: catches prints that came in late
        F.fill_oi(s, day, which="prev", client=client, budget=200)
        days = F.sessions_before(s, day, F.BUILD_DAYS + 1)
        by = {d: F.name_day(F.rows_for(s, [d])) for d in days}
        bl = F.builds(days, by)
        hist = F.rows_for(s, F.sessions_before(s, day, 400))
        px = F.closes(s, {r["symbol"] for r in hist}, min(r["trade_date"] for r in hist) if hist else day,
                      day + timedelta(days=1))
    sc = F.score(hist, px, 5)
    sc10 = F.score(hist, px, 10)
    write_json(DIR / "flow_score.json", {"asof": day.isoformat(), "rule": F.RULE, "h5": sc, "h10": sc10})
    obj = write_day(sf, day, bl)
    ok = _post(F.building_text(day, bl, sc), dry) if post else True
    if ok and post:
        _mark("evening", day)
    print(f"flow_alerts.evening {day}: rows={obj['n']} alerts={obj['alerts']} builds="
          f"{sum(1 for b in bl if b['status'] != 'broken')} posted={ok and post}", flush=True)
    return obj


def run(sf: Callable, today: date, now: datetime | None = None, dry: bool = False) -> None:
    """One whales-feed pass. Never raises (the feed must keep running)."""
    now = now or _now()
    cl = _MEM.get("od")
    if cl is None:
        cl = _MEM["od"] = _od() or False
    client = cl or None
    t = now.time()
    try:
        morning(sf, today, now, dry, client)
    except Exception as exc:
        print(f"flow_alerts.morning ERROR: {str(exc)[:200]}", flush=True)
    if t < EVENING_AT:
        try:
            n = live_pass(sf, today, now, dry, client)
            if n:
                print(f"flow_alerts.live posted {n}", flush=True)
            if _MEM.get("prints"):
                write_day(sf, today)
        except Exception as exc:
            print(f"flow_alerts.live ERROR: {str(exc)[:200]}", flush=True)
    else:
        try:
            evening(sf, today, dry, client)
        except Exception as exc:
            print(f"flow_alerts.evening ERROR: {str(exc)[:200]}", flush=True)


def backfill(sf: Callable, lo: date, hi: date, oi_last: int = 10) -> int:
    """Labels for past sessions (no Discord): sort every stored day, OI from the chain bank (history)."""
    from sqlalchemy import text

    from trading_intel.flow import flow_alerts as F

    with sf() as s:
        days = [d if isinstance(d, date) else date.fromisoformat(str(d)[:10]) for (d,) in s.execute(text(
            "SELECT DISTINCT trade_date FROM tas_prints WHERE trade_date >= :a AND trade_date <= :b AND root = 'AAPL' "
            "ORDER BY 1"), {"a": lo, "b": hi})]
    n = 0
    oi_days = set(days[-oi_last:])
    for d in days:
        with sf() as s:
            rows = F.build_day(s, d)
            if d in oi_days:                     # open interest (chain bank) only for the recent sessions: slow
                F.fill_oi(s, d, which="prev", client=None, only_alerts=True)
                F.fill_oi(s, d, which="next", client=None, only_alerts=True)
        n += len(rows)
        print(f"flow_alerts.backfill {d}: {len(rows)} rows, {sum(1 for r in rows.values() if F.is_alert(r))} alerts",
              flush=True)
    for d in days[-10:]:
        write_day(sf, d)
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backfill", nargs=2, metavar=("FROM", "TO"))
    ap.add_argument("--date", help="YYYY-MM-DD: rebuild one stored day (+ files)")
    ap.add_argument("--morning", action="store_true")
    ap.add_argument("--post", action="store_true", help="with --date / --morning: post to Discord")
    ap.add_argument("--dry", action="store_true", help="print the Discord text instead of posting")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    sf = make_session_factory(get_settings())
    if a.backfill:
        n = backfill(sf, date.fromisoformat(a.backfill[0]), date.fromisoformat(a.backfill[1]))
        print(f"flow_alerts.backfill done: {n} rows", flush=True)
        return 0
    if a.date:
        evening(sf, date.fromisoformat(a.date), dry=a.dry or not a.post, client=_od(), force=True,
                post=a.post or a.dry)
        return 0
    now = _now()
    if a.morning:
        morning(sf, now.date(), now, dry=a.dry or not a.post, client=_od(), force=True)
        return 0
    run(sf, now.date(), now, dry=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
