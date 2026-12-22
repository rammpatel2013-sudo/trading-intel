#!/usr/bin/env python3
"""stock_vwap.py - created 2026-12-21. Anchored VWAP for every stock: daily lines, 4-hour turn, swing list, picture.

Mithil 12/21 05:27: "vwap: i want this on daily and 4 hr to find stock for swing trade. it should be for all stock, just
like stock NOW we did in stock chanel".

  scan()     nightly, called at the end of stock_feed.py (DSM "TI compass late", no new task): every stock with a daily bar
             on the newest session -> compass_daily av_* columns (0118; no new table). Daily bars = equity_bars; 4-hour
             bars = the Stock tab files stock_feed just refreshed (names with options; the rest get the daily lines only)
  card()     type  swing NOW  in #stocks: that stock's daily + 4-hour bars pulled from FMP right then, the current price
             (Schwab feed, FMP's newest bar as the backup) -> tile 1 VWAP lines + 3-month volume profile; the CVForge
             option chain pulled right then -> tile 2 call / put wall, gamma / vanna flip over 21 days
             (greeks/stock_levels.py). Mithil 12/21 06:22 + 19:22. Reads no stored prices
             since 12/22 the map comes first (market/stock_map.py): options bar, price graph + trend lines, chart levels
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
from datetime import date, datetime, timedelta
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


def live_bars(settings: Any, sym: str, now: datetime) -> tuple[list, list]:
    """(daily, 4-hour) bars for one stock straight from FMP, today's unfinished bars included. Daily [] = no such stock."""
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.errors import TradingIntelError

    cv, key, day = CVForgeClient(settings, timeout=20), sym.replace(".", "-"), now.date()

    def pull(endpoint: str, back: int, cut: int) -> list:
        rows = cv.fmp(endpoint, {"symbol": key, "from": (day - timedelta(days=back)).isoformat(), "to": day.isoformat()})
        rows = rows.get("historical", []) if isinstance(rows, dict) else rows or []
        out = {str(x["date"])[:cut]: [str(x["date"])[:cut], *(float(x[q] or x["close"]) for q in ("open", "high", "low", "close")),
                                      float(x.get("volume") or 0)] for x in rows if x.get("close")}
        return [out[k] for k in sorted(out)]

    daily = pull("historical-price-eod/full", SPAN, 10)
    try:
        h4 = pull("historical-chart/4hour", 100, 16)
    except (TradingIntelError, KeyError, TypeError, ValueError) as exc:
        print(f"stock_vwap.h4 {sym} {type(exc).__name__}: {str(exc)[:100]}", flush=True)
        h4 = []
    new = [b for b in h4 if daily and b[0][:10] == day.isoformat() > daily[-1][0]]
    if new:                                     # FMP's daily row for today is not there yet: build it from the 4-hour bars
        daily.append([day.isoformat(), new[0][1], max(b[2] for b in new), min(b[3] for b in new), new[-1][4], sum(b[5] for b in new)])
    return daily, h4


def live_price(sym: str, now: datetime) -> float | None:
    """The last trade from our Schwab feed, 4 AM to 8 PM on a session day. None = use FMP's newest bar."""
    from trading_intel.clients.schwab_quotes import get_quotes
    from trading_intel.timeutils import is_trading_session

    if not is_trading_session(now.date()) or not 4 <= now.hour < 20:
        return None
    key = sym.replace(".", "/").replace("-", "/")
    return (get_quotes([key]).get(key) or {}).get("last")


def put_live(daily: list, h4: list, price: float | None, now: datetime) -> str:
    """Label of the price; during the session the current price also goes into today's two unfinished bars."""
    from trading_intel.timeutils import session_close_min

    day, clock = now.date().isoformat(), f"{now:%I:%M %p}".lstrip("0")
    today = daily[-1][0] == day
    minute, shut = now.hour * 60 + now.minute, session_close_min(now.date())
    if today and 570 <= minute < shut:
        slot = f"{day} {'09:30' if minute < 810 else '13:30'}"
        px = price or daily[-1][4]
        if h4 and h4[-1][0] < slot:             # FMP has not opened this 4-hour bar yet
            h4.append([slot, px, px, px, px, 0.0])
        for b in [daily[-1], *h4[-1:]]:
            b[2], b[3], b[4] = max(b[2], px), min(b[3], px), px
        return f"Live {clock}"
    if price:
        return f"{'After hours' if minute >= shut else 'Pre-market' if minute < 570 else 'Live'} {clock}"
    d = date.fromisoformat(daily[-1][0])
    return f"{d:%b} {d.day} close"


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
            + "\nFor the live daily + 4-hour tile type: swing NOW\n_A place to look, not a buy signal: in our 2024-26 test these beat the average stock 48% of the time._")


