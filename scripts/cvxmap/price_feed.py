"""price_feed.py - created 2026-12-12: the ONE price owner (house definition D18). Replaces spot_feed.py (Fast spot).

Mithil 12/12: "label them correctly and then when we refer to them we should refer to them that way" (16:04);
"main price header should use live price and calculated live price if no live price after market ... for
calculation and math we need to use last pull price but for visual on desktop we need live price. need to know also
where is which price come from and how delay quote is" (16:18); "pull from vendor to store in database and then use
database to calculate" (16:34). Names and rules: trading_intel/market/prices.py, project doc
claude/price-names-d14-20261212.md.

Every TICK seconds 04:00-20:00 on session days (every SLOW_TICK seconds while only futures trade; idles on weekends
from Friday 17:00 to Sunday 18:00), in container cvxmap-price (scripts/nas/run_cvxmap.sh start):
  1. ONE Schwab quotes call for every name: $SPX, $NDX, SPY, QQQ, the ES / NQ front contracts and the names on screen
     (today's focus picks + the Day trade list). Each quote carries Schwab's own time -> its age.
  2. Backups, only for a name whose Schwab quote is missing or older than prices.STALE_S: SPX / NDX = CVForge FMP
     index quote; SPY / QQQ / stocks = optionsdata.ai nearest-expiry forward. Plus one delay sample of each backup for
     SPX and SPY every minute, so every source's delay is measured, not assumed.
  3. Live price = the freshest fresh source (prices.pick_live). No live price -> Calculated live price = last close x
     the futures move since that close (prices.calculated_live). Header = prices.header_price.
Writes (vendor -> database first; the page file is display only):
  bars_1m (source 'price_feed')  one 1-minute OHLC bar per cash name from its live prices (volume left empty)
  price_source_age               per minute x source x name: calls ok / failed, median and max age (the delay log)
  compass_daily px_*             the day marks (open, RTH / night / pre-market / day high-low) 5 min after the close
  compass_daily px_post / px_ath .. for every stock: started here at 20:10, 23:30 and 01:30 as its own process
                                 (jobs/price_marks through scheduler.track; finished work is skipped)
  equity_bars                    today's index closes from 5 min after the bell (jobs/index_close; the official bar wins)
  data/price.json                every D18 name per symbol + source + age, for the cockpit header (every tick)
Calls a minute: Schwab ~30 (limit ~120); CVForge and optionsdata.ai ~2-4 each unless Schwab is down. 0 Convex calls.
Run: python scripts/cvxmap/price_feed.py [--once] [--force]
"""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from trading_intel.market import prices as P  # noqa: E402
from trading_intel.timeutils import eastern_now, is_trading_session, session_close  # noqa: E402

DATA = os.environ.get("DASH_DIR") or os.path.join(HERE, "data")
OUT = os.path.join(DATA, "price.json")
TICK = 2.0
SLOW_TICK = 30.0
CASH = ("SPX", "NDX", "SPY", "QQQ")
INDEX_FMP = {"SPX": "^GSPC", "NDX": "^NDX"}
SCREEN_MAX = 12
SAMPLE_EVERY = 60.0            # one delay sample of each backup per minute (SPX + SPY)


