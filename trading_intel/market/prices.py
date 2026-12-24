"""House definition D18 - price names (2026-12-12; Mithil 16:04-16:34; called "D14" in that chat - renumbered because
D14-D17 were already the higher greeks in docs/concepts.md).

One name, one meaning for every price. The price owner (scripts/cvxmap/price_feed.py) pulls the vendors, stores
the minute bars in ``bars_1m`` (source ``price_feed``) and the day marks in ``compass_daily`` (px_*); everything
else reads prices by these names, through this module. Project doc: claude/price-names-d14-20261212.md.

Use rules (Mithil 16:18):
  * maths / calculations / anything saved = Last pull price (the price on the data pull the maths came from);
  * the main header and desktop visuals = Live price, or the Calculated live price when there is none;
  * every shown price carries its name, source and age.

Names (all Eastern; "session" = one trading day ``d``):
  live            newest trade / quote, with its age; fresh = under STALE_S (D11: 2 minutes)
  calculated_live no live price (after the close, before the open, a feed outage): last close x the futures move
                  since that close (SPX <- ES, NDX <- NQ); SPY / QQQ / stocks use their own extended-hours live
                  price when it trades, else this. Always labelled "calculated".
  last_pull       the price stamped on a data pull (e.g. the options chain once a minute) - maths only
  last_close      the previous session's official close (16:00, 13:00 on half days) - equity_bars
  todays_close    today's official close; None before the close
  open            first regular-session price at 09:30
  rth_high/low    09:30 -> the close
  night_high/low  futures 18:00 the evening before -> 09:30 (cash index = futures minus the futures-cash gap)
  pre_high/low    04:00 -> 09:30 (SPY, QQQ, stocks)
  day_high/low    night + RTH = 18:00 the evening before -> the close  [Mithil "yes" 16:06]
  post_high/low   the close -> 20:00 (stocks / ETFs; 2026-12-23, jobs/price_marks)
  ath / atl       highest / lowest regular-session price on record; ath_close / atl_close = of the daily closes
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from trading_intel.timeutils import session_close

NAMES: tuple[str, ...] = (
    "live", "calculated_live", "last_pull", "last_close", "todays_close", "open",
    "rth_high", "rth_low", "night_high", "night_low", "pre_high", "pre_low", "day_high", "day_low",
    "post_high", "post_low", "ath", "ath_close", "atl", "atl_close",
)
LABELS: dict[str, str] = {
    "live": "Live price", "calculated_live": "Calculated live price", "last_pull": "Last pull price",
    "last_close": "Last close", "todays_close": "Today's close", "open": "Open",
    "rth_high": "RTH high", "rth_low": "RTH low", "night_high": "Night high", "night_low": "Night low",
    "pre_high": "Pre-market high", "pre_low": "Pre-market low", "day_high": "Day high", "day_low": "Day low",
    "post_high": "After-hours high", "post_low": "After-hours low", "ath": "All-time high",
    "ath_close": "All-time high close", "atl": "All-time low", "atl_close": "All-time low close",
}
STALE_S = 120.0                       # D11: a live price older than 2 minutes is stale
SOURCE_ORDER = ("schwab", "cvforge", "od")   # tie-break only; the freshest fresh source wins
FUTURES_FOR = {"SPX": "ES", "NDX": "NQ", "SPY": "ES", "QQQ": "NQ"}   # what moves a cash price after hours
SCHWAB_SYM = {"SPX": "$SPX", "NDX": "$NDX"}                          # everything else: the plain ticker
DB_SOURCE = "price_feed"              # bars_1m source of the owner's minute bars (cash names)
FUT_SOURCE = "schwab"                 # bars_1m source of the ES / NQ minute bars (es_stream)

RTH_OPEN = time(9, 30)
PRE_OPEN = time(4, 0)
NIGHT_OPEN = time(18, 0)
AFTER_END = time(20, 0)


# ── session windows (naive Eastern) ─────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Windows:
    day: date
    night: tuple[datetime, datetime]
    pre: tuple[datetime, datetime]
    rth: tuple[datetime, datetime]
    whole: tuple[datetime, datetime]     # the trading day = night + RTH
    after: tuple[datetime, datetime]


def windows(d: date) -> Windows:
    """Every D18 window of session ``d``. The night starts 18:00 the calendar day before (Sunday for Monday)."""
    close = datetime.combine(d, session_close(d))
    night0 = datetime.combine(d - timedelta(days=1), NIGHT_OPEN)
    o = datetime.combine(d, RTH_OPEN)
    return Windows(
        day=d,
        night=(night0, o),
        pre=(datetime.combine(d, PRE_OPEN), o),
        rth=(o, close),
        whole=(night0, close),
        after=(close, datetime.combine(d, AFTER_END)),
    )


def in_window(ts: datetime, win: tuple[datetime, datetime]) -> bool:
    return win[0] <= ts < win[1]


# ── live price: the freshest fresh source ───────────────────────────────────────────────────────────────
def pick_live(cands: Iterable[dict[str, Any]], now: float, stale_s: float = STALE_S) -> dict[str, Any]:
    """``cands`` = [{src, px, at}] with ``at`` = the source's OWN timestamp (epoch seconds).

    Returns {px, src, age, fresh}. Fresh = px > 0 and age < ``stale_s``; the freshest fresh one wins (ties by
    SOURCE_ORDER). Nothing fresh -> the newest one we have, marked fresh=False ("stale"), or px None."""
    rows = [c for c in cands if c and isinstance(c.get("px"), (int, float)) and c["px"] > 0 and c.get("at")]
    for c in rows:
        c["age"] = max(0.0, now - float(c["at"]))
    rank = {s: i for i, s in enumerate(SOURCE_ORDER)}
    fresh = sorted((c for c in rows if c["age"] < stale_s), key=lambda c: (round(c["age"], 0), rank.get(c["src"], 9)))
    if fresh:
        c = fresh[0]
        return {"px": round(float(c["px"]), 4), "src": c["src"], "age": round(c["age"], 1), "fresh": True}
    if rows:
        c = min(rows, key=lambda c: c["age"])
        return {"px": round(float(c["px"]), 4), "src": c["src"], "age": round(c["age"], 1), "fresh": False}
    return {"px": None, "src": None, "age": None, "fresh": False}


def calculated_live(last_close: float | None, fut_now: float | None, fut_at_close: float | None) -> float | None:
    """Last close x (futures now / futures at that close). None when any input is missing."""
    if not last_close or not fut_now or not fut_at_close or fut_at_close <= 0:
        return None
    return round(last_close * fut_now / fut_at_close, 4)


def header_price(live: dict[str, Any], calc: dict[str, Any] | None, todays_close: float | None,
                 last_close: float | None) -> dict[str, Any]:
    """What the main header shows (Mithil 16:18): Live price -> Calculated live price -> today's close -> last close.

    Returns {px, name, label, src, age}."""
    if live.get("fresh") and live.get("px"):
        return {"px": live["px"], "name": "live", "label": LABELS["live"], "src": live["src"], "age": live["age"]}
    if calc and calc.get("px"):
        return {"px": calc["px"], "name": "calculated_live", "label": LABELS["calculated_live"],
                "src": calc.get("src"), "age": calc.get("age")}
    if todays_close:
        return {"px": todays_close, "name": "todays_close", "label": LABELS["todays_close"], "src": "close",
                "age": None}
    return {"px": last_close, "name": "last_close", "label": LABELS["last_close"], "src": "close", "age": None}


# ── day marks from minute bars ──────────────────────────────────────────────────────────────────────────
Bar = Sequence[Any]   # (ts, open, high, low, close)


def _hl(bars: Iterable[Bar], win: tuple[datetime, datetime]) -> tuple[float | None, float | None]:
    hs = [(b[2], b[3]) for b in bars if in_window(b[0], win) and b[2] is not None and b[3] is not None]
    if not hs:
        return None, None
    return max(h for h, _ in hs), min(lo for _, lo in hs)


def day_marks(bars: Sequence[Bar], d: date, *, fut_bars: Sequence[Bar] = (), gap: float | None = None,
              has_premarket: bool = True) -> dict[str, float | None]:
    """D18 marks of session ``d`` from one name's own minute bars (+ its futures for the night).

    ``gap`` = futures minus cash at the previous close, so a cash index's night = futures night - gap. A name with
    its own night trading passes its own bars as ``fut_bars`` and ``gap`` 0. Day high / low = night + RTH."""
    w = windows(d)
    rth = sorted((b for b in bars if in_window(b[0], w.rth)), key=lambda b: b[0])
    rh, rl = _hl(rth, w.rth)
    ph, pl = _hl(bars, w.pre) if has_premarket else (None, None)
    nh = nl = None
    if fut_bars and gap is not None:
        fh, fl = _hl(fut_bars, w.night)
        nh = round(fh - gap, 4) if fh is not None else None
        nl = round(fl - gap, 4) if fl is not None else None
    dh = max(x for x in (rh, nh, ph) if x is not None) if any(x is not None for x in (rh, nh, ph)) else None
    dl = min(x for x in (rl, nl, pl) if x is not None) if any(x is not None for x in (rl, nl, pl)) else None
    return {
        "open": rth[0][1] if rth else None,
        "rth_high": rh, "rth_low": rl,
        "pre_high": ph, "pre_low": pl,
        "night_high": nh, "night_low": nl,
        "day_high": dh, "day_low": dl,
    }


def price_at(bars: Sequence[Bar], at: datetime) -> float | None:
    """Close of the last minute bar that started before ``at`` (e.g. the futures price at the cash close)."""
    best = None
    for b in bars:
        if b[0] < at and b[4] is not None and (best is None or b[0] > best[0]):
            best = b
    return best[4] if best else None


# ── futures front month (Schwab REST wants the contract, not the root) ───────────────────────────────────
_QUARTER = {3: "H", 6: "M", 9: "U", 12: "Z"}


def _third_friday(y: int, m: int) -> date:
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def futures_front(root: str, d: date) -> str:
    """'/ESH27'-style front quarterly contract on day ``d``; rolls 8 days before expiry (the usual volume roll)."""
    y, m = d.year, d.month
    while True:
        qm = next(q for q in (3, 6, 9, 12) if q >= m) if m <= 12 else 3
        exp = _third_friday(y, qm)
        if d < exp - timedelta(days=8):
            return f"/{root}{_QUARTER[qm]}{y % 100:02d}"
        m = qm + 1
        if m > 12:
            y, m = y + 1, 1


# ── which session's close may be shown (2026-12-22) ──────────────────────────────────────────────────────
CLOSE_READY_MIN = 10                  # minutes after the bell by which jobs/index_close has written the index closes


def finished_session(now: datetime | None = None) -> date:
    """The newest session whose close exists at ``now`` (naive Eastern): today from 10 minutes after the bell, else the
    session before. Pages compare a close's date with this instead of trusting "the newest row"."""
    from trading_intel.timeutils import eastern_now, is_trading_session

    now = now or eastern_now()
    d = now.date()
    if not is_trading_session(d) or now < datetime.combine(d, session_close(d)) + timedelta(minutes=CLOSE_READY_MIN):
        d = _prev_session(d)
    return d


