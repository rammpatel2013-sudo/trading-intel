"""session_levels.py - created 2026-12-20. THE gamma flip per book for a stored option chain, and the one reader.

Why (Mithil 12/20 22:47: "Data pull from one source, store in one foundation database, calculate n one source of
truth so when u look for flip there should be one source of trust, what am I missing"). What was missing: sd_live
stores the house flip (defs D6) every minute of a session, but nothing stored the flips for the NEXT session, so at
night, on weekends and before the open every tool did its own sum:
  get_exposure_by_strike  a running total by strike that can never reach zero (SPY 12/18: blank)
  get_odte_card           board switch on expiries <= 60 days only (SPX 12/18: 7,274, all expiries ~7,316)
  get_gamma_by_tenor      a 25-point price ladder, also on SPY (25 dollars a step)
Now: the chain is priced once, stored once in sd_levels, and the tools read it.

Books (defs D10), for the session the chain serves: 0dte_n (that session's own expiry), week_n (through that week's
last trading day), month_n, all_n (EVERY listed expiry). "_n" = next session, so they never mix with the live minute
rows (0dte / week / month / all). ts = when the prices were taken (16:00 or 08:35).
Maths: our own IVs and a parity forward per expiry from the quote mids (market/clean_book), D1 clock from the price
time, D6 flip_scan. Weight = open interest only: before the session there is no volume for it yet, and the finished
day's volume is not a position (same as the 08:35 book rule in vanna_regime_am). Naive sign (calls +, puts -).
gamma_flip in these rows = the NEAREST crossing at any distance up to 15%; ``read`` says how many expected moves away
it is and whether it is inside the house window (3), so a far flip is shown as far, never as blank.

Source chain: the nightly every-expiry pull (cvx_full, SPX / SPY / QQQ, prices of that day's close), else the newest
convex book. Written by oi_chain_eod (evening) and index_walls_am (08:35), no new DSM task. Read-only fallback: when
the row is not stored yet the same function computes it on the spot. Descriptor only (rule 4).
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
import structlog
from sqlalchemy import select

from trading_intel.greeks import defs as D
from trading_intel.market import clean_book as cb

log = structlog.get_logger(__name__)

SYMBOLS = ("SPX", "SPY", "QQQ")
BOOKS = ("0dte", "week", "month", "all")
LIVE_OI = ("0dte_oi", "week_oi")      # 2026-12-21: the same expiries on open interest only, beside the live-volume rows
LIVE_SOURCE = ("stored live minute (0dte and week = OI + today's volume of their expiries; 0dte_oi, week_oi, month and "
               "all = open interest only)")
SUFFIX = "_n"
FULL = ("cvx_full", "cvx_full_set")
STEP = {"SPX": 5.0, "SPY": 1.0, "QQQ": 1.0}
MAX_DIST = 0.15          # a crossing farther than 15% from price is not reported
WINDOW_EM = 3.0          # the house window (D6)
LIVE_MAX_AGE_MIN = 10
SPOT_TOL = 0.05          # a parity forward must sit within 5% a year (+5%) of the spot
RULE = ("house flip (defs D6): price where dealer gamma of that book adds to zero, nearest to price; calls +, puts - "
        "(assumed dealer side)")


@dataclass(frozen=True)
class ChainRef:
    """One stored chain: its database stamp, its sources, when its prices were taken and the session it serves."""

    symbol: str
    ts: datetime
    sources: tuple[str, ...]
    priced_at: datetime
    session: date

    @property
    def label(self) -> str:
        what = "close" if self.priced_at.time() >= time(13, 0) else f"{self.priced_at:%H:%M}"
        return f"{self.priced_at:%a %m/%d} {what} chain"


def _next_session(d: date) -> date:
    from trading_intel.tape_sessions import next_trading_day

    return next_trading_day(d)


def _naive(ts: datetime) -> datetime:
    return ts.replace(tzinfo=None)


def newest_chain(session: Any, symbol: str, as_of: date | None = None) -> ChainRef | None:  # noqa: ANN401
    """The chain with the latest prices on / before ``as_of``. Same price time -> the every-expiry pull wins."""
    from trading_intel.market.book_spot import book_kind
    from trading_intel.memory.models import OiChainEod as O

    sym = symbol.upper()
    hi = datetime.combine((as_of or date(9999, 1, 1)) + timedelta(days=1), time.min)

    def last(cond: Any) -> datetime | None:  # noqa: ANN401
        return session.execute(select(O.ts).where(O.symbol == sym, cond, O.ts < hi)
                               .order_by(O.ts.desc()).limit(1)).scalar()

    out = []
    full = last(O.source.in_(FULL))
    if full is not None:
        at = datetime.combine(full.date(), cb.EOD_BOOK_TIME)
        out.append(ChainRef(sym, full, FULL, at, _next_session(full.date())))
    conv = last(O.source.like("convex%"))
    if conv is not None:
        srcs = tuple(session.execute(select(O.source).where(O.symbol == sym, O.ts == conv, O.source.like("convex%"))
                                     .distinct()).scalars())
        am = book_kind(session, sym, conv) == "am"
        at = cb.book_time("am" if am else "eod", conv.date())
        out.append(ChainRef(sym, conv, srcs, at, conv.date() if am else _next_session(conv.date())))
    return max(out, key=lambda c: (c.priced_at, c.sources == FULL)) if out else None


def chain_at(session: Any, symbol: str, ts: datetime, priced_at: datetime) -> ChainRef:  # noqa: ANN401
    """The chain behind a convex book a caller already picked: the every-expiry pull taken at the same time when there
    is one (that is what is stored in sd_levels), else that book itself."""
    from trading_intel.memory.models import OiChainEod as O

    sym, serves = symbol.upper(), ts.date() if priced_at.time() < time(13, 0) else _next_session(ts.date())
    if priced_at.time() >= time(13, 0):
        ref = newest_chain(session, sym, ts.date())
        if ref is not None and ref.priced_at == priced_at:
            return ref
    srcs = tuple(session.execute(select(O.source).where(O.symbol == sym, O.ts == ts, O.source.like("convex%"))
                                 .distinct()).scalars())
    return ChainRef(sym, ts, srcs, priced_at, serves)


def curve_on(session: Any, day: date) -> D.RateCurve:  # noqa: ANN401
    try:
        return D.load_rate_curve(session, day)
    except Exception:  # noqa: BLE001 - no rate table: the labelled house constant
        session.rollback()
        return D.LAST_RESORT


def _day(x: Any) -> date:  # noqa: ANN401
    return x.date() if isinstance(x, datetime) else x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def chain_rows(session: Any, ref: ChainRef) -> list[dict[str, Any]]:  # noqa: ANN401
    from trading_intel.memory.models import OiChainEod as O

    q = select(O.expiry, O.strike, O.cp, O.oi, O.bid_price, O.ask_price, O.source, O.iv).where(
        O.symbol == ref.symbol, O.ts == ref.ts, O.source.in_(ref.sources), O.expiry >= ref.session)
    return [{"expiry": _day(r[0]), "strike": float(r[1]), "cp": r[2], "oi": r[3] or 0, "bid": r[4], "ask": r[5],
             "source": r[6], "iv": r[7]} for r in session.execute(q).all()]


def chain_spot(session: Any, ref: ChainRef) -> float | None:  # noqa: ANN401
    """The spot that belongs to the chain (market/book_spot rule: close chain = last spot that day, 08:35 = prior)."""
    from trading_intel.market import book_spot as bs

    if ref.priced_at.time() < bs.RTH_OPEN:
        got = bs._last_spot(session, ref.symbol, None, datetime.combine(ref.priced_at.date(), bs.RTH_OPEN))
    else:
        d0 = datetime.combine(ref.priced_at.date(), time.min)
        got = bs._last_spot(session, ref.symbol, d0, d0 + timedelta(days=1))
    return got[0] if got else None


def step_for(symbol: str, spot: float) -> float:
    return STEP.get(symbol.upper()) or max(round(spot * 0.001, 2), 0.05)


def _vendor_smile(rows: Iterable[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray]:
    by: dict[float, list[float]] = {}
    for r in rows:
        v = r.get("iv")
        if v is not None and 0.01 < float(v) < 3.0:
            by.setdefault(r["strike"], []).append(float(v))
    ks = np.array(sorted(by))
    return ks, np.array([float(np.mean(by[k])) for k in ks])


def _quote_shift(smiles: dict, spot: float, priced_at: datetime, serves: date, curve: D.RateCurve,
                 symbol: str) -> float:
    """2026-12-21: before the open the quotes already carry the overnight move while ``spot`` is still the prior close.
    A forward / spot ratio then holds the gap, not only the carry, and the flip came out wrong by the whole gap (36
    mornings 10/26-12/18: median 35 SPX points, worst 176). The nearest expiry's own forward tells the move; every
    forward is put back on the prior close. In the session quotes and spot are from the same minute: no shift.
    2026-12-21 (audit): the SPX close chain needs it too - SPX options quote to 16:15 while the index stops at 16:00
    (12/17: quotes at 7,183, index close 7,194), so its forwards are put back on the 16:00 close the same way."""
    if time(9, 30) <= priced_at.time() < time(16, 0):
        return 1.0
    if priced_at.time() >= time(16, 0) and symbol != "SPX":
        return 1.0                       # SPY / QQQ: their close is read at 16:14, with the quotes (a shift would eat the dividend)
    fr = cb.front(smiles, serves)
    if fr is None or not fr.forward or abs(fr.forward / spot - 1.0) > 2 * SPOT_TOL:
        return 1.0
    return spot * math.exp(curve.rate(fr.t) * fr.t) / fr.forward


def price_legs(rows: list[dict[str, Any]], spot: float, priced_at: datetime, serves: date,
               curve: D.RateCurve = D.LAST_RESORT, late: tuple[date, float] | None = None,
               symbol: str = "") -> tuple[dict[tuple[date, bool], list[tuple]], list[tuple[float, float]], int]:
    """The ONE pricing of a stored chain: {(expiry, AM?): [(strikes, years, IVs, C / P, OI, forwards, rates)]}, the
    ATM term structure and how many expiries fell back to the vendor IV. ``late`` = (day, spot then): expiries after
    that day were quoted when spot was there (the 09:45 card adds the 08:35 far expiries)."""
    legs: dict[tuple[date, bool], list[tuple]] = {}
    terms: list[tuple[float, float]] = []
    used_vendor = 0
    by_exp: dict[tuple[date, bool], list[dict]] = {}
    for r in rows:
        by_exp.setdefault((r["expiry"], str(r.get("source") or "").endswith("_set")), []).append(r)
    smiles = cb.build_smiles(rows, priced_at)
    shift = _quote_shift(smiles, spot, priced_at, serves, curve, symbol.upper())
    for (exp, am), sm in smiles.items():
        if exp < serves or (am and exp <= serves):       # AM contracts settling at this session's open carry no hedge
            continue
        t = D.years_to_settlement(exp, priced_at, "AM" if am else "PM")
        if t is None:
            continue
        r = curve.rate(t)
        raw, ks, ivs = sm.forward, sm.strikes, sm.ivs
        fwd = None if raw is None else raw * (spot / late[1] if late and exp > late[0] else shift)
        if fwd is None or abs(fwd / spot - 1.0) > SPOT_TOL * (1.0 + t):
            raw = fwd = spot * math.exp(r * t)
            ks = np.array([])
        if len(ks) < 5:                                  # no usable quotes on this expiry -> the vendor's IV, counted
            ks, ivs = _vendor_smile(by_exp[(exp, am)])
            if len(ks) < 5:
                continue
            used_vendor += 1
        terms.append((t, float(np.interp(raw, ks, ivs))))
        for oi, cp in ((sm.oi_call, "C"), (sm.oi_put, "P")):
            k = np.array([x for x, v in oi.items() if v > 0])
            if len(k):
                legs.setdefault((exp, am), []).append(
                    (k, np.full(len(k), t), np.interp(k, ks, ivs), [cp] * len(k), np.array([oi[x] for x in k]),
                     np.full(len(k), fwd), np.full(len(k), r)))
    return legs, terms, used_vendor


def legs_frame(legs: dict[tuple[date, bool], list[tuple]]) -> Any:  # noqa: ANN401
    """The priced legs as a table (strike, cp, iv, oi, expiry, am, fwd, rate) for the roll-off path (rolloff_path)."""
    import pandas as pd

    out = [pd.DataFrame({"strike": k, "cp": cp, "iv": iv, "oi": np.asarray(oi, float), "expiry": exp, "am": am,
                         "fwd": f, "rate": r})
           for (exp, am), parts in legs.items() for k, _t, iv, cp, oi, f, r in parts]
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(
        columns=["strike", "cp", "iv", "oi", "expiry", "am", "fwd", "rate"])


def next_book(session: Any, symbol: str, as_of: date | None = None) -> dict[str, Any] | None:  # noqa: ANN401
    """The newest stored chain priced the house way: {"ts", "spot", "chain" (legs_frame)}. Same legs as the stored
    flips, so a roll-off path that starts here starts at the house flip."""
    ref = newest_chain(session, symbol, as_of)
    spot = chain_spot(session, ref) if ref else None
    if not spot:
        return None
    legs, _terms, _n = price_legs(chain_rows(session, ref), float(spot), ref.priced_at, ref.session,
                                  curve_on(session, ref.priced_at.date()), symbol=symbol)
    df = legs_frame(legs)
    return None if df.empty else {"ts": ref.priced_at, "spot": float(spot), "chain": df}


def price_books(rows: list[dict[str, Any]], spot: float, priced_at: datetime, serves: date, step: float,
                curve: D.RateCurve = D.LAST_RESORT, keep: dict[str, D.Book] | None = None,
                late: tuple[date, float] | None = None, symbol: str = "") -> dict[str, dict[str, Any]]:
    """The calculation (pure). rows = expiry, strike, cp, oi, bid, ask, source, iv. {book: numbers}. ``keep`` (a dict)
    receives the priced books, for a caller that also needs gamma at other prices (the 0DTE card). ``late``: see
    price_legs."""
    legs, terms, used_vendor = price_legs(rows, spot, priced_at, serves, curve, late, symbol)
    out: dict[str, dict[str, Any]] = {}
    pick_at = datetime.combine(serves, time(9, 30))      # which expiries belong to a book: seen from the session's open
    exps = [(e, "AM" if am else "PM") for e, am in legs]
    for bk in BOOKS:
        got = D.book_expiries(exps, pick_at, bk)
        if not got:
            continue
        parts = [p for e, f in got for p in legs[(e, f == "AM")]]
        cols = [np.concatenate([np.asarray(p[i]) for p in parts]) for i in range(7)]
        book = D.Book.build(cols[0], cols[1], cols[2], list(cols[3]), cols[4].astype(float), cols[5], cols[6], spot)
        if keep is not None:
            keep[bk] = book
        last = max(e for e, _ in got)
        horizon = min(last, serves + timedelta(days=30))
        iv, _how = D.iv_at_horizon(D.years_to_settlement(horizon, priced_at) or 1 / D.MIN_PER_YEAR, terms)
        iv = iv if iv is not None else (min(terms)[1] if terms else 0.0)
        n = D.trading_sessions_between(priced_at, horizon)
        em = D.expected_move(spot, iv, n)
        res = D.flip_scan(book, step, em, "gamma", reach=MAX_DIST + 0.01)
        near = min(res.crossings, key=lambda c: (round(c.dist_pts, 6), c.price), default=None)
        if near is not None and near.dist_pts > MAX_DIST * spot:
            near = None
        out[bk] = {"gamma_flip": None if near is None else round(near.price, 2),
                   "flip_edge": None if near is None else bool(near.edge), "flip_zone": bool(res.zone),
                   "gex_at_spot_bn": round(float(D.gex_at(book, spot)[0]), 3), "em": round(em, 2),
                   "iv_h": round(iv, 4), "sessions": round(n, 2), "n_contracts": int(len(book.K)),
                   "last_expiry": last, "vendor_iv_expiries": used_vendor}
    return out


def rows_for(session: Any, symbol: str, as_of: date | None = None) -> list[dict[str, Any]]:  # noqa: ANN401
    """sd_levels rows (not written) for the newest chain of ``symbol``; [] when there is no chain or no spot."""
    ref = newest_chain(session, symbol, as_of)
    if ref is None:
        return []
    spot = chain_spot(session, ref)
    if not spot:
        log.warning("session_levels.no_spot", symbol=ref.symbol, ts=ref.ts.isoformat())
        return []
    got = price_books(chain_rows(session, ref), float(spot), ref.priced_at, ref.session, step_for(ref.symbol, spot),
                      curve_on(session, ref.priced_at.date()), symbol=ref.symbol)
    out = []
    for bk, r in got.items():
        note = f"for {ref.session.isoformat()}; {ref.label}; expiries to {r.pop('last_expiry').isoformat()}"
        n_v = r.pop("vendor_iv_expiries")
        out.append({"ts": ref.priced_at, "symbol": ref.symbol, "book": bk + SUFFIX, "spot": float(spot), **r,
                    "note": (note + (f"; {n_v} on vendor IV" if n_v else ""))[:120]})
    return out


def write(session: Any, symbols: Iterable[str] = SYMBOLS, as_of: date | None = None) -> int:  # noqa: ANN401
    """Store the rows (re-run replaces the numbers). A failed symbol never costs the others or the caller's job."""
    from trading_intel.memory.models import SdLevel
    from trading_intel.timeutils import eastern_now

    n = 0
    for sym in symbols:
        try:
            rows = rows_for(session, sym, as_of)
            if not rows:
                log.warning("session_levels.no_rows", symbol=sym)
                continue
            now = eastern_now().replace(tzinfo=None)
            rows = [{**r, "ingested_at": now} for r in rows]
            if session.bind is not None and session.bind.dialect.name == "sqlite":
                from sqlalchemy.dialects.sqlite import insert as ins
            else:
                from sqlalchemy.dialects.postgresql import insert as ins
            st = ins(SdLevel.__table__).values(rows)
            keys = ("ts", "symbol", "book")
            session.execute(st.on_conflict_do_update(
                index_elements=list(keys), set_={k: getattr(st.excluded, k) for k in rows[0] if k not in keys}))
            session.commit()
            n += len(rows)
            log.info("session_levels.stored", symbol=sym, note=rows[0]["note"],
                     **{r["book"]: r["gamma_flip"] for r in rows})
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            log.warning("session_levels.failed", symbol=sym, error=str(exc)[:200])
    return n


