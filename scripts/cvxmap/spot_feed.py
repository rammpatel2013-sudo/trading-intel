"""spot_feed.py - created 2026-12-01 (Fast spot v2, rebuild of the lost 11/30 build). TEST cockpit only, display only.

Mithil 11/30: "Lag in spot is critical" / "fast refresh spot price on map but use chain spot for calculation".
12/01 live check (claude/live-source-compare-20261201.md): the map price is 35-80 s old (Convex chain, once a minute);
CVForge's SPX index quote was 0.1 s old; optionsdata.ai SPY / QQQ ~1 s old; CVForge refused every SPY / QQQ quote that
day and optionsdata.ai's SPX froze at 10:47. Mithil 12/01: switch nothing on the map except the spot price.

Every TICK seconds, 09:28 -> close + 5 min on session days (idles otherwise, runs forever in container cvxmap-spot):
  SPX       CVForge FMP quote ^GSPC (primary) -> optionsdata.ai SPX nearest-expiry forward minus the last measured
            forward-vs-quote gap (backup, only while its calc time is < STALE s old)
  SPY, QQQ  optionsdata.ai nearest-expiry forward (primary; forward ~ spot within cents on a 0-1 day expiry, the last
            measured gap to the CVForge quote is taken out when one is known) -> CVForge FMP quote (backup)
  A source counts only when its own timestamp is < STALE s old. Neither fresh -> the symbol is written as stale.
  Day trade top 5 (2026-12-02): the names in data/test/daytrade.json (written by scripts/daytrade_live.py, re-read
            every 30 s) - optionsdata.ai nearest-expiry forward each tick, only while < STALE s old (the Day trade tab).
Writes scripts/cvxmap/data/test/:
  spot.json             latest {ts, t, day, SPX: {px, src, age}, SPY: ..., QQQ: ..., dt: {SYM: {px, src, age}}}
  spot_tail.json        last 10 minutes per symbol [[minute-of-day, px], ...] (the map + Day trade tab draw the fast path)
  spot_YYYYMMDD.ndjson  one line per tick (for the after-close check against the chain spot)
Calls: <= 3 CVForge + 8 optionsdata.ai per tick (TICK=2 -> ~90 and ~240 a minute; limits ~830 and ~520). 0 Convex calls.
Keys: CVFORGE_API_KEY, OPTIONSDATA_API_KEY from the environment or /app/.env.
Run:  python scripts/cvxmap/spot_feed.py [--once] [--force]
"""

from __future__ import annotations

import csv
import io
import json
import os
import sys
import time
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "test")
TICK = 2.0
STALE = 20.0
TAIL_SECS = 600
SYMS = ("SPX", "SPY", "QQQ")
FMP_SYM = {"SPX": "^GSPC", "SPY": "SPY", "QQQ": "QQQ"}
PRIMARY = {"SPX": "cvforge", "SPY": "od", "QQQ": "od"}
ENV_CANDIDATES = ["/app/.env", os.path.join(os.path.dirname(os.path.dirname(HERE)), ".env")]

try:
    from zoneinfo import ZoneInfo

    ET = ZoneInfo("America/New_York")
except Exception:  # noqa: BLE001
    ET = None


def now_et() -> datetime:
    if ET is not None:
        return datetime.now(ET).replace(tzinfo=None)
    return datetime.utcnow() - timedelta(hours=5)


def env_key(name: str) -> str:
    v = os.environ.get(name)
    if v:
        return v.strip()
    for p in ENV_CANDIDATES:
        try:
            for line in open(p, encoding="utf-8"):
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