def _prev_session(d: date) -> date:
    from trading_intel.timeutils import is_trading_session

    d -= timedelta(days=1)
    while not is_trading_session(d):
        d -= timedelta(days=1)
    return d


def close_of(session: Any, symbol: str, day: date) -> dict[str, Any]:
    """THE close of ``day``: {value, day, final, source, why}. No row for that day = value None and the reason with the
    newest day we do have - never an older price passed off as this one. ``final`` False = the index close the price
    owner saved minutes after the bell (close_src), until the official bar replaces it."""
    from sqlalchemy import func, select

    from trading_intel.memory.models_equity import EquityBar as E

    sym = symbol.upper()
    r = session.execute(select(E.close, E.close_src).where(E.symbol == sym, E.date == day)).first()
    if r is not None and r[0] is not None:
        return {"symbol": sym, "value": float(r[0]), "day": day, "final": r[1] is None,
                "source": f"equity_bars/{r[1]}" if r[1] else "equity_bars", "why": None}
    newest = session.execute(select(func.max(E.date)).where(E.symbol == sym, E.date < day)).scalar()
    why = f"no {sym} close stored for {day:%m/%d}" + (f" (newest is {newest:%m/%d})" if newest else "")
    return {"symbol": sym, "value": None, "day": day, "final": False, "source": None, "why": why}


