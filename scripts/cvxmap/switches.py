"""switches.py - created 2026-12-04. Three intraday switches for the cockpit top bar (both cockpits).

Mithil 12/04 ("Build all"): the morning lean (trading_intel/flows/flow_lean.py, on the Risk page and in the daily
brief) only holds while the tape stays calm. Three live switches say whether it still holds:
  1 Range        SPX true range so far today vs the prior close: (max(high, prev) - min(low, prev)) / prev.
                 green < 0.75%, amber 0.75-1%, red >= 1% (vol-control funds de-risk on wide days, up OR down).
  2 VIX9D / VIX  live, from the VIX tab's quote feed (live.json VIXR.idx). amber >= 1.00, red >= 1.05.
  3 Wing speed   Cem Karsan's tail tell (Options Insight, 12/04): the cheapest crash puts reprice fast hours to a day
                 before a tail move, most of all into a weekend. Here: the SPX put ~3% under the forward in the expiry
                 3-7 calendar days out (nearest 5), its IV minus that expiry's ATM IV = "wing premium" (vol points).
                 Speed = change of the wing premium over the last 30 minutes. Scored vs the 30-minute changes of
                 the last 20 sessions (z, robust: median / MAD) once 3 sessions are banked; before that fixed lines
                 (amber +1.5 pts, red +3 pts). z: amber >= 1, red >= 2. Only a RISE counts (tails getting bid).
Band: worst of the three -> CALM (all green) / WATCH (any amber) / STRESS (any red), plus the morning lean headline.

Feed: wide_feed.py already reads every collector pull (raw_YYYYMMDD.ndjson.gz, SPX 26 expiries at +-4.2%, every
minute - ZERO extra Convex calls). For SPX it hands each minute to Tracker.observe(); every 5 minutes (live mode
only) write() makes data/switches_live.json; after 16:00 bank() adds the day's 30-minute changes to
data/switches_hist.json (last 30 sessions). Prior close + the lean come from data/flowtab.json (risk_page, 18:50).
Display only - not a signal (rule 4).
    python scripts/cvxmap/switches.py --backfill 20     bank the last 20 stored raw days (history for the z-score)
    python scripts/cvxmap/switches.py --show            print today's switches_live.json
"""
from __future__ import annotations

import datetime
import json
import os
import statistics
import sys
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DASH_DIR") or os.path.join(HERE, "data")
OUT, HIST = "switches_live.json", "switches_hist.json"
WING_OTM, WING_BAND = 0.03, (0.02, 0.045)
DTE_LO, DTE_HI, DTE_AIM = 3, 7, 5
SLOT, WIN = 5, 30                       # minutes
RANGE_AMBER, RANGE_RED = 0.75, 1.0      # % true range
R9D_AMBER, R9D_RED = 1.00, 1.05
Z_AMBER, Z_RED = 1.0, 2.0
PTS_AMBER, PTS_RED = 1.5, 3.0           # vol points / 30 min before 3 sessions of history
MIN_DAYS, KEEP_DAYS, LOOKBACK = 3, 30, 20
LABEL = {"g": "CALM", "a": "WATCH", "r": "STRESS", "n": "NO READ"}


# ---------------------------------------------------------------- pure maths (tests/cvxmap/test_switches.py)
def _iv(x: Any) -> float | None:  # noqa: ANN401
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if 0.01 < v < 5.0 else None


def _mid(o: dict) -> float | None:
    b, a = o.get("bid_price"), o.get("ask_price")
    try:
        b, a = float(b), float(a)
    except (TypeError, ValueError):
        return None
    return (a + b) / 2.0 if a > 0 and a >= b >= 0 else None


def pick_wing(books: list, spot: float) -> dict | None:
    """books = wide_feed.expiry_books() rows (grp, dte, T, sigma, bk, expiry, forward, t_cal); bk = {strike: (c, p)}.
    -> the put ~3% under the forward in the expiry 3-7 days out (closest to 5): IV, ATM IV, wing premium, mid."""
    cands = [b for b in books if DTE_LO <= b[1] <= DTE_HI and b[3]]
    if not cands or not spot:
        return None
    _g, dte, _t, sigma, bk, ed, fwd, _tc = min(cands, key=lambda b: (abs(b[1] - DTE_AIM), b[1]))
    f = fwd or spot
    lo, hi = f * (1 - WING_BAND[1]), f * (1 - WING_BAND[0])
    best = None
    for k, (_c, p) in bk.items():
        if not lo <= k <= hi:
            continue
        iv, m = _iv(p.get("volatility")), _mid(p)
        if iv is None or not m:
            continue
        d = abs(k - f * (1 - WING_OTM))
        if best is None or d < best[0]:
            best = (d, k, iv, m)
    if best is None:
        return None
    _d, k, iv, m = best
    return {"e": ed, "dte": dte, "k": k, "iv": round(iv, 5), "atm": round(sigma, 5),
            "prem": round((iv - sigma) * 100.0, 3), "mid": round(m, 3), "otm": round(1 - k / f, 4)}


