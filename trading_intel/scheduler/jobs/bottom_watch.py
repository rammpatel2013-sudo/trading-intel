"""bottom_watch - created 2026-12-19. Nightly SPX bottom watch -> signals row + 2 cards to Discord "signal".

Mithil 12/19 ("yes"): Lakha's tell (fear up, but same-strike option prices and put skew stop rising) + VVIX as a
helper, read as WATCH -> WAIT while it keeps firing -> BUY on a close above the 5-day average or the 3-day high ->
CUT if it fires again. Rules + record: trading_intel/strategies/bottom_watch.py, doc
claude/lakha-fixed-strike-skew-test-20261219.md.

Each evening (chained in front of the one_read 19:05 run, so the story read carries tonight's line):
  1. SPX closes (equity_bars, 260 sessions: window + 200-day) and VIX / VVIX closes (vix_data).
  2. CVForge daily closes of the SPX monthly options (/mas bars) for the expiries that cover the last WINDOW sessions
     -> the same 30-day surface the test used (vol/fixed_strike_surface.py). ~900 contracts, throttled ~8/s.
  3. features + steps over the window (no stored state: the window is replayed every night).
  4. one signals row BOTTOM_WATCH per session (re-runs update it) -> the story read and the morning page read it.
  5. Only when tonight has an event (watch / wait / buy / cut / done / expire): two cards (reports/bottom_watch/)
     + a 3-line message to the channel of post ``bottom_watch`` (post_routes), once per session (payload "posted").
No new table, no new DSM task. Before 16:00 ET it does nothing (the 08:15 one_read run shares the task).

    python -m trading_intel.scheduler.jobs.bottom_watch [--date 2026-12-18] [--no-discord] [--force] [--repost]
                                                        [--post-status]   (post the cards even with no event)
"""
from __future__ import annotations

import argparse
import sys
import threading
import time as _time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog

from trading_intel.strategies import bottom_watch as bw
from trading_intel.timeutils import eastern_now
from trading_intel.vol import fixed_strike_surface as fss

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "bottom_watch"
WINDOW = 80          # sessions replayed each night (a watch + a trade last at most ~45)
STEP = 25.0          # SPX strike grid (points)
RATE_S = 0.125       # one CVForge call per 0.125 s across all threads (~480/min; their cap is 830/min)


# ---------------------------------------------------------------- DB reads
def load_closes(session: Any, upto: date, n: int = 260) -> dict[date, float]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models_equity import EquityBar

    rows = session.execute(select(EquityBar.date, EquityBar.close).where(EquityBar.symbol == "SPX",
                                                                         EquityBar.date <= upto)
                           .order_by(EquityBar.date.desc()).limit(n)).all()
    out = {r.date: float(r.close) for r in reversed(rows) if r.close is not None and r.date.weekday() < 5}
    # 2026-12-22: tonight's row reaches equity_bars after this 19:03 run -> the house close order, or today was skipped
    from trading_intel.positions.book_data import close_on
    from trading_intel.timeutils import is_trading_session

    if out and upto not in out and is_trading_session(upto) and (c := close_on(session, upto)):
        out[upto] = c
    return out


def load_vix(session: Any, since: date, upto: date) -> tuple[dict[date, float], dict[date, float]]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import VixData

    rows = session.execute(select(VixData.date, VixData.vix, VixData.vvix)
                           .where(VixData.date >= since, VixData.date <= upto)).all()
    return ({r.date: float(r.vix) for r in rows if r.vix is not None},
            {r.date: float(r.vvix) for r in rows if r.vvix is not None})


# ---------------------------------------------------------------- CVForge option closes
def third_friday(y: int, m: int) -> date:
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def expiries_for(days: list[date]) -> list[date]:
    """Monthly expiries with 5-70 days left on at least one window day."""
    out, y, m = [], days[0].year, days[0].month
    while True:
        e = third_friday(y, m)
        if e > days[-1] + timedelta(days=fss.DTE_MAX):
            return out
        if any(fss.DTE_MIN <= (e - d).days <= fss.DTE_MAX for d in days):
            out.append(e)
        m += 1
        if m > 12:
            y, m = y + 1, 1


def ticker(expiry: date, cp: str, strike: float) -> str:
    return f"O:SPX{expiry:%y%m%d}{cp}{int(round(strike * 1000)):08d}"


class Puller:
    """Threaded, throttled /mas daily bars through the CVForge client (rule 1: vendor calls stay in clients/)."""

    def __init__(self, client: Any, workers: int = 6) -> None:  # noqa: ANN401
        self.client, self.workers = client, workers
        self._lock, self._next = threading.Lock(), 0.0
        self.calls = self.failed = 0

    def _wait(self) -> None:
        with self._lock:
            now = _time.monotonic()
            at = max(now, self._next)
            self._next = at + RATE_S
        if at > now:
            _time.sleep(at - now)

    def bars(self, tk: str, frm: date, to: date) -> list[dict[str, Any]] | None:
        import pandas as pd

        for attempt in range(3):
            self._wait()
            self.calls += 1
            try:
                df = self.client.aggs(tk, frm=frm.isoformat(), to=to.isoformat(), adjusted=False)
            except Exception:  # noqa: BLE001 - vendor hiccup: retry, then skip the contract
                _time.sleep(1.0 * (attempt + 1))
                continue
            if df is None or df.empty or "t" not in df.columns:
                return []
            days = pd.to_datetime(df["t"], unit="ms", utc=True).dt.tz_convert("America/New_York").dt.date
            return [{"day": d, "close": float(c), "volume": float(v or 0)} for d, c, v in
                    zip(days, df["c"], df.get("v", [0] * len(df)), strict=False)]
        self.failed += 1
        return None

    def expiry(self, expiry: date, days: list[date], close: dict[date, float]) -> tuple[date, list[dict[str, Any]]]:
        w = [d for d in days if fss.DTE_MIN <= (expiry - d).days <= fss.DTE_MAX and d in close]
        if not w:
            return expiry, []
        lo, hi = min(close[d] for d in w), max(close[d] for d in w)
        frm, to = w[0], w[-1]
        used = expiry
        atm = round(close[w[0]] / STEP) * STEP
        if not self.bars(ticker(expiry, "P", atm), frm, to):          # holiday Friday -> Thursday expiry
            alt = expiry - timedelta(days=1)
            if self.bars(ticker(alt, "P", atm), frm, to):
                used = alt
        grid = [("P", k) for k in _rng(0.80 * lo, 1.03 * hi)] + [("C", k) for k in _rng(0.97 * lo, 1.10 * hi)]
        with ThreadPoolExecutor(self.workers) as ex:
            res = list(ex.map(lambda j: (j, self.bars(ticker(used, j[0], j[1]), frm, to)), grid))
        rows = [{"cp": cp, "strike": k, **b} for (cp, k), bs in res for b in (bs or [])]
        return used, rows