def closes_on(session: Any, symbols: Sequence[str], day: date) -> dict[str, float]:
    """``close_of`` for many names at once; a name without a close that day is absent."""
    from sqlalchemy import select

    from trading_intel.memory.models_equity import EquityBar as E

    return {s: float(c) for s, c in session.execute(select(E.symbol, E.close).where(
        E.symbol.in_(list(symbols)), E.date == day, E.close.is_not(None)))}


def closes(session: Any, symbol: str, n: int, upto: date | None = None) -> dict[str, Any]:
    """The last ``n`` daily closes through session ``upto`` (default: the newest finished one): {rows: [(date, close)]
    oldest first, day, why}. ``why`` is set, and ``rows`` empty, when ``upto`` itself has no close - a series that
    silently ends a day early is how old prices got onto the pages."""
    from sqlalchemy import select

    from trading_intel.memory.models_equity import EquityBar as E

    day = upto or finished_session()
    c = close_of(session, symbol, day)
    if c["value"] is None:
        return {"rows": [], "day": day, "why": c["why"]}
    q = select(E.date, E.close).where(E.symbol == symbol.upper(), E.date <= day, E.close.is_not(None))
    got = session.execute(q.order_by(E.date.desc()).limit(n)).all()
    return {"rows": [(d, float(v)) for d, v in reversed(got)], "day": day, "why": None}


