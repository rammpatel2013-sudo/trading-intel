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
import sys
import time
import traceback
from datetime import datetime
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
from trading_intel.memory.db import make_session_factory  # noqa: E402
from trading_intel.memory.models_flow import Bars1m, FuturesL1s  # noqa: E402
from trading_intel.timeutils import eastern_now, is_trading_session  # noqa: E402

KEYS = ["/ES", "/NQ"]
SYMS = [ss.our_symbol(k) for k in KEYS]
STOP_AT = dtime(17, 0)
WRITE_S = 5.0
OUT = os.path.join(DASH, "es_live.json")
LOGF = os.path.join(DASH, "es_stream.log")
L1_COLS = ("last", "bid", "ask", "bid_size", "ask_size", "total_volume", "vol", "buy_vol", "sell_vol", "n_updates")


def log(msg: str) -> None:
    line = f"{eastern_now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        with open(LOGF, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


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

    async def on_events(self, evs: list[dict]) -> bool:
        now = eastern_now()
        sec = now.replace(microsecond=0)
        for e in evs:
            if e["kind"] == "l1" and e["symbol"] in self.books:
                self.books[e["symbol"]].on_l1(e["fields"], sec)
            elif e["kind"] == "bar" and e["row"]["symbol"] in self.bars:
                self.bars[e["row"]["symbol"]][e["row"]["ts"]] = e["row"]
                self.pend_bars.append(e["row"])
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
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, separators=(",", ":"), allow_nan=False)
        os.replace(tmp, OUT)

    def close(self, why: str) -> None:
        self._flush(None)
        self.status = why
        self.write(eastern_now())


def run(once: bool = False) -> int:
    now = eastern_now()
    if not is_trading_session(now.date()) or now.time() >= STOP_AT:
        log("es_stream: not a trading session or after 17:00 - nothing to do")
        return 0
    settings = get_settings()
    col = Collector(make_session_factory(settings))
    col.load_today()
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
                asyncio.run(ss.stream(si, token, KEYS, gate))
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
    log(f"es_stream: done, {col.n_secs} seconds written this run")
    if once:
        js = json.load(open(OUT, encoding="utf-8"))
        for s, b in js["symbols"].items():
            print(s, {k: b[k] for k in ("last", "day_vol", "cvd", "split_from", "onh", "onl")},
                  "rth VA", (b["rth"] or {}).get("val"), (b["rth"] or {}).get("poc"), (b["rth"] or {}).get("vah"))
    return 0


if __name__ == "__main__":
    sys.exit(run(once="--once" in sys.argv))
