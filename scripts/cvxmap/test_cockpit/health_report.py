"""
MAP health reports for the TEST side (2026-12-13, Stage 2 of the one build). Mithil 12/13 14:23: "risk3: agree with plan
but no need live, report at the end is imp than live as no plan to trade. risk 4: we can do it in background and report
at the end of week".

Three jobs, run by the test robot (replay_readouts.py --watch) after the nightly replay at 23:30 ET. 0 vendor calls:
  1. MAP levels to the database (Stage 2 risk 1): each replayed 15-min read-out's SPX levels go to sd_levels,
     book 'pg_orig' (the main cockpit's MAP = "Original") and 'pg_std' (the test standard): gamma zero nearest spot,
     vanna zero nearest spot, the into-the-close pin level. Same table as the house engine's own levels (sd_live.py,
     books 0dte / week / month / all from optionsdata.ai), so the two can be compared row by row.
  2. Lateness (risk 3): the test server logs how old live.json is every minute 09:30-16:20 ET
     (data/test/health/lateness_YYYYMMDD.ndjson). The nightly line: minutes over 90 s late, the worst delay and when.
  3. Friday backup-map report (risk 4): for the week, Convex MAP (pg_orig) vs the optionsdata.ai house map (sd_levels
     book 0dte) at the same 15-min slots - how far apart the gamma zero lines are - plus each day's Convex lateness.
     data/test/health/weekly_YYYYMMDD.json + one Telegram message.

    python health_report.py --day 2026-12-11            nightly part for one day (no Telegram with --no-push)
    python health_report.py --week 2026-12-11           the Friday report for the week ending that day
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
HEALTH = DATA / "test" / "health"
REPLAY = DATA / "test" / "replay"
REPO = HERE.parent.parent.parent
LATE_S = 90.0
BOOKS = {"off|P": "pg_orig", "std|P": "pg_std"}


# ── lateness (written by serve_cvx_test.py every minute) ──────────────────────────────────────────────────────────
def lateness_record(live_path: Path, now: dt.datetime) -> dict | None:
    """One minute's record: how old live.json is (its own ts, else the file time). ``now`` = ET, naive."""
    try:
        j = json.loads(live_path.read_text(encoding="utf-8"))
        ts = j.get("ts")
        t = dt.datetime.fromisoformat(str(ts)[:19]) if ts else None
    except Exception:
        t = None
    if t is None:
        try:
            from zoneinfo import ZoneInfo
            t = dt.datetime.fromtimestamp(live_path.stat().st_mtime, ZoneInfo("America/New_York")).replace(tzinfo=None)
        except OSError:
            return None
    return {"t": now.strftime("%H:%M"), "age_s": round((now - t).total_seconds(), 1)}


def log_lateness(live_path: Path, now: dt.datetime, out_dir: Path = HEALTH) -> dict | None:
    m = now.hour * 60 + now.minute
    if not (9 * 60 + 30 <= m <= 16 * 60 + 20) or now.weekday() >= 5:
        return None
    rec = lateness_record(live_path, now)
    if rec:
        out_dir.mkdir(parents=True, exist_ok=True)
        with (out_dir / f"lateness_{now:%Y%m%d}.ndjson").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    return rec


def lateness_summary(day: str, out_dir: Path = HEALTH) -> dict:
    """day = YYYYMMDD -> minutes logged, minutes over 90 s, worst delay and when."""
    p = out_dir / f"lateness_{day}.ndjson"
    rows = []
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    if not rows:
        return {"day": day, "minutes": 0, "late": None, "worst_s": None, "worst_at": None}
    late = [r for r in rows if r["age_s"] > LATE_S]
    w = max(rows, key=lambda r: r["age_s"])
    return {"day": day, "minutes": len(rows), "late": len(late), "worst_s": w["age_s"], "worst_at": w["t"]}


# ── MAP levels to the database ────────────────────────────────────────────────────────────────────────────────────
def _nearest(vals, spot):
    vals = [v for v in vals if v is not None]
    return min(vals, key=lambda v: (abs(v - spot), v)) if vals else None


def readout_level_rows(day: str, replay_dir: Path = REPLAY) -> list[dict]:
    """Replayed read-outs of one day -> sd_levels rows (books pg_orig / pg_std)."""
    p = replay_dir / f"readouts_{day}.jsonl"
    if not p.is_file():
        return []
    d0 = dt.datetime.strptime(day, "%Y%m%d")
    out = []
    from trading_intel.timeutils import eastern_now
    now = eastern_now().replace(tzinfo=None, microsecond=0)
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if j.get("stale") or not j.get("cfgs") or not j.get("spot"):
            continue
        hh, mm = (int(x) for x in str(j["slot"]).split(":"))
        ts = d0.replace(hour=hh, minute=mm)
        S = float(j["spot"])
        for cfg, book in BOOKS.items():
            c = (j["cfgs"] or {}).get(cfg) or {}
            if not c or c.get("err"):
                continue
            pin = ((c.get("close") or {}).get("pin") or {}).get("lvl")
            out.append({"ts": ts, "symbol": "SPX", "book": book, "spot": S,
                        "gamma_flip": _nearest([z.get("z") for z in c.get("zeros") or []], S),
                        "vanna_zero": _nearest([z.get("z") for z in c.get("vzeros") or []], S),
                        "max_gamma": pin, "note": "cockpit page read-out (replay)", "ingested_at": now})
    return out