def latest_close(session: Any, symbol: str, now: datetime | None = None) -> dict[str, Any]:
    """``close_of`` the newest finished session."""
    return close_of(session, symbol, finished_session(now))


# ── database readers (the one way tools and jobs read a named price) ─────────────────────────────────────
PX_COLUMNS = {f"px_{n}": n for n in ("open", "rth_high", "rth_low", "night_high", "night_low", "pre_high",
                                     "pre_low", "day_high", "day_low")}
RECORD_COLUMNS = {f"px_{n}": n for n in ("post_high", "post_low", "ath", "ath_close", "atl", "atl_close")}
BAR_COLUMNS = {"open": "open", "rth_high": "high", "rth_low": "low"}   # their owner for a stock is the daily bar


def price(session: Any, symbol: str, name: str, *, day: date | None = None) -> dict[str, Any]:
    """One named price from the database: {name, label, value, source, at}. ``day`` = the session (default: today for
    last_close / todays_close, so "last close" is never today's and "today's close" never an older day's; the newest one
    stored for the day marks). live = the newest owner minute bar (so up to a minute old - the page reads price.json for
    the 2-second price). last_pull is not stored here: it belongs to each pull (book_spot / the chain's spot)."""
    from sqlalchemy import select

    from trading_intel.memory.models_compass import CompassDaily
    from trading_intel.memory.models_equity import EquityBar
    from trading_intel.memory.models_flow import Bars1m

    if name not in NAMES:
        raise ValueError(f"unknown price name {name!r}; one of {NAMES}")
    sym = symbol.upper()
    out: dict[str, Any] = {"name": name, "label": LABELS[name], "value": None, "source": None, "at": None}
    if name in ("live", "calculated_live", "last_pull"):
        if name == "live":
            row = session.execute(
                select(Bars1m.ts, Bars1m.close).where(Bars1m.symbol == sym, Bars1m.source == DB_SOURCE)
                .order_by(Bars1m.ts.desc()).limit(1)).first()
            if row:
                out.update(value=row.close, source=f"bars_1m/{DB_SOURCE}", at=row.ts)
        elif name == "calculated_live":
            # the newest close we should have by now (tonight's after the bell), never an older one in its place
            c = close_of(session, sym, _prev_session(day)) if day else latest_close(session, sym)
            lc = {"value": c["value"], "at": c["day"]}
            fut = FUTURES_FOR.get(sym)
            if lc["value"] and fut and lc["at"]:
                d0 = lc["at"]
                at_close = datetime.combine(d0, session_close(d0))
                fb = session.execute(
                    select(Bars1m.ts, Bars1m.open, Bars1m.high, Bars1m.low, Bars1m.close)
                    .where(Bars1m.symbol == fut, Bars1m.source == FUT_SOURCE,
                           Bars1m.ts >= at_close - timedelta(minutes=30))
                    .order_by(Bars1m.ts)).all()
                bars = [tuple(r) for r in fb]
                v = calculated_live(lc["value"], bars[-1][4] if bars else None, price_at(bars, at_close))
                if v:
                    out.update(value=v, source=f"last close x {fut} move", at=bars[-1][0])
        return out
    if name in ("last_close", "todays_close"):
        if day is None:
            from trading_intel.timeutils import eastern_now

            day = eastern_now().date()
        q = select(EquityBar.date, EquityBar.close).where(EquityBar.symbol == sym)
        q = q.where(EquityBar.date < day) if name == "last_close" else q.where(EquityBar.date == day)
        row = session.execute(q.order_by(EquityBar.date.desc()).limit(1)).first()
        if row:
            out.update(value=row.close, source="equity_bars", at=row.date)
        return out
    col = next(c for c, n in {**PX_COLUMNS, **RECORD_COLUMNS}.items() if n == name)
    q = select(CompassDaily.date, getattr(CompassDaily, col)).where(
        CompassDaily.symbol == sym, getattr(CompassDaily, col).isnot(None))
    if day is not None:
        q = q.where(CompassDaily.date == day)
    row = session.execute(q.order_by(CompassDaily.date.desc()).limit(1)).first()
    if name in BAR_COLUMNS and (row is None or day is None):       # 2026-12-23: px_open .. exist for ~9 names only
        c = getattr(EquityBar, BAR_COLUMNS[name])
        b = select(EquityBar.date, c).where(EquityBar.symbol == sym, c.is_not(None))
        b = b.where(EquityBar.date == day) if day is not None else b
        bar = session.execute(b.order_by(EquityBar.date.desc()).limit(1)).first()
        if bar and (row is None or bar[0] > row[0]):
            out.update(value=float(bar[1]), source="equity_bars", at=bar[0])
            return out
    if row:
        out.update(value=row[1], source="compass_daily", at=row[0])
        if name in ("ath", "ath_close", "atl", "atl_close"):
            on, since = session.execute(select(getattr(CompassDaily, f"{col}_on"), CompassDaily.px_hist_from).where(
                CompassDaily.symbol == sym, CompassDaily.date == row[0])).one()
            out.update(on=on, since=since)
    return out