def _rng(a: float, b: float) -> list[float]:
    k, out = (a // STEP) * STEP, []
    while k <= b + STEP:
        out.append(k)
        k += STEP
    return out


# ---------------------------------------------------------------- build
def compute(closes: dict[date, float], vix: dict[date, float], vvix: dict[date, float],
            bars: dict[date, list[dict[str, Any]]]) -> dict[str, Any]:
    closes = {d: c for d, c in closes.items() if d.weekday() < 5}   # a vendor weekend row would shift the 5 days
    days = list(closes)[-WINDOW:]
    surf = fss.daily_cm(bars, {d: closes[d] for d in days})
    cm = {d: v["cm"] for d, v in surf.items()}
    fs5: dict[date, float | None] = {}
    for i, d in enumerate(days):
        if i < 5 or d not in surf or days[i - 5] not in surf:
            continue
        k0 = closes[days[i - 5]]
        a = fss.fixed_strike_iv(surf[days[i - 5]]["surfs"], k0)
        b = fss.fixed_strike_iv(surf[d]["surfs"], k0)
        fs5[d] = None if a is None or b is None else b - a
    rows = bw.features(days, closes, vix, vvix, cm, fs5)
    allc = list(closes.values())
    ma200 = sum(allc[-200:]) / 200 if len(allc) >= 200 else None
    st = bw.walk(rows)
    p = bw.payload(rows, st, ma200)
    p["coverage"] = {"days": len(days), "surface_days": len(cm), "fs5_days": sum(v is not None for v in fs5.values())}
    return p


def run(args: argparse.Namespace) -> dict[str, Any]:
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    now = eastern_now().replace(tzinfo=None)
    if not args.force and not args.date and now.time() < time(16, 0):
        print("bottom_watch: before 16:00 ET - nothing to do (evening job)")
        return {}
    settings = get_settings()
    upto = date.fromisoformat(args.date) if args.date else now.date()
    with make_session_factory(settings)() as s:
        closes = load_closes(s, upto)
        if len(closes) < WINDOW:
            print(f"bottom_watch: only {len(closes)} SPX closes in equity_bars - need {WINDOW}")
            return {}
        days = list(closes)[-WINDOW:]
        if not args.date:
            from trading_intel.scheduler.jobs import vix_snapshot   # 2026-12-24: 12/23 was skipped, no VIX at 16:45

            vix_snapshot.ensure(s, settings, days[-1])
        vix, vvix = load_vix(s, days[0] - timedelta(days=20), upto)
        last = days[-1]
        if last not in vix:
            raise SystemExit(f"bottom_watch: no VIX close for {last}, nothing saved")   # shows as failed, not "ok"
        client = CVForgeClient(settings)
        pull = Puller(client)
        t0 = _time.monotonic()
        bars: dict[date, list[dict[str, Any]]] = {}
        for e in expiries_for(days):
            used, rows = pull.expiry(e, days, closes)
            if rows:
                bars[used] = rows
        print(f"bottom_watch: {len(bars)} expiries, {pull.calls} CVForge calls ({pull.failed} failed) "
              f"in {_time.monotonic() - t0:.0f}s")
        p = compute(closes, vix, vvix, bars)
        if p["coverage"]["surface_days"] < WINDOW // 2:
            print(f"bottom_watch: surface on only {p['coverage']['surface_days']} days - not saved")
            return p
        row = bw.save_signal(s, p)
        posted = (row.payload or {}).get("posted")
        print(f"bottom_watch {p['day']}: state={p['state']} event={p['event']} | {p['headline']} {p['status']}")
        want = (p["event"] and (not posted or args.repost)) or args.post_status
        if want and not args.no_discord:
            from trading_intel.posts.deliver import send
            from trading_intel.report_pages.bottom_watch_card import write_cards

            _, pngs = write_cards(p, OUT)
            if send("bottom_watch", bw.discord_text(p), pngs, settings=settings):
                bw.mark_posted(s, row)
                print(f"bottom_watch: sent ({len(pngs)} cards)")
        from trading_intel.scheduler import track

        track.report(rows_attempted=1, rows_written=1)
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", help="session to build (YYYY-MM-DD); default = latest")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--force", action="store_true", help="run before 16:00 ET")
    ap.add_argument("--repost", action="store_true", help="post again even if this session was posted")
    ap.add_argument("--post-status", action="store_true", help="post the cards even on a night with no event")
    run(ap.parse_args(argv))
    return 0


if __name__ == "__main__":
    sys.exit(main())
