#!/usr/bin/env python
"""es_stream.py - created 2026-12-10. Live ES / NQ futures from the Schwab stream for the cockpit.

Mithil 12/10: "es is from schwab live, why we dont have tick data, we should have futures volume" -> probe -> "yes",
"start time bit early" -> 08:00.

WHAT IT DOES (one container, cvxmap-es, 08:00 -> 17:00 ET on trading days)
  1. At start-up: one /pricehistory call per symbol = every 1-minute bar since the 18:00 Globex open -> bars_1m
     (source 'schwab', ES / NQ). After any reconnect the same call fills the missed minutes.
  2. One Schwab streamer connection (no polling): LEVELONE_FUTURES (~1 update a second) + CHART_FUTURES (one bar a
     minute) for /ES and /NQ (front month).
  3. Every second -> one row per symbol in futures_l1_1s (volume added + rough buy / sell split, market/es_tape.py).
  4. Every 5 s -> DB upsert + data/es_live.json (price, overnight + cash-session volume profiles with VAH / POC / VAL
     and buy / sell at each price, CVD, 1-minute trail). The cockpit reads that file; the MAP is not touched.
  5. 2026-12-17: every 5 s, the absorption-at-a-wall detector (strategies/wall_absorption.py) on the same 1-second rows
     and the Auction tab's walls -> "absorb" block in es_live.json (zone + markers on the tab), and on each new event a
     ``signals`` row (wall_absorption) + a Telegram alert. Mithil 12/17: "we need to see alert or live action".
  Restarts are safe: today's rows are read back from the DB at start-up, writes are upserts (rule 5).
  No Convex calls. Schwab: 1 socket + ~2 history calls a day. Weekly phone login (ADR-010); without it the file says
  "Schwab login needed" and it retries every 5 minutes.

RUN (NAS): bash .../scripts/nas/run_cvxmap.sh esup      (DSM: in front of a weekday 08:00 task)
     test:  python scripts/cvxmap/es_stream.py --once    (history + 20 s of stream, writes, prints a summary)
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import threading
import time
import traceback
from datetime import date, datetime, timedelta
from datetime import time as dtime

TI = os.environ.get("TI_DIR") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DASH = os.environ.get("DASH_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
sys.path.insert(0, TI)
os.chdir(TI)                      # so get_settings() finds the .env

import httpx  # noqa: E402
from sqlalchemy import select  # noqa: E402

from trading_intel.clients import schwab_stream as ss  # noqa: E402
from trading_intel.clients.schwab_auth import SchwabAuth, SchwabAuthError  # noqa: E402
from trading_intel.config import get_settings  # noqa: E402
from trading_intel.equity.store import upsert  # noqa: E402
from trading_intel.market import es_tape as et  # noqa: E402
from trading_intel.market import opt_levels as ol  # noqa: E402
from trading_intel.strategies import wall_absorption as wa  # noqa: E402
from trading_intel.memory.db import make_session_factory  # noqa: E402
from trading_intel.memory.models import GreeksChain, Signal  # noqa: E402
from trading_intel.memory.models_flow import Bars1m, FuturesL1s  # noqa: E402
from trading_intel.timeutils import eastern_now, is_trading_session  # noqa: E402

KEYS = ["/ES", "/NQ"]
SYMS = [ss.our_symbol(k) for k in KEYS]
# 2026-12-13 (one build, Stage 1): stock / ETF 1-minute bars WITH volume on the same Schwab socket (CHART_EQUITY),
# saved to bars_1m source 'schwab' - the first source in the house bar order (prices.minute_bars). Optional: if Schwab
# refuses it, ES / NQ carry on. Names: SCHWAB_EQ_BARS (comma list), default the index ETFs. Today's earlier minutes
# (pre-market included) come from one /pricehistory call per name at start-up and after a reconnect.
EQ_KEYS = [k.strip().upper() for k in os.environ.get("SCHWAB_EQ_BARS", "SPY,QQQ,IWM,DIA").split(",") if k.strip()]
STOP_AT = dtime(17, 0)
WRITE_S = 5.0
OUT = os.path.join(DASH, "es_live.json")
LOGF = os.path.join(DASH, "es_stream.log")
LIVE = os.path.join(DASH, "live.json")                 # the cockpit's minute file (SPX 0DTE + week book)
PAGE_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "auction_live_page.html")
PAGE_OUT = os.path.join(DASH, "auction_live.html")      # cockpit Auction tab (2026-12-10)
NDX_FRONT_S, NDX_WEEK_S, NDX_BANK_S, SPX_S = 60, 300, 300, 20
SPX_WEEK_S = 60   # 2026-12-17: SPX Week book from the minute chain bank (OI only since 2026-12-21)
NDX_OPEN, NDX_CLOSE = dtime(9, 25), dtime(16, 16)
L1_COLS = ("last", "bid", "ask", "bid_size", "ask_size", "total_volume", "vol", "buy_vol", "sell_vol", "n_updates")


def log(msg: str) -> None:
    line = f"{eastern_now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        with open(LOGF, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


class OptionsWorker(threading.Thread):
    """2026-12-10 (Auction tab): SPX levels from the cockpit's live.json every 20 s; NDX from optionsdata.ai -
    0DTE + next expiry every minute, the rest of the week every 5 min (~3 calls a minute, one at a time, so the
    1-per-second burst limit never trips); NDX contracts within ±5% banked to greeks_chain (source od_min) every
    5 min. Never touches Convex. Results land in ``self.out`` (read by Collector.write)."""

    def __init__(self, factory, settings) -> None:  # noqa: ANN001
        super().__init__(daemon=True, name="opt-worker")
        self.factory, self.settings = factory, settings
        self.lock = threading.Lock()
        self.out: dict = {}
        self.ndx_cache: dict[str, list[dict]] = {}       # expiration -> contracts
        # 2026-12-17: timers start long ago (not 0.0), so every pull is due on the first tick even on a machine
        # up < 5 min (time.monotonic() = uptime; 0.0 made the NDX week pull wait and the test flaky on a fresh box)
        self.t_front = self.t_week = self.t_bank = self.t_spx = self.t_spxw = -1e12
        self.spx_week: dict | None = None
        self.od = None
        self.exps: list[date] = []
        self.exps_day: date | None = None

    def run(self) -> None:
        while eastern_now().time() < STOP_AT:
            try:
                self.tick()
            except Exception as exc:  # one bad pull must not stop the tab; log and carry on
                log(f"options worker: {type(exc).__name__}: {str(exc)[:200]}")
            time.sleep(2)

    def tick(self) -> None:
        mono, now = time.monotonic(), eastern_now()
        if mono - self.t_spx >= SPX_S:
            self.t_spx = mono
            try:
                live = json.load(open(LIVE, encoding="utf-8"))
                spx = ol.spx_from_live(live, now)
            except (OSError, ValueError) as exc:
                spx = {"found": False, "why": type(exc).__name__}
            if spx.get("found") and self.factory is not None and mono - self.t_spxw >= SPX_WEEK_S:
                self.t_spxw = mono
                try:
                    with self.factory() as s:
                        self.spx_week = ol.spx_week_from_db(s, float(spx["spot"]), now)
                except Exception as exc:  # the database is a bonus here: keep the live.json week book on failure
                    log(f"spx week from bank: {type(exc).__name__}: {str(exc)[:160]}")
                    self.spx_week = None
            if spx.get("found") and self.spx_week:
                spx["week"] = self.spx_week      # OI only since 12/21 (D7), IV of the minute; else live.json's OI-only week stays
            with self.lock:
                self.out["SPX"] = spx
        if not (NDX_OPEN <= now.time() <= NDX_CLOSE):
            return
        if self.od is None:
            from trading_intel.clients.optionsdata import OptionsDataClient
            self.od = OptionsDataClient(self.settings)
        front_due, week_due = mono - self.t_front >= NDX_FRONT_S, mono - self.t_week >= NDX_WEEK_S
        if not (front_due or week_due):
            return
        from trading_intel.clients.optionsdata import contracts
        if self.exps_day != now.date():                    # expiry list once a day (one call)
            self.exps = self.od.expirations("NDX")
            self.exps_day = now.date()
        exps = [e for e in self.exps if now.date() <= e <= now.date() + timedelta(days=7)]
        spot = ol.front_forward([c for v in self.ndx_cache.values() for c in v])
        lo, hi = (spot * 0.94, spot * 1.06) if spot else (None, None)
        want = exps[:2] if front_due else []
        if week_due:
            want = exps
        for e in want:
            rows = self.od.chain("NDX", e, lo, hi)
            self.ndx_cache[e.isoformat()] = list(contracts(rows).values())
            time.sleep(1.0)                                # stay under the 1-per-second burst limit
        self.ndx_cache = {k: v for k, v in self.ndx_cache.items() if date.fromisoformat(k) >= now.date()}
        if front_due:
            self.t_front = mono
        if week_due:
            self.t_week = mono
        self._ndx_levels(now)
        if mono - self.t_bank >= NDX_BANK_S:
            self.t_bank = mono
            self._bank(now, exps[:2])

    def _ndx_levels(self, now: datetime) -> None:
        allc = [c for v in self.ndx_cache.values() for c in v]
        spot = ol.front_forward(allc)
        if not spot:
            return
        front = min(self.ndx_cache) if self.ndx_cache else None
        zero = ol.book(ol.ndx_cons(self.ndx_cache.get(front, [])), spot)
        zero["book"] = f"nearest expiry {front}, OI + today's volume"
        week = ol.book(ol.ndx_cons(allc), spot, use_vol=False)       # 2026-12-21: OI only (Mithil)
        week["book"] = "expiries to 7 days, open interest only"
        with self.lock:
            self.out["NDX"] = {"found": True, "asof": now.strftime("%Y-%m-%d %H:%M:%S"), "spot": round(spot, 2),
                               "age_s": ol.newest_quote_age(self.ndx_cache.get(front, []), time.time()),
                               "zero": zero, "week": week, "source": "optionsdata.ai"}

    def _bank(self, now: datetime, exps: list[date]) -> None:
        """Raw rows (rule 8): NDX contracts within ±5% of the forward, 0DTE + next expiry -> greeks_chain od_min."""
        allc = [c for e in exps for c in self.ndx_cache.get(e.isoformat(), [])]
        spot = ol.front_forward(allc)
        if not spot:
            return
        ts = now.replace(second=0, microsecond=0)
        rows = []
        for c in allc:
            k = c.get("strike")
            if not k or abs(k / spot - 1) > 0.05 or c.get("right") not in ("C", "P"):
                continue
            rows.append({"symbol": "NDX", "ts": ts, "source": "od_min", "root": (c.get("root") or "")[:8],
                         "expiry": date.fromisoformat(str(c["expiration"])), "strike": k, "cp": c["right"],
                         "oi": int(c["oi"]) if c.get("oi") is not None else None,
                         "volume": int(c["volume"]) if c.get("volume") is not None else None,
                         "delta": c.get("delta"), "gamma": c.get("gamma"), "iv": c.get("iv"), "spot": round(spot, 2),
                         "bid": c.get("bid"), "ask": c.get("ask"), "ingested_at": eastern_now()})
        if rows:
            with self.factory() as s:
                upsert(s, GreeksChain, rows, ["symbol", "ts", "source", "root", "expiry", "strike", "cp"])

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.out)


class Collector:
    def __init__(self, factory) -> None:  # noqa: ANN001
        self.factory = factory
        self.books = {s: et.SecondBook(s) for s in SYMS}
        self.bars: dict[str, dict[datetime, dict]] = {s: {} for s in SYMS}
        self.secs: dict[str, list[dict]] = {s: [] for s in SYMS}
        self.pend_secs: list[dict] = []
        self.pend_bars: list[dict] = []
        self.status = "starting"
        self.last_write = 0.0
        self.n_secs = 0
        self.worker: OptionsWorker | None = None
        self.absorb = {s: wa.Detector(s) for s in SYMS}      # absorption alert (12/18: at auction levels)
        self.levels: dict[str, list[dict]] = {s: [] for s in SYMS}
        self._read_mt = 0.0
        self.tg = None

    # ── DB ──────────────────────────────────────────────────────────────────────────────────────────────
    def load_today(self) -> None:
        t0 = et.session_start(eastern_now().date())
        with self.factory() as s:
            for b in s.execute(select(Bars1m).where(Bars1m.source == "schwab", Bars1m.symbol.in_(SYMS),
                                                    Bars1m.ts >= t0)).scalars():
                self.bars[b.symbol][b.ts] = {"symbol": b.symbol, "ts": b.ts, "source": "schwab", "open": b.open,
                                             "high": b.high, "low": b.low, "close": b.close, "volume": b.volume}
            for r in s.execute(select(FuturesL1s).where(FuturesL1s.source == "schwab", FuturesL1s.symbol.in_(SYMS),
                                                        FuturesL1s.ts >= t0).order_by(FuturesL1s.ts)).scalars():
                self.secs[r.symbol].append({"symbol": r.symbol, "ts": r.ts, **{c: getattr(r, c) for c in L1_COLS}})
        log("loaded today: " + ", ".join(f"{s} {len(self.bars[s])} bars / {len(self.secs[s])} seconds" for s in SYMS))
        try:                           # 2026-12-18: normal 5-min volume / range by time of day from bars_15m (20 sessions)
            from trading_intel.auction.context import load_bars
            with self.factory() as s:
                for sym in SYMS:
                    today = eastern_now().date()
                    norm = wa.normal_5m(load_bars(s, sym, datetime.combine(today - timedelta(days=45), dtime(0))), today)
                    self.absorb[sym] = wa.Detector(sym, normal=norm)
                    log(f"absorption {sym}: normal volume from {norm['days']} sessions, {len(norm['vol'])} slots")
        except Exception as exc:  # no normals -> the detector stays quiet (no effort check possible); log it
            log(f"absorption normals not loaded: {type(exc).__name__}: {str(exc)[:160]}")
        try:                           # absorption events already alerted today: shown again, never re-sent
            with self.factory() as s:
                for sig in s.execute(select(Signal).where(Signal.signal_type == wa.SIGNAL_TYPE, Signal.ts >= t0)
                                     .order_by(Signal.ts)).scalars():
                    det = self.absorb.get(sig.symbol)
                    if det is not None and sig.payload:
                        det.events.append(dict(sig.payload))
                        det.seen.extend(wa.seen_from_rows([sig.payload]))
        except Exception as exc:  # never stop the stream over the alert history; log it
            log(f"absorption history not loaded: {type(exc).__name__}: {str(exc)[:160]}")

    def save(self) -> None:
        if not (self.pend_secs or self.pend_bars):
            return
        now = eastern_now()
        secs = [dict(r, ingested_at=now) for r in self.pend_secs]
        bars = list({(b["symbol"], b["ts"]): b for b in self.pend_bars}.values())
        with self.factory() as s:
            upsert(s, FuturesL1s, secs, ["symbol", "ts", "source"], chunk=2000)
            upsert(s, Bars1m, bars, ["symbol", "ts", "source"], chunk=2000)
        self.pend_secs, self.pend_bars = [], []

    # ── Schwab ──────────────────────────────────────────────────────────────────────────────────────────
    def backfill(self, http: httpx.Client, token: str) -> None:
        for k in KEYS:
            rows = ss.price_history_1m(http, token, k)
            for r in rows:
                self.bars[r["symbol"]][r["ts"]] = r
            self.pend_bars.extend(rows)
            log(f"history {k}: {len(rows)} bars")
        for k in EQ_KEYS:          # optional: a failure here never stops ES / NQ
            try:
                rows = ss.equity_history_1m(http, token, k)
                self.pend_bars.extend(rows)
                log(f"history {k}: {len(rows)} bars (stock)")
            except Exception as exc:  # noqa: BLE001
                log(f"history {k} (stock) failed: {type(exc).__name__}: {str(exc)[:120]}")

    async def on_events(self, evs: list[dict]) -> bool:
        now = eastern_now()
        sec = now.replace(microsecond=0)
        for e in evs:
            if e["kind"] == "l1" and e["symbol"] in self.books:
                self.books[e["symbol"]].on_l1(e["fields"], sec)
            elif e["kind"] == "bar" and e["row"]["symbol"] in self.bars:
                self.bars[e["row"]["symbol"]][e["row"]["ts"]] = e["row"]
                self.pend_bars.append(e["row"])
            elif e["kind"] == "eqbar":
                self.pend_bars.append(e["row"])
                self.n_eq_bars = getattr(self, "n_eq_bars", 0) + 1
            elif e["kind"] == "optional_refused":
                log(f"Schwab refused {e['service']} (code {e['code']}) - stock bars off, ES / NQ unaffected")
        self._flush(sec)
        if time.monotonic() - self.last_write >= WRITE_S:
            self.status = "live"
            self.write(now)
        return now.time() < STOP_AT

    def _flush(self, before: datetime | None) -> None:
        for s, b in self.books.items():
            rows = b.flush(before)
            self.secs[s].extend(rows)
            self.pend_secs.extend(rows)
            self.n_secs += len(rows)

    # ── output ──────────────────────────────────────────────────────────────────────────────────────────
    def write(self, now: datetime) -> None:
        self.last_write = time.monotonic()
        try:
            self.save()
        except Exception as exc:  # DB hiccup: keep the rows, try again next write; never silent
            log(f"DB write failed (kept for retry): {type(exc).__name__}: {str(exc)[:160]}")
        payload = et.build_live({s: (list(self.bars[s].values()), self.secs[s]) for s in SYMS}, now, self.status)
        opt = self.worker.snapshot() if self.worker else {}
        payload["opt"] = opt
        payload["basis"] = basis(payload["symbols"], opt)
        payload["absorb"] = self.absorption(now, opt, payload["basis"])
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, separators=(",", ":"), allow_nan=False)
        os.replace(tmp, OUT)

    def absorption(self, now: datetime, opt: dict, bas: dict) -> dict:
        """Run the detector for ES and NQ; each new event -> signals row + Telegram (in the background)."""
        out = {}
        for sym, det in self.absorb.items():
            try:
                evs = det.step(self.secs[sym], now, self.auction_levels(sym, now))
            except Exception as exc:  # the detector must never stop the stream; log and carry on
                log(f"absorption {sym}: {type(exc).__name__}: {str(exc)[:200]}")
                evs = []
            for ev in evs:
                self.alert(ev)
            out[sym] = det.status()
        return out

    def auction_levels(self, sym: str, now: datetime) -> list[dict]:
        """Today's auction levels (data/auction_read.json, built 08:10) on the future; re-read when the file changes."""
        path = os.path.join(DASH, "auction_read.json")
        try:
            mt = os.path.getmtime(path)
            if mt != self._read_mt:
                with open(path, encoding="utf-8") as f:
                    read = json.load(f)
                self.levels = {s: wa.levels_from_read(read, s, now.date()) for s in SYMS}
                self._read_mt = mt
                log("absorption levels: " + ", ".join(f"{s} {len(v)}" for s, v in self.levels.items()))
        except (OSError, ValueError) as exc:
            log(f"auction_read.json not read: {type(exc).__name__}: {str(exc)[:120]}")
        return self.levels.get(sym) or []

    def alert(self, ev: dict) -> None:
        text = wa.alert_text(ev, wa.INDEX[ev["symbol"]])
        log("ABSORPTION " + text.replace("\n", " | "))
        try:
            with self.factory() as s:
                wa.record(s, ev)
                s.commit()
        except Exception as exc:  # DB hiccup: the alert still goes out; never silent
            log(f"absorption signal write failed: {type(exc).__name__}: {str(exc)[:160]}")
        if ev["symbol"] not in wa.TELEGRAM_SYMS:      # 12/18: NQ is shown + saved, not messaged (replay 1 of 5)
            return
        if self.tg is None:
            from trading_intel.clients.telegram import TelegramClient
            self.tg = TelegramClient(get_settings())
        threading.Thread(target=self.tg.send_message, args=(text,), daemon=True).start()

    def close(self, why: str) -> None:
        self._flush(None)
        self.status = why
        self.write(eastern_now())


