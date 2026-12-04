"""volpace.py - created 2026-12-04. Live "how busy is today?" banner feed for the cockpit (both pages).

Mithil 12/04: the live volume alert goes on the cockpit as a banner, not Telegram - "base on volume traded u can
project volume and calculate %, include spx as thats the highest one, u also have es".

Every 5 minutes in the session (called from sides_feed.py's minute loop; no new container, no new DSM task):
  SPX  contracts our tape caught since 09:30 (tas_prints, SPX + SPXW, the same $5k floor every day)
       / the share of a normal day that has usually traded by this clock time (median over the last 20 full
       sessions, holes and half days left out)  = projected full day;  % = projected / median full day.
  ES   front two quarterly ES futures, Schwab totalVolume (1 quote call per tick, 0 Convex calls); RTH volume =
       now - the 09:30 reading. Same math on its own history (data/volpace_es_hist.json, 5-minute steps); until
       5 full sessions are banked it shows "building history" (shape borrowed from SPX, no % yet).
  Tape capture: no SPX print for 10+ minutes after 09:40 = "Tape capture stopped" (red).
Colours: green >= 80% of normal, amber 50-80%, red < 50%. Labels: BUSY DAY >= 150, NORMAL 80-150, QUIET 50-80,
LIGHT DAY < 50. Before 10:00 the read carries "early" (the first half hour is a shaky base for a projection).
Writes data/volpace.json (the cockpit reads it once a minute). Display only - no signal (rule 4).
    python scripts/cvxmap/volpace.py --once      one tick now (prints the JSON)
"""
from __future__ import annotations

import json
import os
import statistics
import sys
from datetime import date, datetime
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DASH_DIR") or os.path.join(HERE, "data")
OUT = "volpace.json"
ES_HIST = "volpace_es_hist.json"
STATE = "volpace_state.json"
MINUTES = 390            # 09:30 -> 16:00
SLOT = 5                 # ES history step (minutes)
LOOKBACK = 20            # sessions in "normal"
MIN_DAYS_SPX, MIN_DAYS_ES = 3, 5
GAP_STOP = 10            # minutes without an SPX print = capture stopped
GREEN, AMBER, BUSY = 80.0, 50.0, 150.0
MIN_SHARE = 0.02         # don't project from less than 2% of a normal day

SPX_DAYS_SQL = (
    "SELECT date FROM tape_coverage_daily WHERE root = 'SPX*' AND date < :d AND status <> 'hole' AND prints > 0 "
    "ORDER BY date DESC LIMIT :n"
)
# Old rows (trade_date <= 2026-11-19) carry ts in UTC, newer ones naive Eastern (tas-flow-pipeline note, 11/22).
ET_TS = ("CASE WHEN ts > captured_at + interval '2 hours' "
         "THEN (ts AT TIME ZONE 'UTC') AT TIME ZONE 'America/New_York' ELSE ts END")
SPX_CURVE_SQL = (
    "SELECT trade_date, (extract(hour from et) * 60 + extract(minute from et))::int - 570 AS m, sum(size) "
    f"FROM (SELECT trade_date, size, {ET_TS} AS et FROM tas_prints "
    "      WHERE root IN ('SPX', 'SPXW') AND trade_date IN :days) x "
    "WHERE et::time >= '09:30' AND et::time < '16:00' GROUP BY 1, 2"
)
SPX_TODAY_SQL = (
    "SELECT coalesce(sum(size), 0), max(ts) FROM tas_prints WHERE root IN ('SPX', 'SPXW') AND trade_date = :d "
    "AND ts >= :t0 AND ts < :t1"
)


# ---------- pure maths (tests/cvxmap/test_volpace.py) ----------
def cumulative(per_minute: dict[int, float], n: int = MINUTES) -> list[float]:
    """{minute after 09:30: contracts} -> running total at the END of each minute 0..n-1."""
    out, run = [], 0.0
    for m in range(n):
        run += float(per_minute.get(m, 0.0))
        out.append(run)
    return out


def share_curve(days: list[list[float]]) -> list[float]:
    """Cumulative series per day -> median share of the day done at each step (0..1, ends at 1)."""
    good = [d for d in days if d and d[-1] > 0]
    if not good:
        return []
    return [statistics.median(d[i] / d[-1] for d in good) for i in range(len(good[0]))]


def project(so_far: float, share: float | None) -> float | None:
    return so_far / share if share and share >= MIN_SHARE else None


