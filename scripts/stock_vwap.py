#!/usr/bin/env python3
"""stock_vwap.py - created 2026-12-21. Anchored VWAP for every stock: daily lines, 4-hour turn, swing list, picture.

Mithil 12/21 05:27: "vwap: i want this on daily and 4 hr to find stock for swing trade. it should be for all stock, just
like stock NOW we did in stock chanel".

  scan()     nightly, called at the end of stock_feed.py (DSM "TI compass late", no new task): every stock with a daily bar
             on the newest session -> compass_daily av_* columns (0118; no new table). Daily bars = equity_bars; 4-hour
             bars = the Stock tab files stock_feed just refreshed (names with options; the rest get the daily lines only)
  card()     one stock's picture + words, used by the Discord bot (daily + 4-hour chart on one card)
  listing()  tonight's swing list from the stored columns: type  swing  in #stocks
Maths and the honest test result: trading_intel/market/avwap.py. Nothing here posts by itself.

    python scripts/stock_vwap.py --scan [--date 2026-12-18] [--limit 200]
    python scripts/stock_vwap.py --symbol NOW          writes reports/stock_vwap/NOW.png, prints the words
    python scripts/stock_vwap.py --list
"""
# ruff: noqa: E501, ANN401
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from trading_intel.market import avwap as A  # noqa: E402

DIR = Path(os.environ.get("STOCK_FEED_DIR") or HERE / "cvxmap" / "data" / "stock")
OUT = REPO / "reports" / "stock_vwap"
SPAN, CHUNK = 380, 400            # calendar days of daily bars (252 sessions + the prior year's end), names per pass


def daily_bars(s: Any, syms: Sequence[str], day: date) -> dict[str, list]:
    from sqlalchemy import select

    from trading_intel.memory.models_equity import EquityBar as B

    out: dict[str, list] = {}
    q = (select(B.symbol, B.date, B.open, B.high, B.low, B.close, B.volume)
         .where(B.symbol.in_(list(syms)), B.date > day - timedelta(days=SPAN), B.date <= day).order_by(B.symbol, B.date))
    for sym, d, o, h, lo, c, v in s.execute(q):
        if None not in (h, lo, c):
            out.setdefault(sym, []).append([d.isoformat(), float(o or c), float(h), float(lo), float(c), float(v or 0)])
    return out


def h4_file(sym: str) -> list:
    """The 4-hour bars the Stock tab keeps ([] when the name has none)."""
    try:
        rows = json.loads((DIR / f"{sym}.json").read_text(encoding="utf-8")).get("h4") or []
    except (OSError, ValueError):
        return []
    return [b for b in rows if None not in b]


def h4_live(settings: Any, sym: str, day: date) -> list:
    """Fresh 4-hour bars for one stock (one CVForge call); the file's bars when the call fails."""
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.errors import TradingIntelError

    try:
        rows = CVForgeClient(settings, timeout=20).fmp("historical-chart/4hour", {
            "symbol": sym.replace(".", "-"), "from": (day - timedelta(days=100)).isoformat(), "to": day.isoformat()})
        got = sorted([str(x["date"])[:16], float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]), float(x.get("volume") or 0)]
                     for x in rows or [] if x.get("close"))
        return got or h4_file(sym)
    except (TradingIntelError, KeyError, TypeError, ValueError) as exc:
        print(f"stock_vwap.h4 {sym} {type(exc).__name__}: {str(exc)[:100]}", flush=True)
        return h4_file(sym)


def scan(sf: Callable, day: date | None = None, *, limit: int | None = None) -> dict[str, int]:
    """Fill the av_* columns for every stock with a daily bar on ``day`` (safe to run again)."""
    from sqlalchemy import func, select

    from trading_intel.equity.store import _ins
    from trading_intel.memory.models_compass import CompassDaily as C
    from trading_intel.memory.models_equity import EquityBar as B

    t0 = time.time()
    tally: Counter = Counter()
    with sf() as s:
        day = day or s.execute(select(func.max(C.date)).where(C.close.is_not(None))).scalar()
        names = sorted(x for (x,) in s.execute(select(B.symbol).where(B.date == day, B.close > 0)) if not x.startswith("^"))[:limit]
        for i in range(0, len(names), CHUNK):
            part = names[i:i + CHUNK]
            rows = []
            for sym, bars in daily_bars(s, part, day).items():
                r = A.read(bars, h4_file(sym))
                if not r.lines:
                    continue
                rows.append({"symbol": sym, "date": day, **A.columns(r)})
                tally[r.state] += 1
                tally["with_4h"] += r.has_h4
            if rows:
                st = _ins(s)(C).values(rows)
                keep = [k for k in rows[0] if k not in ("symbol", "date")]
                s.execute(st.on_conflict_do_update(index_elements=["symbol", "date"], set_={k: st.excluded[k] for k in keep}))
                s.commit()
                tally["rows"] += len(rows)
    print(f"stock_vwap.done day={day} {dict(tally)} s={time.time() - t0:.0f}", flush=True)
    return dict(tally)