# ── pure helpers (tested) ───────────────────────────────────────────────────────────────────────────────
def iso_epoch(ts: str | None) -> float | None:
    """'2026-12-11T20:59:59+00:00' -> epoch seconds."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts).timestamp()
    except ValueError:
        return None


def schwab_key(sym: str) -> str:
    return P.SCHWAB_SYM.get(sym, sym)


def phase(now: datetime) -> str:
    """'fast' (04:00-20:00 on a session day), 'slow' (only futures trade) or 'idle' (futures closed)."""
    d, t = now.date(), now.time()
    wd = now.weekday()
    fut_closed = (wd == 5) or (wd == 4 and t >= P.time(17, 0)) or (wd == 6 and t < P.NIGHT_OPEN) \
        or (P.time(17, 0) <= t < P.NIGHT_OPEN)
    if is_trading_session(d) and P.PRE_OPEN <= t < P.AFTER_END:
        return "fast"
    return "idle" if fut_closed else "slow"


class MinuteBars:
    """1-minute OHLC per name from the live prices; ``roll(now)`` returns the bars that just finished."""

    def __init__(self) -> None:
        self.cur: dict[str, list] = {}       # sym -> [minute, o, h, l, c]

    def add(self, sym: str, ts: datetime, px: float) -> list[tuple]:
        m = ts.replace(second=0, microsecond=0)
        done = []
        b = self.cur.get(sym)
        if b and b[0] != m:
            done.append((sym, *b))
            b = None
        if b is None:
            self.cur[sym] = [m, px, px, px, px]
        else:
            b[2], b[3], b[4] = max(b[2], px), min(b[3], px), px
        return done

    def flush(self, before: datetime) -> list[tuple]:
        """Bars whose minute is over though no newer price came. 2026-12-22: an index stops trading at the bell, so its
        15:59 bar waited for a 16:00 price that never came and was lost (12/21, 12/22)."""
        m = before.replace(second=0, microsecond=0)
        out = [(s, *b) for s, b in self.cur.items() if b[0] < m]
        for s, *_ in out:
            del self.cur[s]
        return out


class AgeLog:
    """Per minute x source x name: ok / error counts and the ages seen (the delay log)."""

    def __init__(self) -> None:
        self.minute: datetime | None = None
        self.rows: dict[tuple[str, str], dict] = {}

    def add(self, src: str, sym: str, age: float | None, ok: bool) -> None:
        r = self.rows.setdefault((src, sym), {"ok": 0, "err": 0, "ages": []})
        if ok and age is not None:
            r["ok"] += 1
            r["ages"].append(age)
        else:
            r["err"] += 1

    def roll(self, now: datetime) -> list[dict]:
        m = now.replace(second=0, microsecond=0)
        if self.minute is None:
            self.minute = m
            return []
        if m == self.minute:
            return []
        out = [{"ts": self.minute, "source": s, "symbol": y, "n_ok": r["ok"], "n_err": r["err"],
                "age_med": round(statistics.median(r["ages"]), 2) if r["ages"] else None,
                "age_max": round(max(r["ages"]), 2) if r["ages"] else None}
               for (s, y), r in self.rows.items()]
        self.minute, self.rows = m, {}
        return out


def sym_block(sym: str, live: dict, calc: dict | None, last_close: float | None, todays_close: float | None,
              marks: dict) -> dict:
    """One symbol's entry in price.json - every D18 name, labelled."""
    return {
        "header": P.header_price(live, calc, todays_close, last_close),
        "live": live,
        "calculated_live": calc,
        "last_close": last_close,
        "todays_close": todays_close,
        **{k: marks.get(k) for k in ("open", "rth_high", "rth_low", "night_high", "night_low", "pre_high",
                                     "pre_low", "day_high", "day_low")},
    }


# ── I/O ─────────────────────────────────────────────────────────────────────────────────────────────────
def write_json(path: str, obj: Any) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"), default=str)
    os.replace(tmp, path)