def session_window(d: date) -> tuple[datetime, datetime] | None:
    """(start, end) of the feed for ``d``, or None on a non-session day."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    try:
        from trading_intel.etf_flows.close_flow import session_close
        from trading_intel.timeutils import is_trading_session

        if not is_trading_session(d):
            return None
        close = session_close(d)
    except Exception:  # noqa: BLE001 - outside the package: plain weekdays, 16:00
        if d.weekday() >= 5:
            return None
        from datetime import time as dtime

        close = dtime(16, 0)
    return datetime.combine(d, datetime.min.time()).replace(hour=9, minute=28), \
        datetime.combine(d, close) + timedelta(minutes=5)


# ── pure pick logic (tested) ──────────────────────────────────────────
def pick(sym: str, cv: tuple[float, float] | None, od: tuple[float, float] | None, now: float,
         gap: dict[str, float]) -> dict:
    """Choose the price for ``sym``. ``cv`` / ``od`` = (price, source epoch seconds) or None.
    ``gap`` = last measured (cvforge quote - optionsdata forward) per symbol; updated here when both are fresh."""
    fresh = lambda x: x is not None and x[0] > 0 and now - x[1] < STALE  # noqa: E731
    cvf, odf = fresh(cv), fresh(od)
    if cvf and odf:
        g = cv[0] - od[0]
        gap[sym] = g if sym not in gap else 0.8 * gap[sym] + 0.2 * g
    order = ("cvforge", "od") if PRIMARY[sym] == "cvforge" else ("od", "cvforge")
    for src in order:
        if src == "cvforge" and cvf:
            return {"px": round(cv[0], 4), "src": "cvforge", "age": round(now - cv[1], 1)}
        if src == "od" and odf:
            if sym == "SPX" and sym not in gap:
                continue            # SPX forward runs points above the index: never use it without a measured gap
            px = od[0] + gap.get(sym, 0.0)
            return {"px": round(px, 4), "src": "od", "age": round(now - od[1], 1)}
    best = max((x for x in (cv, od) if x), key=lambda x: x[1], default=None)
    return {"px": round(best[0], 4) if best else None, "src": "stale",
            "age": round(now - best[1], 1) if best else None}


DT_MAX = 5
_DT = {"at": 0.0, "names": []}


def dt_names(path: str | None = None, today: str | None = None) -> list[str]:
    """The Day trade tab's names from data/test/daytrade.json (today's file only), re-read every 30 s."""
    if time.time() - _DT["at"] < 30:
        return _DT["names"]
    _DT["at"] = time.time()
    try:
        with open(path or os.path.join(OUT, "daytrade.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        today = today or now_et().date().isoformat()
        _DT["names"] = [n["symbol"] for n in d.get("names", [])][:DT_MAX] if d.get("day") == today else []
    except (OSError, ValueError, KeyError, TypeError):
        _DT["names"] = []
    return _DT["names"]


def od_only(od: tuple[float, float] | None, now: float) -> dict:
    if od and od[0] > 0 and now - od[1] < STALE:
        return {"px": round(od[0], 4), "src": "od", "age": round(now - od[1], 1)}
    return {"px": round(od[0], 4) if od else None, "src": "stale", "age": round(now - od[1], 1) if od else None}


def od_forward(rows: list[dict]) -> tuple[float, float] | None:
    """(nearest-expiry forward, calc time epoch s) from an optionsdata.ai /underlyings/{sym} CSV."""
    t = [r for r in rows if r.get("record") == "term" and r.get("forward") and r.get("tau_minutes")]
    if not t:
        return None
    r = min(t, key=lambda r: float(r["tau_minutes"]))
    try:
        return float(r["forward"]), int(r["calc_time"]) / 1e9
    except (TypeError, ValueError):
        return None


# ── I/O ───────────────────────────────────────────────────────────────
class Feeds:
    def __init__(self) -> None:
        import httpx

        self.cv = httpx.Client(base_url="https://tap.convexvalue.com/api/data", timeout=4.0,
                               headers={"Authorization": "Bearer " + env_key("CVFORGE_API_KEY")})
        self.od = httpx.Client(base_url="https://api.optionsdata.ai/v1", timeout=4.0,
                               headers={"Authorization": "Bearer " + env_key("OPTIONSDATA_API_KEY"),
                                        "Accept": "text/csv"})
        self.errs = {"cvforge": 0, "od": 0}

    def cvforge(self, sym: str) -> tuple[float, float] | None:
        try:
            r = self.cv.get("/fmp/stable/quote", params={"symbol": FMP_SYM[sym]})
            if r.status_code != 200:
                self.errs["cvforge"] += 1
                return None
            q = r.json()[0]
            return float(q["price"]), float(q.get("timestamp") or 0)
        except Exception:  # noqa: BLE001
            self.errs["cvforge"] += 1
            return None

    def optionsdata(self, sym: str) -> tuple[float, float] | None:
        try:
            r = self.od.get(f"/underlyings/{sym}")
            if r.status_code != 200:
                self.errs["od"] += 1
                return None
            return od_forward(list(csv.DictReader(io.StringIO(r.text))))
        except Exception:  # noqa: BLE001
            self.errs["od"] += 1
            return None


def write_json(path: str, obj) -> None:  # noqa: ANN001
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(tmp, path)


def tick(feeds: Feeds, gap: dict, tail: dict) -> dict:
    from concurrent.futures import ThreadPoolExecutor

    jobs = {}
    dts = [s for s in dt_names() if s not in SYMS]
    with ThreadPoolExecutor(12) as ex:
        for s in SYMS:
            jobs[(s, "cv")] = ex.submit(feeds.cvforge, s)
            jobs[(s, "od")] = ex.submit(feeds.optionsdata, s)
        for s in dts:
            jobs[(s, "od")] = ex.submit(feeds.optionsdata, s)
        got = {k: f.result() for k, f in jobs.items()}
    t = time.time()
    n = now_et()
    out = {"ts": n.strftime("%Y-%m-%dT%H:%M:%S"), "t": round(t, 2), "day": n.date().isoformat()}
    mod = n.hour * 60 + n.minute + n.second / 60
    for s in SYMS:
        o = pick(s, got[(s, "cv")], got[(s, "od")], t, gap)
        out[s] = o
        if o["px"] and o["src"] != "stale":
            tail.setdefault(s, []).append([round(mod, 3), o["px"]])
            tail[s] = [p for p in tail[s] if p[0] >= mod - TAIL_SECS / 60]
    out["dt"] = {}
    for s in dts:
        o = od_only(got[(s, "od")], t)
        out["dt"][s] = o
        if o["px"] and o["src"] != "stale":
            tail.setdefault(s, []).append([round(mod, 3), o["px"]])
            tail[s] = [p for p in tail[s] if p[0] >= mod - TAIL_SECS / 60]
    out["gap"] = {k: round(v, 3) for k, v in gap.items()}
    return out


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    once, force = "--once" in argv, "--force" in argv
    os.makedirs(OUT, exist_ok=True)
    feeds = Feeds()
    gap: dict[str, float] = {}
    tail: dict[str, list] = {}
    day = None
    while True:
        n = now_et()
        w = session_window(n.date())
        if not force and (w is None or not (w[0] <= n <= w[1])):
            if once:
                print("spot_feed: outside the session window (use --force)")
                return 0
            time.sleep(30)
            continue
        if day != n.date():
            day, gap, tail = n.date(), {}, {}
        t0 = time.time()
        out = tick(feeds, gap, tail)
        out["errs"] = dict(feeds.errs)
        write_json(os.path.join(OUT, "spot.json"), out)
        write_json(os.path.join(OUT, "spot_tail.json"), {"day": out["day"], "tail": tail})
        with open(os.path.join(OUT, f"spot_{n:%Y%m%d}.ndjson"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({k: out[k] for k in ("ts", "t", *SYMS)}, separators=(",", ":")) + "\n")
        if once:
            print(json.dumps(out))
            return 0
        time.sleep(max(0.2, TICK - (time.time() - t0)))


if __name__ == "__main__":
    raise SystemExit(main())