def pct_of(x: float | None, normal: float | None) -> float | None:
    return x / normal * 100.0 if x is not None and normal else None


def level(pct: float | None) -> str:
    if pct is None:
        return "n"
    return "g" if pct >= GREEN else ("a" if pct >= AMBER else "r")


def label(pct: float | None) -> str:
    if pct is None:
        return "NO READ YET"
    if pct >= BUSY:
        return "BUSY DAY"
    return "NORMAL" if pct >= GREEN else ("QUIET" if pct >= AMBER else "LIGHT DAY")


def read(so_far: float, step: int, curve: list[float], normal: float | None,
         close_step: int | None = None) -> dict[str, Any]:
    """One instrument's read at curve index `step` (the step that has just finished). close_step = the curve index
    of an early close: the projection then stops there (a 13:00 half day is judged as a short day vs a full one)."""
    share = curve[min(step, len(curve) - 1)] if curve and step >= 0 else None
    proj = project(so_far, share)
    if proj is not None and close_step is not None and curve:
        proj *= curve[min(close_step, len(curve) - 1)]
    pct = pct_of(proj, normal)
    return {"so_far": round(so_far), "share": None if share is None else round(share, 4),
            "proj": None if proj is None else round(proj), "normal": None if normal is None else round(normal),
            "pct": None if pct is None else round(pct, 1), "level": level(pct)}


def es_slots(hist: dict[str, list[float | None]], today: str) -> tuple[list[float], float | None, int]:
    """ES history -> (share curve per 5-min slot, median full RTH day, number of full days used)."""
    full = []
    for d, v in sorted(hist.items()):
        if d == today or len(v) <= MINUTES // SLOT or not v[-1]:
            continue                       # today, a half day or a day without its close reading
        run, filled = 0.0, []
        for x in v:                        # a missed 5-minute tick keeps the last reading
            run = float(x) if x is not None else run
            filled.append(run)
        full.append(filled)
    full = full[-LOOKBACK:]
    if len(full) < MIN_DAYS_ES:
        return [], None, len(full)
    return share_curve(full), statistics.median(v[-1] for v in full), len(full)


