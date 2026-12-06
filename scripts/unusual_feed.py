#!/usr/bin/env python
"""unusual_feed.py - 2026-12-05, Claude for Mithil. The cockpit "Unusual" tab's files (MOD case).

Reads tas_unusual_contract (written live by tas_capture_job: every single-stock print counted per contract, rule v1 =
>= 100 lots, >= 3x open interest before today, >= 5% of the name's normal day - trading_intel/flow/unusual_contracts.py)
and writes, for the cockpit (http://192.168.1.211:8899, tab Unusual):

  scripts/cvxmap/data/unusual/<YYYYMMDD>.json   one file per session: every flagged contract (today's is rewritten
                                                every minute while the tab's feed runs)
  scripts/cvxmap/data/unusual/index.json        the sessions on file (newest first) with their counts
  scripts/cvxmap/data/unusual.html              the page (copied from scripts/cvxmap/unusual_page.html)

Each pass also fills the next-day open-interest check (oi_next / opened / closed) for earlier sessions whose next
chain-bank close (16:05) has landed, and rewrites those day files.

[stated] Mithil 12/05 17:44: "no new report on telegram. just history that i can call using mcp. or on live cockpit
with day dropdown selection and filter" - so this writes files only; no Telegram, no page of its own.

RUN: called every minute from scripts/whales_feed.py (DSM "TI whales feed", Mon-Fri 09:31-16:05) - no new task.
    python scripts/unusual_feed.py --once            today + catch-up of missing / unfilled days
    python scripts/unusual_feed.py --date 2026-12-04 one stored day
Read-only on the vendor side (no vendor calls, rule 1), no AI (rule 7), descriptive (rule 4).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

DIR = HERE / "cvxmap" / "data" / "unusual"
PAGE_SRC = HERE / "cvxmap" / "unusual_page.html"     # version-controlled page; served from data/ as unusual.html
KEEP_DAYS = 60          # day files listed in the index (the table keeps everything)
FILL_DAYS = 5           # sessions back that still get the next-day OI check


def _now() -> str:
    from trading_intel.timeutils import eastern_now

    return eastern_now().replace(tzinfo=None).isoformat(timespec="seconds")


def _t(v: object) -> str | None:
    return v.strftime("%H:%M") if isinstance(v, datetime) else None


def row_json(r: dict) -> dict:
    """One flagged contract, short keys for the page."""
    lots = int(r.get("lots") or 0)
    signed = int(r.get("buy_lots") or 0) + int(r.get("sell_lots") or 0)
    return {
        "s": r["symbol"], "root": r["root"], "exp": r["expiry"].isoformat(), "k": r["strike"], "cp": r["cp"],
        "lots": lots, "buy": int(r.get("buy_lots") or 0), "sell": int(r.get("sell_lots") or 0),
        "buy_pct": round(100.0 * int(r.get("buy_lots") or 0) / signed) if signed else None,
        "prem": round(r.get("premium_usd") or 0.0), "px": r.get("avg_price"), "spot": r.get("spot"),
        "oi": r.get("oi_prev"), "x_oi": r.get("x_oi"), "vol20": round(r["name_vol20"]) if r.get("name_vol20") else None,
        "pct": r.get("pct_name"), "otm": r.get("otm_pct"), "dte": r.get("dte"), "n": int(r.get("n_prints") or 0),
        "t0": _t(r.get("first_ts")), "t1": _t(r.get("last_ts")), "tf": _t(r.get("flagged_ts")),
        "build": bool(r.get("build")), "oi_next": r.get("oi_next"), "oi_read": r.get("oi_read"),
        "pk": int(r.get("peak_min_lots") or 0), "pkn": int(r.get("peak_min_prints") or 0), "pkt": _t(r.get("peak_min_ts")),
        "pk_pct": round(100.0 * int(r.get("peak_min_lots") or 0) / lots) if lots else None,
        "leg_pct": round(100.0 * int(r.get("spread_lots") or 0) / lots) if lots else None,
        "spr": round(100.0 * (r["ask"] - r["bid"]) / ((r["ask"] + r["bid"]) / 2)) if r.get("ask") and r.get("bid")
        is not None and (r["ask"] + r["bid"]) > 0 else None,
        "iv": round(100.0 * r["iv"]) if r.get("iv") else None,
        "acc": r.get("accum_days"), "pxn": r.get("prem_x_name"), "trend": r.get("trend"), "trend_ok": r.get("trend_ok"),
        "ext": r.get("ext_atr"), "mkt": r.get("market"), "gl": r.get("gamma_level"), "vl": r.get("vanna_level"),
        "inv": r.get("invalid_px"), "earn": r["next_earn"].isoformat() if r.get("next_earn") else None,
        "earn_est": r.get("earn_est"), "conf": r.get("confluence"), "inf": r.get("informed"),
        "inf_tags": r.get("informed_tags"), "m1": r.get("move_1d"), "m5": r.get("move_5d"),
    }


def day_json(rows: list[dict], day: date) -> dict:
    from trading_intel.flow import unusual_context as C
    from trading_intel.flow import unusual_contracts as U

    return {"day": day.isoformat(), "gen": _now(),
            "asof": max((_t(r.get("last_ts")) or "" for r in rows), default="") or None,
            "rule": {"v": U.RULE, "min_lots": U.MIN_LOTS, "x_oi": U.X_OI, "name_pct": U.NAME_SHARE * 100,
                     "no_base_lots": U.NO_BASE_LOTS},
            "n": len(rows), "builds": sum(1 for r in rows if r.get("build")),
            "modlike": sum(1 for r in rows if (r.get("informed") or 0) >= C.INFORMED_MIN),
            "rows": [row_json(r) for r in rows]}


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(path)


def _sessions(sf: Callable, limit: int) -> list[date]:
    from sqlalchemy import text

    with sf() as s:
        return [d if isinstance(d, date) else date.fromisoformat(str(d)) for (d,) in s.execute(text(
            "SELECT DISTINCT trade_date FROM tas_unusual_contract ORDER BY trade_date DESC LIMIT :n"),
            {"n": limit}).all()]


def write_day(sf: Callable, day: date) -> dict:
    from trading_intel.flow import unusual_contracts as U

    with sf() as s:
        obj = day_json(U.day_rows(s, day), day)
    write_json(DIR / f"{day:%Y%m%d}.json", obj)
    return obj


def write_index(sf: Callable, today: date | None = None) -> dict:
    days = _sessions(sf, KEEP_DAYS)
    if today is not None and today not in days:
        days = [today, *days]
    out = []
    for d in sorted(days, reverse=True):
        p = DIR / f"{d:%Y%m%d}.json"
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
            out.append({"day": d.isoformat(), "n": j.get("n", 0), "builds": j.get("builds", 0),
                        "modlike": j.get("modlike", 0)})
        except (OSError, ValueError):
            out.append({"day": d.isoformat(), "n": None, "builds": None})
    idx = {"gen": _now(), "days": out}
    write_json(DIR / "index.json", idx)
    return idx


def fill_and_catch_up(sf: Callable, today: date) -> list[date]:
    """Next-day OI for recent sessions still missing it; write any day file that is missing. Returns days rewritten."""
    from sqlalchemy import text

    from trading_intel.flow import unusual_context as C
    from trading_intel.flow import unusual_contracts as U

    redo = []
    with sf() as s:
        todo = [d for (d,) in s.execute(text(
            "SELECT DISTINCT trade_date FROM tas_unusual_contract WHERE oi_next IS NULL AND trade_date < :t "
            "ORDER BY trade_date DESC LIMIT :n"), {"t": today, "n": FILL_DAYS}).all()]
        for d in todo:
            d = d if isinstance(d, date) else date.fromisoformat(str(d))
            if U.fill_next_oi(s, d, client=U._od_client()):
                redo.append(d)
        for (d,) in s.execute(text(
                "SELECT DISTINCT trade_date FROM tas_unusual_contract WHERE move_5d IS NULL AND trade_date < :t "
                "ORDER BY trade_date DESC LIMIT 10"), {"t": today}).all():
            d = d if isinstance(d, date) else date.fromisoformat(str(d))
            if C.fill_moves(s, d) and d not in redo:
                redo.append(d)
    for d in _sessions(sf, KEEP_DAYS):
        if d != today and (d in redo or not (DIR / f"{d:%Y%m%d}.json").exists()):
            write_day(sf, d)
            redo.append(d) if d not in redo else None
    return redo


def copy_page() -> None:
    dst = DIR.parent / "unusual.html"
    try:
        src = PAGE_SRC.read_bytes()
        if not dst.exists() or dst.read_bytes() != src:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src)
    except OSError as exc:
        print(f"unusual_feed.page ERROR: {exc}", flush=True)


_CACHE: dict = {}


def enrich_today(sf: Callable, today: date) -> int:
    """Context columns (trend, levels, earnings, confluence, MOD-like score) for today's flags, every 15 min a row."""
    from trading_intel.flow import unusual_context as C
    from trading_intel.timeutils import eastern_now

    cache = _CACHE.get(today)
    if cache is None:
        _CACHE.clear()
        cache = _CACHE[today] = C.NameCache(today)
    with sf() as s:
        return C.enrich_day(s, today, cache, eastern_now().replace(tzinfo=None))


def run(sf: Callable, today: date) -> dict:
    """One pass: catch-up + context + today's live file + index (+ the page itself)."""
    copy_page()
    try:
        enrich_today(sf, today)
    except Exception as exc:  # noqa: BLE001
        print(f"unusual_feed.context ERROR: {str(exc)[:200]}", flush=True)
    try:
        fill_and_catch_up(sf, today)
    except Exception as exc:  # noqa: BLE001 - the live file must still be written
        print(f"unusual_feed.fill ERROR: {str(exc)[:200]}", flush=True)
    obj = write_day(sf, today)
    write_index(sf, today)
    print(f"unusual_feed.done day={today} flagged={obj['n']} builds={obj['builds']} asof={obj['asof']}", flush=True)
    return obj


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="today + catch-up, then exit")
    ap.add_argument("--date", help="YYYY-MM-DD: rewrite one stored day")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    sf = make_session_factory(get_settings())
    if a.date:
        write_day(sf, date.fromisoformat(a.date))
        write_index(sf)
        return 0
    from trading_intel.timeutils import eastern_today

    run(sf, eastern_today())
    return 0


if __name__ == "__main__":
    sys.exit(main())