class Owner:
    def __init__(self) -> None:
        import httpx

        from trading_intel.config import get_settings
        from trading_intel.memory.db import make_session_factory

        self.settings = get_settings()
        self.sf = make_session_factory(self.settings)
        self.http = httpx.Client(timeout=4.0)
        self.auth = None
        self.cv = self.od = None
        try:
            from trading_intel.clients.cvforge import CVForgeClient

            self.cv = CVForgeClient(self.settings)
        except Exception as exc:  # noqa: BLE001 - a backup that can't start just stays off
            print("price_feed: CVForge backup off: %s" % str(exc)[:120], flush=True)
        try:
            from trading_intel.clients.optionsdata import OptionsDataClient

            self.od = OptionsDataClient(self.settings, timeout=4.0)
        except Exception as exc:  # noqa: BLE001
            print("price_feed: optionsdata backup off: %s" % str(exc)[:120], flush=True)
        self.bars = MinuteBars()
        self.ages = AgeLog()
        self.day: date | None = None
        self.closes: dict[str, float] = {}
        self.fut_at_close: dict[str, float] = {}
        self.own_bars: dict[str, list] = {}
        self.screen: list[str] = []
        self.screen_at = 0.0
        self.sample_at = 0.0
        self.marks_written: date | None = None
        self.closes_done: date | None = None
        self.closes_at = 0.0
        self.fut_bars: dict[str, list] = {}
        self.fut_bars_at = 0.0

    # vendors (all through trading_intel.clients - CLAUDE.md rule 1)
    def schwab(self, keys: list[str]) -> dict[str, dict]:
        from trading_intel.clients.schwab_auth import SchwabAuth
        from trading_intel.clients.schwab_quotes import get_quotes

        if self.auth is None:   # one auth object: the token file is read once and refreshed by SchwabAuth itself
            s = self.settings
            self.auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                                   s.SCHWAB_TOKEN_PATH, http=self.http)
        return get_quotes(keys, auth=self.auth, http=self.http)

    def cvforge(self, sym: str) -> dict | None:
        if self.cv is None or sym not in INDEX_FMP:
            return None
        try:
            q = self.cv.fmp("quote", {"symbol": INDEX_FMP[sym]})
            q = q[0] if isinstance(q, list) and q else None
            if q and q.get("price"):
                return {"src": "cvforge", "px": float(q["price"]), "at": float(q.get("timestamp") or 0)}
        except Exception:  # noqa: BLE001 - a failed backup is logged as an error in the delay log
            return None
        return None

    def optionsdata(self, sym: str) -> dict | None:
        if self.od is None:
            return None
        try:
            rows = self.od.rows(f"/underlyings/{sym}")
        except Exception:  # noqa: BLE001
            return None
        t = [r for r in rows if r.get("record") == "term" and r.get("forward") and r.get("tau_minutes")]
        if not t:
            return None
        r = min(t, key=lambda r: float(r["tau_minutes"]))
        try:
            return {"src": "od", "px": float(r["forward"]), "at": int(r["calc_time"]) / 1e9}
        except (TypeError, ValueError):
            return None

    # database
    def load_day(self, d: date) -> None:
        """New session: last closes, the futures price at that close, today's own bars so far, the screen names."""
        from sqlalchemy import select

        from trading_intel.memory.models_equity import EquityBar
        from trading_intel.memory.models_flow import Bars1m

        self.day, self.closes, self.fut_at_close, self.own_bars = d, {}, {}, {}
        with self.sf() as s:
            for sym in CASH + tuple(self.screen):
                row = s.execute(select(EquityBar.date, EquityBar.close).where(
                    EquityBar.symbol == sym, EquityBar.date < d).order_by(EquityBar.date.desc()).limit(1)).first()
                if row:
                    self.closes[sym] = float(row.close)
                    at = datetime.combine(row.date, session_close(row.date))
                    fut = P.FUTURES_FOR.get(sym)
                    if fut and fut not in self.fut_at_close:
                        fb = s.execute(select(Bars1m.ts, Bars1m.open, Bars1m.high, Bars1m.low, Bars1m.close).where(
                            Bars1m.symbol == fut, Bars1m.source == P.FUT_SOURCE,
                            Bars1m.ts >= at - timedelta(minutes=30), Bars1m.ts < at)).all()
                        v = P.price_at([tuple(r) for r in fb], at)
                        if v:
                            self.fut_at_close[fut] = float(v)
            w = P.windows(d)
            for r in s.execute(select(Bars1m.symbol, Bars1m.ts, Bars1m.open, Bars1m.high, Bars1m.low, Bars1m.close)
                               .where(Bars1m.source == P.DB_SOURCE, Bars1m.ts >= w.whole[0])).all():
                self.own_bars.setdefault(r.symbol, []).append((r.ts, r.open, r.high, r.low, r.close))

    def load_fut_bars(self, d: date) -> None:
        """ES / NQ minute bars of this session's night (es_stream writes them to bars_1m), re-read once a minute."""
        from sqlalchemy import select

        from trading_intel.memory.models_flow import Bars1m

        if time.time() - self.fut_bars_at < 60:
            return
        self.fut_bars_at = time.time()
        w = P.windows(d)
        with self.sf() as s:
            rows = s.execute(select(Bars1m.symbol, Bars1m.ts, Bars1m.open, Bars1m.high, Bars1m.low, Bars1m.close)
                             .where(Bars1m.source == P.FUT_SOURCE, Bars1m.symbol.in_(("ES", "NQ")),
                                    Bars1m.ts >= w.night[0], Bars1m.ts < w.night[1])).all()
        fb: dict[str, list] = {}
        for r in rows:
            fb.setdefault(r.symbol, []).append((r.ts, r.open, r.high, r.low, r.close))
        self.fut_bars = fb

    def night_input(self, sym: str) -> tuple[list, float | None]:
        """(futures night bars in this name's terms, gap). Index: futures minus the gap at the last close (D18).
        ETF / stock: futures scaled by last close / futures at that close. Nothing measured -> ([], None)."""
        fut = P.FUTURES_FOR.get(sym)
        lc, fc = self.closes.get(sym), self.fut_at_close.get(fut or "")
        bars = self.fut_bars.get(fut or "", [])
        if not fut or not lc or not fc or not bars:
            return [], None
        if sym in INDEX_FMP:
            return bars, fc - lc
        k = lc / fc
        return [(b[0], b[1] * k, b[2] * k, b[3] * k, b[4] * k) for b in bars], 0.0

    def screen_names(self) -> list[str]:
        """Today's focus picks (database) + the Day trade list (data/test/daytrade.json), re-read every 30 s."""
        if time.time() - self.screen_at < 30:
            return self.screen
        self.screen_at = time.time()
        names: list[str] = []
        try:
            from trading_intel.focus import live_picks

            with self.sf() as s:
                names += list(live_picks(s))
        except Exception:  # noqa: BLE001 - no focus names is fine
            pass
        try:
            with open(os.path.join(DATA, "test", "daytrade.json"), encoding="utf-8") as fh:
                d = json.load(fh)
            if d.get("day") == eastern_now().date().isoformat():
                names += [n["symbol"] for n in d.get("names", [])]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        seen, out = set(CASH), []
        for n in names:
            n = str(n).upper()
            if n and n not in seen:
                seen.add(n)
                out.append(n)
        self.screen = out[:SCREEN_MAX]
        return self.screen

    def save_bars(self, done: list[tuple]) -> None:
        from sqlalchemy.dialects.postgresql import insert

        from trading_intel.memory.models_flow import Bars1m

        if not done:
            return
        rows = [{"symbol": b[0], "ts": b[1], "source": P.DB_SOURCE, "open": b[2], "high": b[3], "low": b[4],
                 "close": b[5], "volume": None} for b in done]
        st = insert(Bars1m).values(rows)
        st = st.on_conflict_do_update(index_elements=["symbol", "ts", "source"],
                                      set_={k: st.excluded[k] for k in ("open", "high", "low", "close")})
        with self.sf() as s:
            s.execute(st)
            s.commit()

    def save_ages(self, rows: list[dict]) -> None:
        from sqlalchemy.dialects.postgresql import insert

        from trading_intel.memory.models_flow import PriceSourceAge

        if not rows:
            return
        stamp = eastern_now()
        rows = [{**r, "ingested_at": stamp} for r in rows]
        st = insert(PriceSourceAge).values(rows)
        st = st.on_conflict_do_update(index_elements=["ts", "source", "symbol"],
                                      set_={k: st.excluded[k] for k in ("n_ok", "n_err", "age_med", "age_max")})
        with self.sf() as s:
            s.execute(st)
            s.commit()

    def save_marks(self, d: date, marks: dict[str, dict]) -> None:
        """compass_daily px_* for each cash / screen name (rows created with grp NULL when missing)."""
        from sqlalchemy.dialects.postgresql import insert

        from trading_intel.memory.models_compass import CompassDaily

        rows = []
        for sym, m in marks.items():
            vals = {c: m.get(n) for c, n in P.PX_COLUMNS.items()}
            if any(v is not None for v in vals.values()):
                rows.append({"symbol": sym, "date": d, **vals})
        if not rows:
            return
        st = insert(CompassDaily).values(rows)
        st = st.on_conflict_do_update(index_elements=["symbol", "date"],
                                      set_={c: st.excluded[c] for c in P.PX_COLUMNS})
        with self.sf() as s:
            s.execute(st)
            s.commit()

    def save_index_closes(self, now_dt: datetime, d: date) -> None:
        """2026-12-22: today's index closes -> equity_bars (jobs/index_close), every 5 minutes until all are in. The day's
        closing price has ONE home; nothing here may stop the price feed."""
        if self.closes_done == d or time.time() - self.closes_at < 300:
            return
        self.closes_at = time.time()
        try:
            from trading_intel.clients.fmp_prices import FmpPriceSource
            from trading_intel.scheduler.jobs import index_close as IC

            now = now_dt.replace(tzinfo=None)
            with self.sf() as s:
                IC.run(s, now=now, market=IC.schwab_market(self.settings, self.http, self.auth),
                       prices=FmpPriceSource(self.cv) if self.cv is not None else None)
                if len(IC.due(d, now)) == len(IC.INDEXES) and IC.stored(s, d) >= set(IC.INDEXES):
                    self.closes_done = d
        except Exception as exc:  # noqa: BLE001
            print("price_feed: index closes: %s: %s" % (type(exc).__name__, str(exc)[:160]), flush=True)

    # one tick
    def tick(self) -> dict:
        now_dt = eastern_now()
        d = now_dt.date()
        screen = self.screen_names()
        if self.day != d:
            self.load_day(d)
        self.load_fut_bars(d)
        es, nq = P.futures_front("ES", d), P.futures_front("NQ", d)
        keys = [schwab_key(s) for s in CASH] + [es, nq] + screen
        q = self.schwab(keys)
        now = time.time()
        sampling = now - self.sample_at >= SAMPLE_EVERY
        if sampling:
            self.sample_at = now
        fut_now: dict[str, dict] = {}
        for root, key in (("ES", es), ("NQ", nq)):
            r = q.get(key)
            at = iso_epoch(r.get("ts")) if r else None
            self.ages.add("schwab", root, (now - at) if at else None, bool(r and at))
            if r and at:
                fut_now[root] = {"px": r["last"], "at": at}
        out: dict[str, Any] = {"ts": now_dt.strftime("%Y-%m-%dT%H:%M:%S"), "t": round(now, 2), "day": d.isoformat(),
                               "names": P.LABELS, "syms": {}, "futures": {}}
        w = P.windows(d)
        marks_all: dict[str, dict] = {}
        for sym in CASH + tuple(screen):
            r = q.get(schwab_key(sym))
            cands = []
            at = iso_epoch(r.get("ts")) if r else None
            self.ages.add("schwab", sym, (now - at) if at else None, bool(r and at))
            if r and at:
                cands.append({"src": "schwab", "px": r["last"], "at": at})
                if sym not in self.closes and r.get("close"):
                    self.closes[sym] = float(r["close"])
            need_backup = not cands or now - cands[0]["at"] >= P.STALE_S
            sample = sampling and sym in ("SPX", "SPY")
            if need_backup or sample:
                b = self.cvforge(sym) if sym in INDEX_FMP else self.optionsdata(sym)
                src = "cvforge" if sym in INDEX_FMP else "od"
                self.ages.add(src, sym, (now - b["at"]) if b and b.get("at") else None, bool(b and b.get("at")))
                if b and need_backup and not (sym in INDEX_FMP and src == "od"):
                    cands.append(b)
            live = P.pick_live(cands, now)
            in_rth = P.in_window(now_dt, w.rth)
            in_ext = P.in_window(now_dt, w.pre) or P.in_window(now_dt, w.after)
            # SPX / NDX have no extended-hours trades: outside RTH their "live" quote is the frozen close
            if sym in INDEX_FMP and not in_rth:
                live = {**live, "fresh": False}
            if live["fresh"] and (in_rth or (in_ext and sym not in INDEX_FMP)):
                for b in self.bars.add(sym, now_dt, live["px"]):
                    self.own_bars.setdefault(b[0], []).append(b[1:])
                    self.save_bars([b])
            for b in self.bars.flush(now_dt):
                self.own_bars.setdefault(b[0], []).append(b[1:])
                self.save_bars([b])
            fut = P.FUTURES_FOR.get(sym)
            calc = None
            if fut and fut in fut_now and not in_rth:
                v = P.calculated_live(self.closes.get(sym), fut_now[fut]["px"], self.fut_at_close.get(fut))
                if v:
                    calc = {"px": v, "src": f"last close x {fut} move", "age": round(now - fut_now[fut]["at"], 1)}
            ob = sorted(self.own_bars.get(sym, []), key=lambda b: b[0])
            rth_bars = [b for b in ob if P.in_window(b[0], w.rth)]
            todays = rth_bars[-1][4] if rth_bars and now_dt >= w.rth[1] else None
            nb, gap = self.night_input(sym)
            marks = P.day_marks(ob, d, fut_bars=nb, gap=gap, has_premarket=sym not in INDEX_FMP)
            marks_all[sym] = marks
            out["syms"][sym] = sym_block(sym, live, calc, self.closes.get(sym), todays, marks)
        for root, v in fut_now.items():
            out["futures"][root] = {"px": v["px"], "age": round(now - v["at"], 1), "contract": es if root == "ES" else nq,
                                    "at_last_close": self.fut_at_close.get(root)}
        self.save_ages(self.ages.roll(now_dt))
        if now_dt >= w.rth[1] + timedelta(minutes=5) and self.marks_written != d and is_trading_session(d):
            self.save_marks(d, marks_all)
            self.marks_written = d
        if now_dt >= w.rth[1] + timedelta(minutes=5) and is_trading_session(d):
            self.save_index_closes(now_dt, d)
        out["sources"] = {"schwab": "Schwab quotes (one call, every name)", "cvforge": "CVForge FMP index quote (backup)",
                          "od": "optionsdata.ai nearest-expiry forward (backup)"}
        return out