# ------------------------------------------------------------------------------------------------ the one reader
def _shape(rows: dict[str, dict[str, Any]], source: str) -> dict[str, Any]:
    first = next(iter(rows.values()))
    spot = first["spot"]
    books = {}
    for bk in (*BOOKS, *LIVE_OI):
        r = rows.get(bk)
        if r is None:
            continue
        if r.get("same_as") and rows.get(r["same_as"]):
            r = {**rows[r["same_as"]], "note": f"same as {r['same_as']}"}
        x, em = r.get("gamma_flip"), r.get("em")
        d = {"flip": None if x is None else round(x, 1), "gamma_at_price_bn": r.get("gex_at_spot_bn")}
        if x is None:
            d["why_blank"] = "no crossing within reach of price"
        else:
            away = abs(x - spot) / em if em else None
            d |= {"price_is": "above" if spot > x else "below", "points_away": round(abs(spot - x), 1),
                  "expected_moves_away": None if away is None else round(away, 1),
                  "in_house_window": None if away is None else away <= WINDOW_EM}
        if r.get("note"):
            d["note"] = r["note"]
        books[bk] = d
    return {"found": True, "spot": round(spot, 2), "priced_at": first["ts"].isoformat(timespec="minutes"),
            "source": source, "rule": RULE, "books": books}