def day_card(session: Any, symbol: str, day: date | None = None) -> dict[str, Any]:
    """Every stored price of one stock for one session, each from its one owner. A blank carries its reason."""
    from sqlalchemy import select

    from trading_intel.memory.models_compass import CompassDaily

    day = day or finished_session()
    names = ("open", "rth_high", "rth_low", "pre_high", "pre_low", "post_high", "post_low", "ath", "ath_close", "atl",
             "atl_close")
    got = {n: price(session, symbol, n, day=day) for n in names}
    ext = session.execute(select(CompassDaily.px_ext_src).where(
        CompassDaily.symbol == symbol.upper(), CompassDaily.date == day)).scalar()
    for n, g in got.items():
        if g["value"] is None:
            g["why"] = ("nobody traded then" if ext else "not pulled yet") if n[:3] in ("pre", "pos") else "not stored"
    return {"symbol": symbol.upper(), "day": day, "close": close_of(session, symbol, day), **got, "ext_final": ext is not None}


# ===================================================================== one reader for 1-minute bars (2026-12-13)
# Mithil 12/13 14:06 "schwab first, optiondata second, fmp third and cvforge 4th"; 14:08 volume from Schwab too.
# bars_1m holds one row per symbol x minute x SOURCE; every tool reads it through minute_bars(), which returns ONE
# bar per minute: the price (open/high/low/close) from the first source in BAR_PRICE_ORDER that has a close, the
# volume from the first source in BAR_VOLUME_ORDER that has a volume. A test fails when a tool reads bars_1m directly.
#   schwab        Schwab stream 1-min bars (trades, with volume): ES/NQ, and stocks/ETFs once the stream carries them
#   price_feed    the price owner's bars from Schwab quotes (optionsdata.ai / CVForge only when Schwab is late); no volume
#   od            optionsdata.ai (none stored as bars today; kept in the order so it slots in when it is)
#   fmp           FMP 1-min bars via CVForge (flow_bank / chain bank / letf_close_live), with volume
#   cvforge_mas   CVForge /mas extended-hours bars (overnight_bars, gap_intel)
#   schwab_quote  one Schwab quote snapshot per name (gaps job) - last resort
BAR_PRICE_ORDER = ("schwab", "price_feed", "od", "fmp", "cvforge_mas", "schwab_quote")
BAR_VOLUME_ORDER = ("schwab", "fmp", "cvforge_mas")