MARKS_AT = ((20, 10), (23, 30), (1, 30))      # price_marks: the evening, then twice more for what the vendor missed
MARKS_LATE_MIN = 20                            # a feed restarted later than this after a slot waits for the next one


def marks_slot(now: datetime) -> str | None:
    """'2026-12-23 20:10' while that start is due, on the evening of a session or the night after it."""
    for h, m in MARKS_AT:
        at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        day = (at - timedelta(hours=6)).date()             # 01:30 belongs to the evening before
        if timedelta(0) <= now - at < timedelta(minutes=MARKS_LATE_MIN) and is_trading_session(day):
            return f"{at:%Y-%m-%d %H:%M}"
    return None


class Marks:
    """Starts jobs/price_marks once per slot, never two at a time. It runs apart from the price loop."""

    def __init__(self, popen: Any = subprocess.Popen) -> None:
        self.popen, self.done, self.proc = popen, None, None

    def tick(self, now: datetime) -> bool:
        slot = marks_slot(now)
        if slot is None or slot == self.done or (self.proc is not None and self.proc.poll() is None):
            return False
        self.done = slot
        try:
            self.proc = self.popen([sys.executable, "-m", "trading_intel.scheduler.track", "price_marks"], cwd=ROOT)
        except OSError as exc:
            print("price_feed: price_marks did not start: %s" % str(exc)[:160], flush=True)
            return False
        return True


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    once, force = "--once" in argv, "--force" in argv
    os.makedirs(DATA, exist_ok=True)
    owner, marks = Owner(), Marks()
    while True:
        if not once:
            marks.tick(eastern_now().replace(tzinfo=None))
        ph = "fast" if force else phase(eastern_now())
        if ph == "idle":
            if once:
                print("price_feed: futures closed (use --force)")
                return 0
            time.sleep(60)
            continue
        t0 = time.time()
        try:
            out = owner.tick()
            write_json(OUT, out)
            if once:
                print(json.dumps(out, default=str)[:4000])
                return 0
        except Exception as exc:  # noqa: BLE001 - keep the owner running; the page marks a stale file
            print("price_feed: tick failed: %s" % str(exc)[:200], flush=True)
            if once:
                return 1
        time.sleep(max(0.2, (TICK if ph == "fast" else SLOW_TICK) - (time.time() - t0)))


if __name__ == "__main__":
    raise SystemExit(main())