def card(settings: Any, sym: str, now: datetime | None = None) -> dict[str, Any]:
    """{'text', 'pngs'}: the live tile for one stock ("swing NOW"). FMP daily + 4-hour bars, current price. No database."""
    from trading_intel.report_pages import fear_kit, vwap_card
    from trading_intel.timeutils import eastern_now

    t0, now = time.time(), now or eastern_now()
    daily, h4 = live_bars(settings, sym, now)
    if not daily:
        return {"text": f"{sym}: FMP has no price bars for this ticker.", "pngs": []}
    price = live_price(sym, now)
    if price and not 0.6 < price / daily[-1][4] < 1.67:      # a split or a wrong ticker, not a move we can draw
        print(f"stock_vwap.price_ignored {sym} {price} vs {daily[-1][4]}", flush=True)
        price = None
    when = put_live(daily, h4, price, now)
    r = A.read(daily, h4, price)
    if not r.lines:
        return {"text": f"{sym}: too little price history for the VWAP picture.", "pngs": []}
    open_bar = when.startswith("Live") and r.state == "TURN" and r.turn_i == len(h4) - 1
    lv = option_levels(settings, sym, r.close, now)
    note = ""
    if lv:                          # Mithil 12/21 20:11: say where an option level sits on a VWAP / volume line
        prof = vwap_card.prof3m(daily) or {}
        note = A.lines_up_text(A.lines_up(
            {"Call wall": lv.call_wall, "Put wall": lv.put_wall, "Gamma flip": lv.gamma_flip, "Vanna flip": lv.vanna_flip},
            {**{q: x["v"] for q, x in r.lines.items()}, **{q: prof.get(q) for q in ("poc", "val", "vah")}}), vwap_card.px)
    pages = [(f"{sym}_vwap", vwap_card.page(sym, daily, h4, r, when, open_bar, note))]
    try:                            # Mithil 12/22: the map first (options + price graph + chart levels on one scale)
        from trading_intel.market import stock_map
        from trading_intel.report_pages import stock_map_card

        m = stock_map.build(sym, daily, r, lv, next_earnings(settings, sym, now.date()))
        pages.insert(0, (f"{sym}_map", stock_map_card.page(m, when)))
    except Exception as exc:  # noqa: BLE001 - the two older pictures still go out
        print(f"stock_vwap.map_failed {sym} {type(exc).__name__}: {str(exc)[:160]}", flush=True)
    if lv:
        from trading_intel.report_pages import levels_card

        pages.append((f"{sym}_levels", levels_card.page(sym, lv, when, note)))
    pngs, notes = fear_kit.shoot(pages, OUT)
    print(f"stock_vwap.card {sym} {when} price={r.close} state={r.state} h4={r.has_h4} levels={bool(lv)} s={time.time() - t0:.1f} {notes or ''}", flush=True)
    text = f"**{sym}** {vwap_card.px(r.close)} · {when}\n{vwap_card.words(sym, r, open_bar)[1]}"
    if lv:
        f = lambda v: vwap_card.px(v) if v else "none"  # noqa: E731
        text += (f"\nOptions, next 21 days ({len(lv.expiries)} expir{'y' if len(lv.expiries) == 1 else 'ies'}): call wall {f(lv.call_wall)} · put wall {f(lv.put_wall)}"
                 f" · gamma flip {f(lv.gamma_flip)} · vanna flip {f(lv.vanna_flip)}")
        if note:
            text += f"\nLines up: {note}"
    else:
        text += "\nNo listed options for this ticker, so no levels card."
    return {"text": text, "pngs": pngs}


def next_earnings(settings: Any, sym: str, day: date) -> date | None:
    """The next stored earnings date, None when there is none or the database does not answer."""
    from sqlalchemy import func, select

    try:
        from trading_intel.memory.db import make_session_factory
        from trading_intel.memory.models import EarningsEvent as E

        with make_session_factory(settings)() as s:
            return s.execute(select(func.min(E.date)).where(E.symbol == sym, E.date >= day)).scalar()
    except Exception as exc:  # noqa: BLE001 - the card says "no date stored"
        print(f"stock_vwap.earnings {type(exc).__name__}", flush=True)
        return None


def option_levels(settings: Any, sym: str, price: float, now: datetime) -> Any:
    """Call / put wall, gamma / vanna flip over the next 21 days from the CVForge chain pulled now; None = no options."""
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.errors import TradingIntelError
    from trading_intel.greeks import defs as D
    from trading_intel.greeks import stock_levels as SL

    try:
        df = CVForgeClient(settings, timeout=30).chain(sym)
    except (TradingIntelError, KeyError, TypeError, ValueError) as exc:
        print(f"stock_vwap.chain {sym} {type(exc).__name__}: {str(exc)[:100]}", flush=True)
        return None
    if df is None or df.empty:
        return None
    rate = D.LAST_RESORT
    try:
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(settings)() as s:
            rate = D.load_rate_curve(s, now.date())
    except Exception as exc:  # noqa: BLE001 - the house constant rate is close enough for levels
        print(f"stock_vwap.rate {type(exc).__name__}", flush=True)
    return SL.levels(SL.legs_from_chain(df), price, now.replace(tzinfo=None), rate)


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
        res = card(st, a.symbol.upper())
        print(res["text"], *res["pngs"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