# ---------- I/O ----------
def _load(name: str, default: Any) -> Any:  # noqa: ANN401
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _save(name: str, obj: Any) -> None:  # noqa: ANN401
    os.makedirs(DATA, exist_ok=True)
    fp = os.path.join(DATA, name)
    with open(fp + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(fp + ".tmp", fp)


_CURVE: dict[str, Any] = {}


def spx_normal(engine: Any, day: date) -> tuple[list[float], float | None, int]:  # noqa: ANN401
    """Per-minute share curve + median full RTH day from the last 20 full sessions; cached for the day."""
    if _CURVE.get("day") == day:
        return _CURVE["curve"], _CURVE["normal"], _CURVE["n"]
    from sqlalchemy import bindparam, text

    sys.path.insert(0, HERE)
    from market_cal import EARLY_CLOSE

    with engine.connect() as c:
        days = [r[0] for r in c.execute(text(SPX_DAYS_SQL), {"d": day, "n": LOOKBACK + 3})]
        days = [d for d in days if d not in EARLY_CLOSE][:LOOKBACK]
        per: dict[date, dict[int, float]] = {}
        if days:
            q = text(SPX_CURVE_SQL).bindparams(bindparam("days", expanding=True))
            for d, m, v in c.execute(q, {"days": days}):
                per.setdefault(d, {})[int(m)] = float(v or 0)
    series = [cumulative(per[d]) for d in sorted(per)]
    curve = share_curve(series) if len(series) >= MIN_DAYS_SPX else []
    normal = statistics.median(s[-1] for s in series) if len(series) >= MIN_DAYS_SPX else None
    _CURVE.update(day=day, curve=curve, normal=normal, n=len(series))
    return curve, normal, len(series)


def es_volume(today: date) -> float | None:
    """Total volume of the front two quarterly ES futures (Schwab), or None."""
    try:
        from trading_intel.clients.schwab_fop import get_rows
        from trading_intel.market.es_options import future_symbols

        syms = [s for s, _ in future_symbols(today, 2)]
        rows, ok = get_rows(syms, timeout=8.0)
        vols = [r["vol"] for r in rows.values() if r.get("vol") is not None]
        return float(sum(vols)) if ok and vols else None
    except Exception:  # noqa: BLE001 - a missing ES read only greys the ES half of the banner
        return None


def tick(engine: Any, now: datetime, es_reader: Any = es_volume) -> dict[str, Any]:  # noqa: ANN401
    """One read: SPX + ES pace -> data/volpace.json. Safe to call any minute of the session."""
    sys.path.insert(0, HERE)
    from market_cal import session_close

    day, dk = now.date(), now.date().isoformat()
    ch, cm = session_close(day)
    t0 = now.replace(hour=9, minute=30, second=0, microsecond=0)
    t1 = now.replace(hour=ch, minute=cm, second=0, microsecond=0)
    mins = int((min(now, t1) - t0).total_seconds() // 60)          # whole minutes since 09:30
    step = max(0, min(mins, MINUTES) - 1)
    from sqlalchemy import text

    with engine.connect() as c:
        tot, last = c.execute(text(SPX_TODAY_SQL), {"d": day, "t0": t0, "t1": min(now, t1)}).one()
    curve, normal, n = spx_normal(engine, day)
    half = (ch, cm) != (16, 0)
    close_min = (ch * 60 + cm) - 570
    spx = read(float(tot or 0), step, curve, normal, close_min - 1 if half else None) | {"n_days": n}
    last_et = last if isinstance(last, datetime) else (datetime.fromisoformat(last) if last else None)
    gap = int((min(now, t1) - last_et).total_seconds() // 60) if last_et else mins
    stopped = now >= t0.replace(minute=40) and now < t1 and gap >= GAP_STOP

    st = _load(STATE, {})
    if st.get("day") != dk:
        st = {"day": dk, "es_base": None, "trail": []}
    es_now = es_reader(day)
    if st["es_base"] is None and es_now is not None and mins <= SLOT:   # the 09:30 reading (first 5 minutes only)
        st["es_base"] = es_now
    hist = _load(ES_HIST, {})
    es: dict[str, Any]
    if es_now is None:
        es = {"level": "n", "note": "no ES quote (Schwab login?)"}
    elif st["es_base"] is None:
        es = {"level": "n", "note": "ES started after 09:35 - back tomorrow"}
    else:
        rth = max(0.0, es_now - st["es_base"])
        row = hist.setdefault(dk, [None] * (MINUTES // SLOT + 1))
        row[min(mins // SLOT, MINUTES // SLOT)] = rth
        for k in sorted(hist)[:-30]:
            hist.pop(k)
        _save(ES_HIST, hist)
        ecurve, enormal, en = es_slots(hist, dk)
        if ecurve:
            es = read(rth, min(mins // SLOT, len(ecurve) - 1), ecurve, enormal,
                      close_min // SLOT if half else None) | {"n_days": en}
        else:
            es = read(rth, step, curve, None) | {"n_days": en, "note": f"ES building history {en}/{MIN_DAYS_ES}"}
    st["trail"] = ([x for x in st["trail"] if x[0] != now.strftime("%H:%M")]
                   + [[now.strftime("%H:%M"), spx.get("pct"), es.get("pct")]])[-90:]
    _save(STATE, st)
    main_pct = spx.get("pct") if spx.get("pct") is not None else es.get("pct")
    out = {"day": dk, "asof": now.strftime("%H:%M"), "early": now < t0.replace(hour=10, minute=0),
           "closed": now >= t1, "half_day": f"{ch}:{cm:02d}" if half else None,
           "spx": spx, "es": es, "label": "TAPE CAPTURE STOPPED" if stopped else label(main_pct),
           "level": "r" if stopped else level(main_pct),
           "capture": {"last": last_et.strftime("%H:%M") if last_et else None, "gap_min": gap, "stopped": stopped},
           "trail": st["trail"]}
    _save(OUT, out)
    return out


def due(now: datetime, last_tick: str | None) -> bool:
    """Tick every 5 minutes from 09:30 to the close, plus one final read right after the close."""
    sys.path.insert(0, HERE)
    from market_cal import session_close

    ch, cm = session_close(now.date())
    hm = (now.hour, now.minute)
    if hm < (9, 30) or hm > (ch, cm + 4):
        return False
    key = now.strftime("%Y-%m-%d %H:%M")
    return key != last_tick and (now.minute % SLOT == 0 or hm >= (ch, cm))


def main() -> None:
    from sides_feed import get_engine, now_et

    print(json.dumps(tick(get_engine(), now_et()), indent=1))


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    main()
