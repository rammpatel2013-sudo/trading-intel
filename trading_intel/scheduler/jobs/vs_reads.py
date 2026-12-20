"""vs_reads job (created 2026-12-03, X-harvest R5 / R6 / R7 / R8) - chained after pos_book in its morning DSM task.

1. hedge split (R6 + R5): the newest two position-book sessions -> dealers' ES bought / sold, split into price / vol
   (same-strike IV change) / time / new trades -> appended to reports/vs_reads/hedge_split.json (one row per day).
2. levels (R8): test / balance / fishbone / red flag for the next session from the 0DTE + 1DTE signed book ->
   reports/vs_reads/levels_YYYYMMDD.json; yesterday's levels scored on its SPX minute path (first touch: held /
   broke / untouched) -> reports/vs_reads/levels_score.json.
3. VIX expiry ladder (R7): next VIX settlement, ITM by settle level -> reports/vs_reads/vix_expiry.json.
4. (2026-12-07, X-harvest 12/06 plan 1.4 / 2.5-2.8) book read: signed all-expiry gamma curve + flip (scored vs
   VolSignals), biggest line share, gamma at named levels, Fed-day card -> reports/vs_reads/book_read_YYYYMMDD.json,
   flip_score.json; calm-v0 scored for finished sessions -> calm_score.json. The test cockpit's "Book read" card reads
   the same numbers from scripts/cvxmap/data/test/book_reads.json (written here; scripts/ is bind-mounted on the NAS).
5. (2026-12-11) positions by strike: positions/strike_view.py -> scripts/cvxmap/data/test/pos_strikes*.json + the page
   test/positions.html (VS3D-style bars: signed, unsigned grey, Blend; traded / stored / signed lots per contract).
6. (2026-12-19) vanna score: dealer vanna (ES per +1 vol pt, closing IVs) on the naive / signed / mixed books vs every
   VolSignals vanna figure in positions/labels.VS_VANNA_ES -> reports/vs_reads/vanna_score.json (sign right, size x,
   the scale that would match VS now) + the newest session's read. VolSignals is the truth for now (Mithil 12/19).

Background scoring only: no cockpit card until the scores earn it (build-queue rule). Descriptor only (rule 4).
Manual: ``python -m trading_intel.scheduler.jobs.vs_reads [--day YYYY-MM-DD] [--backfill N] [--positions N]``
DSM: append ``; bash .../run_job.sh vs_reads`` to the task that runs pos_book (no new task).
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import date, timedelta
from pathlib import Path

import structlog
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.positions import vs_reads as V
from trading_intel.timeutils import eastern_today, is_trading_session

log = structlog.get_logger(__name__)
OUT_DIR = Path(__file__).resolve().parents[3] / "reports" / "vs_reads"
CVX_DATA = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"


def _load(p: Path, default):  # noqa: ANN001, ANN202
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(p: Path, obj) -> None:  # noqa: ANN001
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=1, default=str), encoding="utf-8", newline="\n")


def score_previous(session: Session, out_dir: Path, upto: date) -> list[dict]:
    """Score every saved levels file whose session has finished and is not scored yet."""
    from trading_intel.market.minute_filter import clean_path
    from trading_intel.scheduler.jobs.map_grade import _minute_path

    sc = _load(out_dir / "levels_score.json", {"days": {}})
    done = []
    for f in sorted(out_dir.glob("levels_2*.json")):
        lv = _load(f, None)
        if not lv or not lv.get("found"):
            continue
        d = date.fromisoformat(lv["for_session"])
        if d >= upto or d.isoformat() in sc["days"]:
            continue
        path, _src = _minute_path(session, "SPX", d, Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data")
        if len(path) < 300:
            continue
        try:
            path = clean_path(path)
        except Exception:  # noqa: BLE001 - raw path is still usable
            pass
        res = V.score_levels(lv, path)
        sc["days"][d.isoformat()] = res
        done.append({"day": d.isoformat(), "n": len(res)})
    tally: dict[str, dict[str, int]] = {}
    for res in sc["days"].values():
        for r in res:
            t = tally.setdefault(r["kind"], {"held": 0, "broke": 0, "no read": 0, "untouched": 0})
            t[r["result"]] = t.get(r["result"], 0) + 1
    sc["tally"] = tally
    _save(out_dir / "levels_score.json", sc)
    return done


def run(session: Session, settings: Settings | None = None, *, day: date | None = None,
        out_dir: Path | None = None) -> dict:
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="vs_reads")
    day = day or eastern_today()
    out = out_dir or OUT_DIR
    res: dict = {"day": day.isoformat()}
    try:
        hs = V.hedge_split(session, day)
        hist = _load(out / "hedge_split.json", {"rows": []})
        if hs.get("found"):
            hist["rows"] = [r for r in hist["rows"] if r.get("to") != hs["to"]] + [hs]
            hist["rows"].sort(key=lambda r: r["to"])
            _save(out / "hedge_split.json", hist)
        res["hedge_split"] = {k: hs.get(k) for k in ("found", "to", "total", "price", "vol", "time", "new_trades", "why")}
    except Exception as exc:  # noqa: BLE001 - one part must not stop the others
        session.rollback()
        res["hedge_split"] = {"error": str(exc)[:200]}
    try:
        lv = V.test_balance(session, day)
        if lv.get("found"):
            _save(out / f"levels_{lv['for_session'].replace('-', '')}.json", lv)
        res["levels"] = {k: lv.get(k) for k in ("found", "for_session", "tests", "balance", "fishbone", "red_flag")}
        res["scored"] = score_previous(session, out, day)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        res["levels"] = {"error": str(exc)[:200]}
    try:
        vx = V.vix_expiry(session, day)
        _save(out / "vix_expiry.json", vx)
        res["vix_expiry"] = {k: vx.get(k) for k in ("found", "expiration", "sessions_to_settle", "card_day")} | {
            "flagged": len(vx.get("flagged") or [])}
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        res["vix_expiry"] = {"error": str(exc)[:200]}
    try:
        res["book_read"] = book_read_step(session, out, day, None if out_dir is None else out / "cvx_data")
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        res["book_read"] = {"error": str(exc)[:200]}
    try:
        from trading_intel.positions import vanna_book as VB

        newest = V.pos_dates(session, day, 1)
        vs = VB.score(session, newest[0] if newest else None)
        _save(out / "vanna_score.json", vs)
        res["vanna_score"] = {"summary": vs["summary"], "scale_in_use": vs["scale_in_use"], "scale_now": vs["scale_now"]}
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        res["vanna_score"] = {"error": str(exc)[:200]}
    try:
        res["positions"] = positions_step(session, day, None if out_dir is None else out / "cvx_data")
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        res["positions"] = {"error": str(exc)[:200]}
    bound.info("vs_reads.done", **{k: str(v)[:200] for k, v in res.items()})
    return res


PAGE_SRC = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "test_cockpit" / "positions_page.html"


def positions_step(session: Session, day: date, data_dir: Path | None = None) -> dict:
    """Positions-by-strike feed + page for the newest book session (display only)."""
    from trading_intel.positions import strike_view as SV

    return SV.write(session, day, data_dir or CVX_DATA, PAGE_SRC)


def book_read_step(session: Session, out: Path, day: date, data_dir: Path | None = None) -> dict:
    """Book read + flip score + calm-v0 scores; one page feed for the test cockpit card."""
    from trading_intel.positions import book_read as BR

    data_dir = data_dir or CVX_DATA
    br = BR.book_read(session, day)
    if br.get("found"):
        _save(out / f"book_read_{br['book_date'].replace('-', '')}.json", br)
        fs = _load(out / "flip_score.json", {"days": {}})
        fs["days"][br["book_date"]] = {"flip": br["flip"], "vs": br["flip_vs"], "gap": br["flip_vs_gap"],
                                       "spot": br["spot"], "gamma_at_spot_bn": br["gamma_at_spot_bn"]}
        gaps = [abs(v["gap"]) for v in fs["days"].values() if v.get("gap") is not None]
        fs["vs_checks"] = {"n": len(gaps), "within_10": sum(1 for g in gaps if g <= 10)}
        _save(out / "flip_score.json", fs)
    cs = _load(out / "calm_score.json", {"rule": BR.CALM_RULE, "days": {}})
    k = day - timedelta(days=1)
    for _ in range(10):  # score the last finished sessions not scored yet
        if is_trading_session(k) and k.isoformat() not in cs["days"]:
            r = BR.calm_for_day(session, k, data_dir)
            if r.get("result") not in ("no minute log", "short minute log"):
                cs["days"][k.isoformat()] = r
        k -= timedelta(days=1)
    fired = [v for v in cs["days"].values() if v.get("fired")]
    cs["tally"] = {"fired": len(fired), "calm": sum(1 for v in fired if v.get("result") == "calm"),
                   "baseline_calm": sum(1 for v in cs["days"].values() if not v.get("fired") and v.get("result") == "calm"),
                   "baseline_days": sum(1 for v in cs["days"].values() if not v.get("fired"))}
    _save(out / "calm_score.json", cs)
    feed = {"made": day.isoformat(), "read": br, "calm": {"rule": BR.CALM_RULE, "min_bn": BR.CALM_MIN_USD / 1e9,
                                                          "tally": cs["tally"]}}
    try:
        _save(data_dir / "test" / "book_reads.json", feed)
    except OSError:
        pass
    return {"found": br.get("found"), "flip": br.get("flip"), "flip_vs_gap": br.get("flip_vs_gap"),
            "line": (br.get("line") or {}).get("contract"), "calm_tally": cs["tally"]}


def backfill(session: Session, n: int, *, out_dir: Path | None = None) -> list[dict]:
    """Hedge split + levels for the last ``n`` sessions (oldest first); scores follow on each run."""
    days, d = [], eastern_today()
    while len(days) < n:
        if is_trading_session(d):
            days.append(d)
        d -= timedelta(days=1)
    return [run(session, day=x, out_dir=out_dir) for x in sorted(days)]


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description="VS-style reads on the signed position book (hedge split, levels, VIX expiry)")
    ap.add_argument("--day")
    ap.add_argument("--backfill", type=int, default=0)
    ap.add_argument("--positions", type=int, default=0, help="only write the positions-by-strike feed, last N sessions")
    a = ap.parse_args()
    s = get_settings()
    with make_session_factory(s)() as session:
        if a.positions:
            from sqlalchemy import text

            days = [r[0] for r in session.execute(text(
                "SELECT DISTINCT date FROM pos_book_daily ORDER BY 1 DESC LIMIT :n"), {"n": a.positions})]
            for d in sorted(days):
                d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
                print(positions_step(session, d))
        elif a.backfill:
            for r in backfill(session, a.backfill):
                print(r)
        else:
            print(run(session, s, day=date.fromisoformat(a.day) if a.day else None))


if __name__ == "__main__":
    main()