def level(v: float | None, amber: float, red: float) -> str:
    if v is None:
        return "n"
    return "r" if v >= red else ("a" if v >= amber else "g")


def range_read(spots: list[float], prev: float | None) -> dict:
    if not spots:
        return {"pct": None, "level": "n"}
    hi, lo = max(spots), min(spots)
    if prev:
        pct = (max(hi, prev) - min(lo, prev)) / prev * 100.0
        move = (spots[-1] / prev - 1) * 100.0
    else:
        pct, move = (hi - lo) / spots[0] * 100.0, None
    return {"pct": round(pct, 2), "hi": round(hi, 2), "lo": round(lo, 2), "prev": prev,
            "move": None if move is None else round(move, 2), "from_prev": bool(prev),
            "level": level(pct, RANGE_AMBER, RANGE_RED)}


def changes(series: list[tuple[int, float]], win: int = WIN, step: int = SLOT) -> list[float]:
    """[(minute of day, wing premium)] -> 30-minute changes sampled on the 5-minute grid (the history unit)."""
    by = dict(series)
    mins = sorted(by)
    if not mins:
        return []
    out = []
    for m in range(mins[0] + win, mins[-1] + 1, step):
        a = next((by[x] for x in range(m - win, m - win + step) if x in by), None)
        b = next((by[x] for x in range(m, m - step, -1) if x in by), None)
        if a is not None and b is not None:
            out.append(round(b - a, 3))
    return out


def robust(hist: dict[str, list[float]], today: str) -> tuple[float, float, int] | None:
    days = [d for d in sorted(hist) if d < today][-LOOKBACK:]
    xs = [x for d in days for x in hist[d]]
    if len(days) < MIN_DAYS or len(xs) < 30:
        return None
    med = statistics.median(xs)
    mad = statistics.median(abs(x - med) for x in xs) * 1.4826
    return med, max(mad, 0.05), len(days)


def wing_read(series: list[tuple[int, float]], hist: dict[str, list[float]], today: str,
              friday: bool) -> dict:
    if not series:
        return {"level": "n", "note": "no wing quote yet"}
    now_m, prem = series[-1]
    past = [p for m, p in series if m <= now_m - WIN]
    chg = round(prem - past[-1], 2) if past else None
    rb = robust(hist, today)
    if chg is None:
        lev, z = "n", None
    elif rb:
        z = round((chg - rb[0]) / rb[1], 2)
        lev = level(z, Z_AMBER, Z_RED)
    else:
        z = None
        lev = level(chg, PTS_AMBER, PTS_RED)
    return {"prem": round(prem, 2), "chg30": chg, "z": z, "level": lev, "hist_days": rb[2] if rb else 0,
            "basis": "z vs last %d sessions" % rb[2] if rb else "fixed lines until %d sessions banked" % MIN_DAYS,
            "friday": friday}


def worst(*levels: str) -> str:
    for x in ("r", "a", "g"):
        if x in levels:
            return x
    return "n"