def read(session: Any, symbol: str, *, now: datetime | None = None,  # noqa: ANN401
         as_of: date | None = None) -> dict[str, Any]:
    """THE flips to quote. In a session: the live minute rows (sd_live). Otherwise: the stored rows for the next
    session, or the same calculation on the spot when they are not stored yet. Never raises."""
    from trading_intel.memory.models import SdLevel as L
    from trading_intel.timeutils import eastern_now

    sym = symbol.upper()
    cols = ("ts", "spot", "gamma_flip", "gex_at_spot_bn", "em", "same_as", "note")
    try:
        if as_of is None:
            now = _naive(now or eastern_now())
            q = select(L).where(L.symbol == sym, L.book.in_((*BOOKS, *LIVE_OI)), L.ts > now - timedelta(minutes=LIVE_MAX_AGE_MIN),
                                L.ts <= now + timedelta(minutes=1)).order_by(L.ts.desc()).limit(len(BOOKS) + len(LIVE_OI))
            live = list(session.execute(q).scalars())
            if live and now.time() < D.session_close(now.date()):
                rows = {r.book: {c: getattr(r, c) for c in cols} for r in live if r.ts == live[0].ts}
                return {"symbol": sym, **_shape(rows, LIVE_SOURCE)}
        ref = newest_chain(session, sym, as_of)
        if ref is None:
            return {"symbol": sym, "found": False, "reason": "no stored option chain"}
        q = select(L).where(L.symbol == sym, L.ts == ref.priced_at, L.book.in_([b + SUFFIX for b in BOOKS]))
        rows = {r.book.removesuffix(SUFFIX): {c: getattr(r, c) for c in cols} for r in session.execute(q).scalars()}
        src = "stored"
        if not rows:
            rows, src = {r["book"].removesuffix(SUFFIX): r for r in rows_for(session, sym, as_of)}, "computed now"
        if not rows:
            return {"symbol": sym, "found": False, "reason": "chain or spot missing"}
        out = {"symbol": sym, "for_session": ref.session.isoformat(), **_shape(rows, f"{src}, {ref.label} (OI)")}
        if as_of is None and now >= datetime.combine(ref.session, D.session_close(ref.session)):
            out["warning"] = f"that session is over - no newer chain stored yet (prices {ref.priced_at:%m/%d %H:%M})"
        return out
    except Exception as exc:  # noqa: BLE001 - a flip read must never break the tool that shows it
        session.rollback()
        return {"symbol": sym, "found": False, "reason": f"{type(exc).__name__}: {str(exc)[:120]}"}


def main() -> int:
    """python -m trading_intel.greeks.session_levels  -> store SPX / SPY / QQQ from the newest chain and print them."""
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as s:
        n = write(s)
        for sym in SYMBOLS:
            got = read(s, sym)
            if not got.get("found"):
                print(f"{sym}: MISSING - {got.get('reason')}")
                continue
            print(f"{sym} {got['spot']:,.2f}  for {got.get('for_session')}  ({got['source']})")
            for bk, b in got["books"].items():
                txt = b.get("why_blank") or f"price {b['points_away']:,.1f} {b['price_is']}, {b['expected_moves_away']} moves"
                print(f"   {bk:<6}{b['flip'] if b['flip'] is not None else '-':>10}   {txt}")
        print(f"session_levels: {n} rows stored")
    return 0 if n else 1


if __name__ == "__main__":
    raise SystemExit(main())