def write_level_rows(rows: list[dict]) -> int:
    if not rows:
        return 0
    from trading_intel.config import get_settings
    from trading_intel.equity.store import upsert
    from trading_intel.memory.db import make_session_factory
    from trading_intel.memory.models import SdLevel

    with make_session_factory(get_settings())() as s:
        n = upsert(s, SdLevel, rows, ["ts", "symbol", "book"])
        s.commit()
    return n


# ── Friday backup-map report ─────────────────────────────────────────────────────────────────────────────────────
def compare_rows(conv: list[dict], od: list[dict]) -> dict:
    """Convex MAP rows (pg_orig) vs optionsdata house rows (0dte) -> gap stats on the gamma zero line (pure)."""
    byt = {}
    for r in od:
        byt.setdefault(r["ts"].replace(second=0, microsecond=0), r)
    gaps, missing_od, one_side = [], 0, 0
    for r in conv:
        t = r["ts"].replace(second=0, microsecond=0)
        o = byt.get(t) or byt.get(t + dt.timedelta(minutes=1)) or byt.get(t - dt.timedelta(minutes=1))
        if o is None:
            missing_od += 1
            continue
        a, b = r.get("gamma_flip"), o.get("gamma_flip")
        if a is None or b is None:
            one_side += (a is None) != (b is None)
            continue
        gaps.append(abs(a - b))
    gaps.sort()
    med = gaps[len(gaps) // 2] if gaps else None
    return {"slots": len(conv), "compared": len(gaps), "median_gap_pts": round(med, 1) if med is not None else None,
            "within_5_pts": sum(g <= 5 for g in gaps), "one_side_only": one_side, "no_backup_row": missing_od}


def weekly(end: dt.date, push: bool = True, out_dir: Path = HEALTH) -> dict:
    from sqlalchemy import select

    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.memory.models import SdLevel

    start = end - dt.timedelta(days=end.weekday())
    days = [start + dt.timedelta(days=i) for i in range((end - start).days + 1) if (start + dt.timedelta(days=i)).weekday() < 5]
    rep = {"week_end": end.isoformat(), "days": []}
    with make_session_factory(get_settings())() as s:
        for d in days:
            t0, t1 = dt.datetime.combine(d, dt.time(9, 30)), dt.datetime.combine(d, dt.time(16, 20))
            rows = s.execute(select(SdLevel).where(SdLevel.symbol == "SPX", SdLevel.ts >= t0, SdLevel.ts < t1,
                                                   SdLevel.book.in_(["pg_orig", "0dte"]))).scalars().all()
            conv = [{"ts": r.ts, "gamma_flip": r.gamma_flip} for r in rows if r.book == "pg_orig"]
            od = [{"ts": r.ts, "gamma_flip": r.gamma_flip} for r in rows if r.book == "0dte"]
            rep["days"].append({"date": d.isoformat(), "convex_late": lateness_summary(d.strftime("%Y%m%d"), out_dir),
                                "backup_vs_convex": compare_rows(conv, od)})
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"weekly_{end:%Y%m%d}.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    lines = [f"MAP health, week to {end:%a %m/%d}"]
    for x in rep["days"]:
        L, B = x["convex_late"], x["backup_vs_convex"]
        late = "no log" if not L["minutes"] else f"{L['late']} min late (worst {L['worst_s']:.0f} s at {L['worst_at']})"
        gap = "no compare" if B["median_gap_pts"] is None else f"backup map gamma zero {B['median_gap_pts']} pts from Convex (median, {B['within_5_pts']}/{B['compared']} within 5)"
        lines.append(f"{x['date'][5:]}: Convex {late}; {gap}")
    rep["text"] = "\n".join(lines)
    if push:
        _push(rep["text"])
    return rep


def nightly(day: str, push: bool = True) -> dict:
    """day = YYYYMMDD: levels to the DB + the lateness line (+ the weekly report on Fridays)."""
    res = {"day": day}
    try:
        res["levels_written"] = write_level_rows(readout_level_rows(day))
    except Exception as e:
        res["levels_error"] = str(e)[:200]
    L = lateness_summary(day)
    res["lateness"] = L
    if L["minutes"]:
        txt = (f"MAP lateness {day[4:6]}/{day[6:]}: {L['late']} of {L['minutes']} minutes over {LATE_S:.0f} s late; "
               f"worst {L['worst_s']:.0f} s at {L['worst_at']}")
        res["text"] = txt
        if push:
            _push(txt)
    d = dt.datetime.strptime(day, "%Y%m%d").date()
    if d.weekday() == 4:
        try:
            res["weekly"] = weekly(d, push=push)
        except Exception as e:
            res["weekly_error"] = str(e)[:200]
    return res


def _push(text: str) -> None:
    try:
        from trading_intel.clients.telegram import TelegramClient
        from trading_intel.config import get_settings
        TelegramClient(get_settings()).send_message(text)
    except Exception as e:
        print("telegram skipped:", e, flush=True)


def main(argv=None):
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--week")
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args(argv)
    if a.week:
        print(json.dumps(weekly(dt.date.fromisoformat(a.week), push=not a.no_push), indent=1, default=str))
    elif a.day:
        print(json.dumps(nightly(a.day.replace("-", ""), push=not a.no_push), indent=1, default=str))


if __name__ == "__main__":
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    os.environ.setdefault("PYTHONUTF8", "1")
    main()
