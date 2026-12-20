"""vanna_regime_view.py - 2026-12-20, Claude for Mithil. Loader + page data for the cockpit Vanna tab.

Reads ONLY stored tables (the "show from store" half of Mithil's rule, 12/20 05:12):
  sd_levels    book 'am835' (one row per session, the 08:35 book)  -> the "Each morning" view, since 7/28
               book 'all' (vanna_regime columns, every minute)      -> the "Through the day" view, last 30 sessions
               book '0dte' vanna_zero / gamma_flip / em               -> the 0DTE levels and the gap panel
  equity_bars  SPX daily close (price of the morning view)
  tas_crowd_minute  SPX + SPXW tape, buy and sell premium per minute (every print, crowd + whale buckets; from
               11/16) -> signed premium per session (09:30-16:00) and per 5 minutes
Numbers are written by trading_intel/greeks/vanna_regime.py (via sd_live.py and scheduler/jobs/vanna_regime_am.py).
The "all three at a bottom" marks are vanna_regime.bottom_marks (a first look, not a tested signal; rule 4).

write_page() -> vanna.json + vanna.html (copied from scripts/cvxmap/vanna_page.html) in the cockpit data folder.
Called by vanna_regime_am (08:35 step) and by sd_live every 5 minutes.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.greeks import vanna_regime as VR

ROOT = Path(__file__).resolve().parents[2]
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "vanna_page.html"
SYMBOL = "SPX"
INTRADAY_SESSIONS = 30
STEP_MIN = 5
PAGE_NAME, DATA_NAME = "vanna.html", "vanna.json"


def out_dir() -> Path:
    return Path(os.environ.get("DASH_DIR") or (ROOT / "scripts" / "cvxmap" / "data"))


def _num(x):  # noqa: ANN001, ANN202
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, 6) if v == v else None


def _ts(x) -> datetime:  # noqa: ANN001
    return x if isinstance(x, datetime) else datetime.fromisoformat(str(x)[:19])


def _cols_sql() -> str:
    return ", ".join(VR.COLS)


def morning_rows(session: Session) -> list[dict]:
    q = text(f"SELECT ts, spot, note, {_cols_sql()} FROM sd_levels WHERE symbol = :s AND book = :b ORDER BY ts")  # noqa: S608
    out = []
    for r in session.execute(q, {"s": SYMBOL, "b": VR.AM_BOOK}):
        m = r._mapping
        o = {"t": _ts(m["ts"]).date().isoformat(), "spot": _num(m["spot"]), "note": m["note"]}
        o.update({c: _num(m[c]) for c in VR.COLS})
        out.append(o)
    if not out:
        return out
    first = date.fromisoformat(out[0]["t"])
    closes = {(_ts(d).date() if not isinstance(d, date) else d).isoformat(): _num(c) for d, c in session.execute(
        text("SELECT date, close FROM equity_bars WHERE symbol = :s AND date >= :a"), {"s": SYMBOL, "a": first})}
    prem = session_premium(session, first)
    for o, mk in zip(out, VR.bottom_marks(out)):
        o["price"] = closes.get(o["t"])
        o["bottom"] = mk["bottom"]
        o["shares"] = mk["shares"]
        p = prem.get(o["t"])
        o["prem_bought"], o["prem_sold"] = (p if p else (None, None))
        o["prem_signed"] = None if not p else round(p[0] - p[1], 2)
    return out


def session_premium(session: Session, since: date) -> dict[str, tuple[float, float]]:
    """{day: (bought $M, sold $M)} over 09:30-16:00 from tas_crowd_minute (SPX + SPXW, every print)."""
    q = text("SELECT trade_date, minute, sum(buy_premium), sum(sell_premium) FROM tas_crowd_minute "
             "WHERE root IN ('SPX', 'SPXW') AND trade_date >= :a GROUP BY trade_date, minute")
    out: dict[str, list[float]] = {}
    for d, mn, b, s in session.execute(q, {"a": since}):
        t = _ts(mn).time()
        if not (time(9, 30) <= t < time(16, 0)):
            continue
        k = (d if isinstance(d, date) else _ts(d).date()).isoformat()
        acc = out.setdefault(k, [0.0, 0.0])
        acc[0] += float(b or 0) / 1e6
        acc[1] += float(s or 0) / 1e6
    return {k: (round(v[0], 2), round(v[1], 2)) for k, v in out.items()}


def _sessions_back(last: date, n: int) -> date:
    from trading_intel.timeutils import is_trading_session

    d, k = last, 1
    while k < n:
        d -= timedelta(days=1)
        if is_trading_session(d):
            k += 1
    return d


def intraday_rows(session: Session, n_sessions: int = INTRADAY_SESSIONS) -> list[dict]:
    last = session.execute(text("SELECT max(ts) FROM sd_levels WHERE symbol = :s AND book = :b "
                                "AND vex_all_bn IS NOT NULL"), {"s": SYMBOL, "b": VR.LIVE_BOOK}).scalar()
    if not last:
        return []
    since = datetime.combine(_sessions_back(_ts(last).date(), n_sessions), time(0))
    q = text(f"SELECT ts, spot, {_cols_sql()} FROM sd_levels WHERE symbol = :s AND book = :b AND ts >= :a "  # noqa: S608
             "AND vex_all_bn IS NOT NULL ORDER BY ts")
    rows = []
    for r in session.execute(q, {"s": SYMBOL, "b": VR.LIVE_BOOK, "a": since}):
        m = r._mapping
        t = _ts(m["ts"])
        if t.minute % STEP_MIN or not (time(9, 30) <= t.time() <= time(16, 0)):
            continue
        o = {"t": t.strftime("%Y-%m-%dT%H:%M"), "spot": _num(m["spot"])}
        o.update({c: _num(m[c]) for c in VR.COLS})
        rows.append(o)
    lv = {}
    for t, vz, gf, em in session.execute(text(
            "SELECT ts, vanna_zero, gamma_flip, em FROM sd_levels WHERE symbol = :s AND book = '0dte' AND ts >= :a"),
            {"s": SYMBOL, "a": since}):
        lv[_ts(t).strftime("%Y-%m-%dT%H:%M")] = (_num(vz), _num(gf), _num(em))
    prem = five_min_premium(session, since.date())
    for o in rows:
        vz, gf, em = lv.get(o["t"], (None, None, None))
        o["price"] = o["spot"]
        o["vzero"], o["gflip"] = vz, gf
        o["vz_gap_em"] = round((o["spot"] - vz) / em, 3) if (vz and em and o["spot"]) else None
        p = prem.get(o["t"])
        o["prem_bought"], o["prem_sold"] = (p if p else (None, None))
        o["prem_signed"] = None if not p else round(p[0] - p[1], 2)
    return rows


def five_min_premium(session: Session, since: date) -> dict[str, tuple[float, float]]:
    """{'YYYY-MM-DDTHH:MM': (bought $M, sold $M)} for the 5 minutes ENDING at that stamp (SPX + SPXW, RTH)."""
    q = text("SELECT minute, sum(buy_premium), sum(sell_premium) FROM tas_crowd_minute "
             "WHERE root IN ('SPX', 'SPXW') AND trade_date >= :a GROUP BY minute")
    out: dict[str, list[float]] = {}
    for mn, b, s in session.execute(q, {"a": since}):
        t = _ts(mn)
        if not (time(9, 30) <= t.time() < time(16, 0)):
            continue
        end = t.replace(second=0, microsecond=0) + timedelta(minutes=STEP_MIN - t.minute % STEP_MIN)
        acc = out.setdefault(end.strftime("%Y-%m-%dT%H:%M"), [0.0, 0.0])
        acc[0] += float(b or 0) / 1e6
        acc[1] += float(s or 0) / 1e6
    return {k: (round(v[0], 2), round(v[1], 2)) for k, v in out.items()}


def load(session: Session) -> dict:
    from trading_intel.timeutils import eastern_now

    return {"symbol": SYMBOL, "built": eastern_now().strftime("%Y-%m-%d %H:%M"),
            "bottom_rule": {"lines": list(VR.BOTTOM_LINES), "window": VR.BOTTOM_WINDOW, "share": VR.BOTTOM_SHARE},
            "daily": morning_rows(session), "intraday": intraday_rows(session)}


def write_page(session: Session, where: Path | None = None) -> Path:
    d = where or out_dir()
    d.mkdir(parents=True, exist_ok=True)
    data = load(session)
    tmp = d / (DATA_NAME + ".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":"), default=str), encoding="utf-8")
    os.replace(tmp, d / DATA_NAME)
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, d / PAGE_NAME)
    return d / DATA_NAME