def pick_bar(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Several sources' rows for ONE symbol-minute -> the house bar (pure; tested)."""
    rows = list(rows)
    if not rows:
        return None
    rank = {s: i for i, s in enumerate(BAR_PRICE_ORDER)}
    by_p = sorted((r for r in rows if r.get("close") is not None), key=lambda r: rank.get(r.get("source"), 99))
    if not by_p:
        return None
    p = by_p[0]
    vrank = {s: i for i, s in enumerate(BAR_VOLUME_ORDER)}
    by_v = sorted((r for r in rows if r.get("volume") is not None and r.get("source") in vrank),
                  key=lambda r: vrank[r["source"]])
    v = by_v[0] if by_v else None
    return {"symbol": p.get("symbol"), "ts": p.get("ts"), "open": p.get("open"), "high": p.get("high"),
            "low": p.get("low"), "close": p.get("close"), "volume": v["volume"] if v else None,
            "src": p.get("source"), "vol_src": v["source"] if v else None}


def minute_bars(session: Any, symbol: str | Sequence[str] | None, start: datetime, end: datetime, *,  # noqa: ANN401
                inclusive_end: bool = False) -> list[dict[str, Any]]:
    """THE reader for bars_1m: one house bar per symbol per minute in [start, end) (or [start, end] with
    ``inclusive_end``), oldest first. Each bar: symbol, ts, open, high, low, close, volume, src, vol_src."""
    from sqlalchemy import select

    from trading_intel.memory.models_flow import Bars1m as B

    q = select(B.symbol, B.ts, B.open, B.high, B.low, B.close, B.volume, B.source).where(
        B.ts >= start, (B.ts <= end) if inclusive_end else (B.ts < end))
    if symbol is not None:      # None = every symbol in the window
        syms = [symbol] if isinstance(symbol, str) else list(symbol)
        if not syms:
            return []
        q = q.where(B.symbol.in_(syms))
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for s, ts, o, h, lo, c, v, src in session.execute(q).all():
        groups.setdefault((s, ts), []).append({"symbol": s, "ts": ts, "open": o, "high": h, "low": lo, "close": c,
                                                "volume": v, "source": src})
    out = [b for b in (pick_bar(g) for _, g in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1]))) if b]
    return sorted(out, key=lambda b: (b["ts"], b["symbol"]))


def realized_vol_20(session: Any, symbols: list[str], lo: date, hi: date) -> dict[tuple[str, date], float]:  # noqa: ANN401
    """{(symbol, day): 20-day realized vol} from its one owner (quotes_daily.rv20)."""
    from sqlalchemy import select

    from trading_intel.memory.models import QuoteDaily as Q

    return {(s, d): float(v) for s, d, v in session.execute(select(Q.symbol, Q.date, Q.rv20).where(
        Q.symbol.in_(symbols), Q.date >= lo, Q.date <= hi, Q.rv20.is_not(None)))}