def basis(syms: dict, opt: dict) -> dict:
    """Future minus index (ES - SPX, NQ - NDX) from the newest prices - the page's "map to futures" shift."""
    out = {}
    for fut, idx in (("ES", "SPX"), ("NQ", "NDX")):
        f, i = (syms.get(fut) or {}).get("last"), (opt.get(idx) or {}).get("spot")
        out[fut] = round(f - i, 2) if f and i else None
    return out


def copy_page() -> None:
    """scripts/cvxmap/auction_live_page.html -> data/auction_live.html (the cockpit Auction tab's frame)."""
    try:
        shutil.copyfile(PAGE_SRC, PAGE_OUT)
    except OSError as exc:
        log(f"page copy failed: {exc}")


def run(once: bool = False) -> int:
    copy_page()                                   # the Auction tab page, even on days the stream does not run
    now = eastern_now()
    if not is_trading_session(now.date()) or now.time() >= STOP_AT:
        log("es_stream: not a trading session or after 17:00 - nothing to do")
        return 0
    settings = get_settings()
    col = Collector(make_session_factory(settings))
    col.load_today()
    col.worker = OptionsWorker(col.factory, settings)
    col.worker.start()
    stop_at = time.monotonic() + 20 if once else None
    delay = 5.0
    with httpx.Client() as http:
        auth = SchwabAuth(settings.SCHWAB_APP_KEY, settings.SCHWAB_APP_SECRET.get_secret_value(),
                          settings.SCHWAB_CALLBACK_URL, settings.SCHWAB_TOKEN_PATH, http=http)

        async def gate(evs: list[dict]) -> bool:
            go = await col.on_events(evs)
            return go and (stop_at is None or time.monotonic() < stop_at)

        while eastern_now().time() < STOP_AT:
            try:
                token = auth.access_token()
                si = ss.streamer_info(http, token)
                col.backfill(http, token)
                col.status = "connecting"
                col.write(eastern_now())
                log("stream: connecting")
                asyncio.run(ss.stream(si, token, KEYS, gate, eq_keys=EQ_KEYS))
                if once or eastern_now().time() >= STOP_AT:
                    break
                delay = 5.0
            except SchwabAuthError as exc:
                col.status = "Schwab login needed (phone link)" if exc.needs_login else "Schwab token problem"
                log(f"auth: {exc} - retry in 5 min")
                col.write(eastern_now())
                if once:
                    break
                time.sleep(300)
            except Exception as exc:  # socket drop / refused / timeout: log, back off, reconnect (never silent)
                col.status = f"reconnecting ({type(exc).__name__})"
                log(f"stream error {type(exc).__name__}: {str(exc)[:200]} - retry in {delay:.0f} s")
                log(traceback.format_exc(limit=3).replace("\n", " | ")[:600])
                col.write(eastern_now())
                if once:
                    break
                time.sleep(delay)
                delay = min(delay * 2, 120.0)
    col.close("closed (17:00)" if not once else "test run")
    log(f"es_stream: done, {col.n_secs} seconds written this run, {getattr(col, 'n_eq_bars', 0)} stock bars streamed")
    if once:
        js = json.load(open(OUT, encoding="utf-8"))
        for s, b in js["symbols"].items():
            print(s, {k: b[k] for k in ("last", "day_vol", "cvd", "split_from", "onh", "onl")},
                  "rth VA", (b["rth"] or {}).get("val"), (b["rth"] or {}).get("poc"), (b["rth"] or {}).get("vah"))
    return 0


if __name__ == "__main__":
    sys.exit(run(once="--once" in sys.argv))