# ---------------------------------------------------------------- state fed by wide_feed
class Tracker:
    """One per day. observe() every SPX minute; rows = [minute of day, spot, wing dict | None]."""

    def __init__(self, ymd: str) -> None:
        self.ymd = ymd
        self.rows: list[list] = []
        self.last_write: str | None = None
        self.banked = False

    def observe(self, t: str, spot: float, wing: dict | None) -> None:
        m = int(t[:2]) * 60 + int(t[3:5])
        if m < 570:                                       # before 09:30
            return
        row = [m, round(float(spot), 2), wing]
        if self.rows and self.rows[-1][0] == m:
            self.rows[-1] = row
        elif not self.rows or m > self.rows[-1][0]:
            self.rows.append(row)

    def series(self) -> list[tuple[int, float]]:
        return [(r[0], r[2]["prem"]) for r in self.rows if r[2]]

    def payload(self, now: datetime.datetime, prev: float | None, vixr: dict | None, lean: dict | None,
                hist: dict[str, list[float]]) -> dict:
        today = "%s-%s-%s" % (self.ymd[:4], self.ymd[4:6], self.ymd[6:])
        rg = range_read([r[1] for r in self.rows], prev)
        idx = (vixr or {}).get("idx") or {}
        v9, vx = idx.get("VIX9D"), idx.get("VIX")
        r9 = round(v9 / vx, 3) if v9 and vx else None
        r9d = {"v": r9, "vix9d": v9, "vix": vx, "level": level(r9, R9D_AMBER, R9D_RED)}
        wg = wing_read(self.series(), hist, today, now.weekday() == 4)
        last = next((r[2] for r in reversed(self.rows) if r[2]), None)
        if last:
            wg.update({"e": last["e"], "dte": last["dte"], "k": last["k"], "iv": last["iv"], "atm": last["atm"],
                       "mid": last["mid"]})
        lev = worst(rg["level"], r9d["level"], wg["level"])
        trail = []
        for r in self.rows:
            if r[0] % SLOT == 0:
                trail.append(["%02d:%02d" % divmod(r[0], 60), r[1], r[2]["prem"] if r[2] else None])
        ln = lean or {}
        return {"day": today, "asof": now.strftime("%H:%M"), "level": lev, "label": LABEL[lev],
                "range": rg, "r9d": r9d, "wing": wg,
                "lean": {"headline": ln.get("headline"), "tone": ln.get("tone"), "gate": ln.get("gate"),
                         "day": ln.get("day"), "asof": ln.get("asof")} if ln.get("headline") else None,
                "trail": trail[-90:]}


# ---------------------------------------------------------------- I/O
def _load(name: str, default: Any) -> Any:  # noqa: ANN401
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _save(name: str, obj: Any) -> None:  # noqa: ANN401
    fp = os.path.join(DATA, name)
    with open(fp + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(fp + ".tmp", fp)


def prev_close(flow: dict, today: datetime.date) -> float | None:
    """The flowtab lean's close when it is the session right before today (else None: range counts from the open)."""
    ln = (flow or {}).get("lean") or {}
    try:
        d = datetime.date.fromisoformat(str(ln.get("asof"))[:10])
    except ValueError:
        return None
    sys.path.insert(0, HERE)
    from market_cal import is_session

    p = today - datetime.timedelta(days=1)
    while not is_session(p):
        p -= datetime.timedelta(days=1)
    return float(ln["spot"]) if d == p and ln.get("spot") else None


def due(tr: Tracker, t: str) -> bool:
    m = int(t[:2]) * 60 + int(t[3:5])
    return t != tr.last_write and (m % SLOT == 0 or t >= "16:00")


def write(tr: Tracker, now: datetime.datetime) -> dict:
    flow = _load("flowtab.json", {})
    live = _load("live.json", {})
    hist = _load(HIST, {})
    out = tr.payload(now, prev_close(flow, now.date()), live.get("VIXR"), flow.get("lean"), hist)
    _save(OUT, out)
    tr.last_write = now.strftime("%H:%M")
    if now.strftime("%H:%M") >= "16:00" and not tr.banked:
        bank(tr)
    return out


def bank(tr: Tracker) -> int:
    """Add the day's 30-minute wing changes to the history (last KEEP_DAYS sessions)."""
    ch = changes(tr.series())
    tr.banked = True
    if len(ch) < 20:                                   # a short / broken day stays out of the baseline
        return 0
    hist = _load(HIST, {})
    hist["%s-%s-%s" % (tr.ymd[:4], tr.ymd[4:6], tr.ymd[6:])] = ch
    for k in sorted(hist)[:-KEEP_DAYS]:
        hist.pop(k)
    _save(HIST, hist)
    return len(ch)


def backfill(n: int) -> None:
    """Replay the last n stored raw days through wide_feed (no files written but the history)."""
    sys.path.insert(0, HERE)
    import wide_feed as WF

    from zoneinfo import ZoneInfo

    today = datetime.datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d")   # containers run UTC
    days = sorted(f[4:12] for f in os.listdir(DATA)
                  if f.startswith("raw_2") and f.endswith(".ndjson.gz") and f[4:12] < today)[-n:]
    for ymd in days:
        day = WF.Day(ymd)
        day.pump()
        k = bank(day.sw) if getattr(day, "sw", None) else 0
        print(ymd, "banked", k, "changes")


if __name__ == "__main__":
    if "--backfill" in sys.argv:
        i = sys.argv.index("--backfill")
        backfill(int(sys.argv[i + 1]) if len(sys.argv) > i + 1 else LOOKBACK)
    else:
        print(json.dumps(_load(OUT, {}), indent=1))