def stored(s: Any, day: date | None = None) -> tuple[date | None, list[dict]]:
    """The newest scanned session and its TURN rows."""
    from sqlalchemy import func, select

    from trading_intel.memory.models_compass import CompassDaily as C
    from trading_intel.memory.models_equity import EquityBar as B
    from trading_intel.memory.models_equity import EquityProfile as P

    day = day or s.execute(select(func.max(C.date)).where(C.av_state.is_not(None))).scalar()
    if not day:
        return None, []
    q = (select(C.symbol, B.close, C.av_state, C.av_n, C.av_stop, C.av_5up, C.tc_dv20.label("dv20"), C.tc_above200.label("above200"), P.is_etf)
         .join(B, (B.symbol == C.symbol) & (B.date == C.date)).outerjoin(P, P.symbol == C.symbol).where(C.date == day, C.av_state == "TURN"))
    return day, [dict(r._mapping) for r in s.execute(q)]


def listing(s: Any, day: date | None = None) -> str:
    """Discord words for  swing."""
    day, rows = stored(s, day)
    if not day:
        return "No VWAP scan stored yet. It runs in the evening."
    best = A.pick(rows)
    head = f"**VWAP swing list · {day:%b} {day.day} close**\nTurned up off a line on the 4-hour chart: {len(rows)} of all stocks. "
    if not best:
        return head + "None passed the filters (2+ rising lines, above the 200-day, 5-day average up, $20M+ a day, stop within 10%)."
    lines = [f"**{x['symbol']}** {x['close']:,.2f} · {x['av_n']} lines · wrong under {x['av_stop']:,.2f} ({100 * x['risk']:.1f}% below)" for x in best]
    return (head + f"Best {len(best)}: 2+ rising lines, above the 200-day, 5-day average up, $20M+ a day, stop within 10%.\n" + "\n".join(lines)
            + "\nType a ticker to see its daily and 4-hour picture.\n_A place to look, not a buy signal: in our 2024-26 test these beat the average stock 48% of the time._")


def card(sf: Callable, settings: Any, sym: str, *, live: bool = True) -> dict[str, Any] | None:
    """{'text', 'pngs'} for one stock, or None when we hold no daily bars for it."""
    from sqlalchemy import func, select

    from trading_intel.memory.models_equity import EquityBar as B
    from trading_intel.report_pages import fear_kit, vwap_card

    with sf() as s:
        key = next((q for q in dict.fromkeys((sym, sym.replace(".", "-"))) if s.execute(select(func.max(B.date)).where(B.symbol == q)).scalar()), None)
        if not key:
            return None
        day = s.execute(select(func.max(B.date)).where(B.symbol == key)).scalar()
        bars = daily_bars(s, [key], day).get(key) or []
    h4 = h4_live(settings, key, day) if live else h4_file(key)
    r = A.read(bars, h4)
    if not r.lines:
        return {"text": f"{sym}: too little price history for the VWAP picture.", "pngs": []}
    pngs, notes = fear_kit.shoot([(f"{key}_vwap", vwap_card.page(sym, bars, h4, r))], OUT)
    if notes:
        print(f"stock_vwap.card {sym} {notes}", flush=True)
    return {"text": f"VWAP: {vwap_card.words(sym, r)[1]}", "pngs": pngs}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--symbol")
    ap.add_argument("--date", type=date.fromisoformat)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    st = get_settings()
    sf = make_session_factory(st)
    if a.scan:
        scan(sf, a.date, limit=a.limit)
    if a.list:
        with sf() as s:
            print(listing(s, a.date))
    if a.symbol:
        res = card(sf, st, a.symbol.upper())
        print(res["text"] if res else f"{a.symbol}: no daily bars", *(res["pngs"] if res else []))
    return 0


if __name__ == "__main__":
    sys.exit(main())
