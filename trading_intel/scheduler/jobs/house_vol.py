"""house_vol - created 2026-12-22. Fills the ONE owner of IV and skew (compass_daily) from our own calculation.

Source -> store -> compute once -> everyone reads the owner (Mithil 12/22 19:28). The calculation is vol/house_vol.py,
the chain reader vol/house_chain.py. No DSM task of its own - it runs at the end of the two jobs that store the chains:
    early   end of od_chain_load (~16:30): SPX, SPY, QQQ and the big seven, from optionsdata prices
    late    end of oi_chain_eod (~19:08): every stock whose Convex closing quotes can be solved; then the tables that
            are built FROM the owner (vol_richness, skew_snapshots, iv_term, swing_features, sector grids), VIX minus realized and the index row are
            brought up to date - before 12/22 those ran at 17:00-18:45 on yesterday's stock chains
    after   end of the evening compass (~20:00), which gives the owner the rest of the stocks: the same tables once more.
            Without it they were saved half full (12/24: 258 of 698 skews, no gamma in swing_features)
A name we can't solve from prices (thin after-close quotes) keeps the chain bank's number (skew_src 'bank'), whose skew
has the call / put gap taken out (chain_bank.wings_paired). A number nobody can give is blank and ``vol_why`` says why.

    python -m trading_intel.scheduler.jobs.house_vol [--day 2026-12-22] [--late]
    python -m trading_intel.scheduler.jobs.house_vol --backfill 40      # index + big seven for the stored sessions
    python -m trading_intel.scheduler.jobs.house_vol --bank-backfill 30 # bank skew of past days, gap taken out
    python -m trading_intel.scheduler.jobs.house_vol --repair 35        # bank skew again + newest session + mirror check
    python -m trading_intel.scheduler.jobs.house_vol --follow 2026-12-24 # only the tables built from the owner + check
Descriptor data (rule 4), no AI (rule 7), upsert on (symbol, date).
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from datetime import date, datetime, time, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.greeks import defs as D  # noqa: N812
from trading_intel.memory.models import IndexSkewDaily, OiChainEod, QuoteDaily, VixData
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.timeutils import eastern_now, is_trading_session
from trading_intel.vol import house_chain as HC  # noqa: N812
from trading_intel.vol import house_vol as H  # noqa: N812

log = structlog.get_logger(__name__)
KEYS = ("symbol", "date")
INDEX_ONLY = ("SPX",)          # no compass row of its own (no stock bars), so this job also fills its price-side numbers
RANK_MIN = 20
LEFT_MAX = 25


def day_symbols(session: Session, day: date, like: str) -> list[str]:
    c = OiChainEod
    lo, hi = datetime.combine(day, time.min), datetime.combine(day + timedelta(days=1), time.min)
    return sorted(session.execute(select(c.symbol).where(c.ts >= lo, c.ts < hi, c.source.like(like)).distinct()).scalars())


def _rank(hist: list[float], v: float | None) -> float | None:
    return float(sum(x <= v for x in hist) / len(hist)) if v is not None and len(hist) >= RANK_MIN else None


def _index_extras(session: Session, sym: str, day: date, row: dict) -> dict:
    """Close, realized vol, IV minus realized and the one-year ranks for an index compass does not build."""
    q = session.execute(select(QuoteDaily.date, QuoteDaily.close).where(
        QuoteDaily.symbol == sym, QuoteDaily.date <= day, QuoteDaily.close.is_not(None))
        .order_by(QuoteDaily.date.desc()).limit(40)).all()
    out: dict = {}
    c = [float(x[1]) for x in reversed(q)]
    today = bool(q) and q[0][0] == day
    if q and not today:                       # the official index close lands late: the minute engine's 16:00 price until then
        from trading_intel.market.book_spot import close_price

        got = close_price(session, sym, day)
        if got and got[1].date() == day:
            c, today = [*c, float(got[0])], True
    if today:                                                   # never yesterday's close under today's date
        out = {"close": c[-1], "hv10": D.realized_vol(c, 10), "hv30": D.realized_vol(c, 30)}
        out["carry"] = row["iv30"] - out["hv10"] if row.get("iv30") and out["hv10"] else None
    past = session.execute(select(CompassDaily.iv30, CompassDaily.skew25, CompassDaily.skew25_60).where(
        CompassDaily.symbol == sym, CompassDaily.date < day, CompassDaily.date >= day - timedelta(days=365))).all()
    for i, (k, v) in enumerate((("iv_rank", "iv30"), ("skew_rank", "skew25"), ("skew_rank60", "skew25_60"))):
        out[k] = _rank([float(x[i]) for x in past if x[i] is not None], row.get(v))
    return out


def owner_row(session: Session, sym: str, day: date, curve: D.RateCurve | None) -> dict | None:
    """compass_daily vol columns for one name from our own calculation; None when the chain gives no 30-day IV."""
    exps, src = HC.read(session, sym, day, curve)
    if not exps:
        return None
    s = H.summary(exps)
    if s["iv30"] is None:
        return None
    row = {"symbol": sym, "date": day, "iv_src": src, "skew_src": "own",
           "iv30": s["iv30"], "iv60": s["iv60"], "iv90": s["iv90"], "skew25": s["skew25_30"], "skew25_60": s["skew25_60"],
           "put25_30": s["put25_30"], "call25_30": s["call25_30"], "ts_30_90": s["iv30"] / s["iv90"] if s["iv90"] else None,
           "skew_pct": s["skew25_30"] / s["iv30"] if s["skew25_30"] is not None else None,
           "vol_why": "; ".join(f"{k}: {v}" for k, v in s["why"].items())[:120] or None,
           "computed_at": eastern_now().replace(microsecond=0)}
    if sym in INDEX_ONLY:
        row.update(_index_extras(session, sym, day, row))
    return row


def fill(session: Session, day: date, symbols: list[str]) -> dict:
    """Solve ``symbols`` for ``day`` and upsert their owner rows. A name we can't solve is left as it is."""
    from trading_intel.equity.store import upsert

    curve = HC.rate_curve(session, day)
    rows, blank = [], []
    for sym in symbols:
        try:
            r = owner_row(session, sym, day, curve)
        except Exception as exc:  # noqa: BLE001 - one broken chain never stops the rest
            session.rollback()
            log.warning("house_vol.symbol_failed", symbol=sym, error=str(exc)[:160])
            r = None
        if r:
            rows.append(r)
        else:
            blank.append(sym)
        if len(rows) >= 100:
            _write(session, upsert, rows)
            rows = []
    n = len(symbols) - len(blank)
    _write(session, upsert, rows)
    return {"day": day.isoformat(), "solved": n, "not_solved": len(blank)}


def _write(session: Session, upsert: Callable, rows: list[dict]) -> None:
    for idx in (True, False):                                     # one key set per batch: never blanks a column
        part = [r for r in rows if (r["symbol"] in INDEX_ONLY) == idx]
        if part:
            upsert(session, CompassDaily, part, list(KEYS))


def early(session: Session, day: date) -> dict:
    syms = [s for s in day_symbols(session, day, "od_full:%") if s != "VIX"]
    return fill(session, day, syms) if syms else {"day": day.isoformat(), "solved": 0, "not_solved": 0}


def heal_vix(session: Session, days: int = 15) -> int:
    """VIX minus SPX 20-day realized (vix_data.vrp) and the index row's copies of the VIX family, once both sides of a
    day are stored. The 16:45 snapshot has to use the prior day's realized vol (12/21: -13.0 stored, -9.4 right)."""
    since = eastern_now().date() - timedelta(days=days)
    rv = dict(session.execute(select(QuoteDaily.date, QuoteDaily.rv20).where(
        QuoteDaily.symbol == "SPX", QuoteDaily.date >= since, QuoteDaily.rv20.is_not(None))).all())
    n = 0
    vix = {r.date: r for r in session.execute(select(VixData).where(VixData.date >= since)).scalars()}
    for d, r in vix.items():
        if r.vix is not None and rv.get(d) is not None:
            v = float(r.vix) - 100.0 * float(rv[d])
            if r.vrp is None or abs(float(r.vrp) - v) > 1e-6:
                r.vrp, n = v, n + 1
    for k in session.execute(select(IndexSkewDaily).where(IndexSkewDaily.date >= since)).scalars():
        r = vix.get(k.date)
        for c in ("vvix", "vix9d", "vix3m", "vix6m") if r is not None else ():
            if getattr(k, c) is None and getattr(r, c) is not None:
                setattr(k, c, getattr(r, c))
                n += 1
    session.commit()
    return n


def heal_index_skew(session: Session, days: int = 15) -> int:
    """index_skew_daily's SPX 30-day skew = the owner's; percentiles recomputed over the healed series."""
    from trading_intel.scheduler.jobs.index_skew import backfill_rr_from_cm

    since = eastern_now().date() - timedelta(days=days)
    own = dict(session.execute(select(CompassDaily.date, CompassDaily.skew25).where(
        CompassDaily.symbol == "SPX", CompassDaily.date >= since, CompassDaily.skew_src == "own",
        CompassDaily.skew25.is_not(None))).all())
    n = 0
    for r in session.execute(select(IndexSkewDaily).where(IndexSkewDaily.date >= since)).scalars():
        v = own.get(r.date)
        if v is not None and (r.spx_rr_25d_30d is None or abs(r.spx_rr_25d_30d - v) > 1e-9):
            r.spx_rr_25d_30d, n = float(v), n + 1
    session.flush()
    if n:
        backfill_rr_from_cm(session)
    session.commit()
    return n


def heal_chain_iv(session: Session, day: date) -> int:
    """oi_chain_daily's 30-day IV = the owner's. That row is written before the evening compass moves the owner."""
    from trading_intel.memory.models import OiChainDaily

    own = {s: float(v) for s, v in session.execute(select(CompassDaily.symbol, CompassDaily.iv30).where(
        CompassDaily.date == day, CompassDaily.iv30.is_not(None),
        CompassDaily.iv_src.in_(("own_od", "own_cvx", "cvforge_bank"))))}
    n = 0
    for r in session.execute(select(OiChainDaily).where(OiChainDaily.ts == day)).scalars():
        v = own.get(r.symbol)
        if v is not None and (r.atm_iv_30d is None or abs(float(r.atm_iv_30d) - v) > 1e-9):
            r.atm_iv_30d, n = v, n + 1
    session.commit()
    return n


INDEX_CLOSES = ("SPX", "NDX", "VIX")


def fill_index_closes(session: Session, day: date, settings) -> str:  # noqa: ANN001
    """Daily index closes the 16:45 price task missed (12/21-12/22: no NDX or VIX) - same job, same source (FMP)."""
    have = set(session.execute(select(QuoteDaily.symbol).where(QuoteDaily.date == day,
                                                               QuoteDaily.symbol.in_(INDEX_CLOSES))).scalars())
    miss = [s for s in INDEX_CLOSES if s not in have]
    if miss and settings is not None:
        from trading_intel.clients.fmp_prices import fmp_price_source
        from trading_intel.scheduler.jobs import quotes_daily

        quotes_daily.run(session, fmp_price_source(settings), settings=settings, symbols=miss)
    return "filled " + ",".join(miss) if miss else "ok"


def _signals(session: Session, day: date, final: bool) -> int | str:
    """The day's swing signals, once: only on complete rows, because the job writes a day a single time."""
    from trading_intel.memory.models import SwingFeature
    from trading_intel.scheduler.jobs import swing_signals

    if day != eastern_now().date():
        return "not today"                                      # a repair of a past day posts no signal
    if not final and session.execute(select(SwingFeature.symbol).where(
            SwingFeature.ts == day, SwingFeature.gex.is_not(None)).limit(1)).first() is None:
        return "waits for the evening compass"
    return swing_signals.run(session, as_of=day)


def follow(session: Session, day: date, settings=None, *, final: bool = False) -> dict:  # noqa: ANN001
    """Every table built FROM the owner, brought up to date for ``day``. ``final`` = the evening compass is done."""
    from trading_intel.scheduler.jobs import iv_term_snapshots, sector_greeks, skew_snapshots, swing_features, vol_richness

    out: dict = {}
    for name, fn in (("vix", lambda: heal_vix(session)), ("index_skew", lambda: heal_index_skew(session)),
                     ("vol_richness", lambda: vol_richness.run(session, settings=settings, as_of=day)),
                     ("skew_snapshots", lambda: skew_snapshots.run(session, settings=settings, as_of=day)),
                     ("iv_term", lambda: iv_term_snapshots.run(session, settings=settings, as_of=day)),
                     ("chain_iv", lambda: heal_chain_iv(session, day)),
                     ("swing_features", lambda: swing_features.run(session, day, settings=settings)),
                     ("sector_greeks", lambda: sector_greeks.run(session, day, settings=settings)),
                     ("swing_signals", lambda: _signals(session, day, final))):
        try:
            out[name] = fn() or "ok"
        except Exception as exc:  # noqa: BLE001 - each table on its own
            session.rollback()
            out[name] = f"failed: {str(exc)[:160]}"
            log.error("house_vol.follow_up_failed", step=name, error=str(exc)[:300])
    return out


def after_compass(session: Session, day: date, settings=None) -> dict:  # noqa: ANN001
    """Called at the end of every compass build. Does nothing until the stock chains of ``day`` are solved (the 16:35 run)."""
    solved = session.execute(select(CompassDaily.symbol).where(
        CompassDaily.date == day, CompassDaily.iv_src == "own_cvx").limit(1)).first()
    if solved is None:
        return {}
    out = follow(session, day, settings, final=True)
    HC.clear()
    log.info("house_vol.after_compass", day=day.isoformat(), **out)
    return out


def late(session: Session, day: date, settings=None) -> dict:  # noqa: ANN001
    """After the stock chains are stored: solve them, then refresh every table built from the owner."""
    try:
        closes = fill_index_closes(session, day, settings)
    except Exception as exc:  # noqa: BLE001 - the vol numbers do not depend on it
        session.rollback()
        closes = f"failed: {str(exc)[:160]}"
    own = {s for s in day_symbols(session, day, "od_full:%")}
    syms = [s for s in day_symbols(session, day, "convex_eod%") if s not in own]
    out = fill(session, day, sorted(set(syms) | ({"SPX"} if "SPX" in own else set())))
    out["index_closes"] = closes
    out |= follow(session, day, settings)
    HC.clear()
    log.info("house_vol.late_done", **out)
    return out


def hook(which: str, day: date | None = None) -> None:
    """Called by od_chain_load / oi_chain_eod at their end. Never raises: the chain is stored either way."""
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    try:
        s = get_settings()
        with make_session_factory(s)() as session:
            d = day or eastern_now().date()
            if is_trading_session(d):
                print("house_vol", which, early(session, d) if which == "early" else late(session, d, s))
    except Exception as exc:  # noqa: BLE001
        log.error("house_vol.hook_failed", which=which, error=str(exc)[:300])


def backfill(session: Session, days: int) -> dict:
    """Index + big seven for every stored session (optionsdata files go back to 11/06)."""
    d, end, n = eastern_now().date() - timedelta(days=days), eastern_now().date(), 0
    while d <= end:
        if is_trading_session(d):
            n += early(session, d)["solved"]
            HC.clear()
        d += timedelta(days=1)
    return {"rows": n, "vix": heal_vix(session, 400), "index_skew": heal_index_skew(session, days + 1)}


def bank_backfill(session: Session, days: int) -> dict:
    """Re-read the bank's stored closing chains and store their skew with the call / put gap taken out (greeks_snapshots
    and the owner's 'bank' rows). Raw contracts are untouched."""
    import pandas as pd
    from sqlalchemy import func, update

    from trading_intel.chain_bank import vol_summary
    from trading_intel.memory.models import GreeksChain, GreeksSnapshot
    from trading_intel.scheduler.jobs.compass import BANK_SOURCE

    g, sn = GreeksChain, GreeksSnapshot
    out: dict = {}
    cols = ("put25_30", "call25_30", "skew25_30", "put25_60", "call25_60", "skew25_60")
    end = eastern_now().date()
    for k in range(days, -1, -1):
        day = end - timedelta(days=k)
        if not is_trading_session(day):
            continue
        lo, hi = datetime.combine(day, time.min), datetime.combine(day + timedelta(days=1), time.min)
        ts = session.execute(select(func.max(sn.ts)).where(sn.source == BANK_SOURCE, sn.ts >= lo, sn.ts < hi)).scalar()
        if ts is None:
            continue
        syms = sorted(session.execute(select(sn.symbol).where(sn.source == BANK_SOURCE, sn.ts == ts)).scalars())
        n = 0
        for i in range(0, len(syms), 40):
            rows = session.execute(select(g.symbol, g.root, g.expiry, g.strike, g.cp, g.iv, g.delta, g.spot, g.oi, g.volume).where(
                g.symbol.in_(syms[i:i + 40]), g.ts == ts, g.source == BANK_SOURCE,
                g.expiry <= day + timedelta(days=130))).all()
            if not rows:
                continue
            df = pd.DataFrame(rows, columns=["symbol", "root", "expiry", "strike", "cp", "iv", "delta", "spot", "oi", "volume"])
            df["expiry"] = pd.to_datetime(df["expiry"])
            df["px_vwap"], df["px_close"] = None, None
            from trading_intel.greeks.roots import plain_only

            for sym, one in df.groupby("symbol"):
                one = plain_only(one, sym)
                spot = one["spot"].median()
                if not spot or not spot > 0:
                    continue
                v = vol_summary(one.astype({"px_vwap": float, "px_close": float}), float(spot), day)
                session.execute(update(sn).where(sn.symbol == sym, sn.ts == ts, sn.source == BANK_SOURCE)
                                .values(**{c: v[c] for c in cols}))
                session.execute(update(CompassDaily).where(CompassDaily.symbol == sym, CompassDaily.date == day,
                                                           CompassDaily.skew_src == "bank")
                                .values(skew25=v["skew25_30"], skew25_60=v["skew25_60"], put25_30=v["put25_30"],
                                        call25_30=v["call25_30"]))
                n += 1
            session.commit()
        out[day.isoformat()] = n
        print("house_vol.bank_backfill", day, n, flush=True)
    return out


def repair(session: Session, days: int, settings=None) -> dict:  # noqa: ANN001
    """2026-12-23: past bank skews through today's gates (broken far quotes out), the newest stored session's tables
    refreshed from the owner, then the check that every mirror shows its owner's number."""
    from sqlalchemy import func

    from trading_intel.memory.models import OiChainDaily
    from trading_intel.memory.number_owners import mirror_check

    out: dict = {"sessions": len(bank_backfill(session, days))}
    day = session.execute(select(func.max(OiChainDaily.ts)).where(OiChainDaily.source.in_(("convex_eod", "cvforge_bank")))).scalar()
    from trading_intel.scheduler.jobs import sector_greeks

    prev = day - timedelta(days=1)
    while not is_trading_session(prev):
        prev -= timedelta(days=1)
    sector_greeks.run(session, prev, settings=settings)      # the day before from the same chain, so the change is like for like
    out |= late(session, day, settings)
    left = session.execute(select(func.count()).select_from(CompassDaily).where(
        CompassDaily.skew_src == "bank", CompassDaily.date >= day - timedelta(days=days - 5), CompassDaily.iv30 > 0,
        func.abs(CompassDaily.skew25) > CompassDaily.iv30)).scalar_one()
    out |= {"skew_over_iv_left": left, "drift": mirror_check(session, day)}
    if out["drift"] or left > LEFT_MAX:                  # a few names have no stored chain to re-read
        out["check"] = "failed: " + ("; ".join(out["drift"]) or f"{left} skews still bigger than the IV itself")
    return out


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="house_vol")
    ap.add_argument("--day")
    ap.add_argument("--late", action="store_true")
    ap.add_argument("--backfill", type=int)
    ap.add_argument("--bank-backfill", type=int)
    ap.add_argument("--repair", type=int)
    ap.add_argument("--follow", type=date.fromisoformat, metavar="DAY")
    a = ap.parse_args(argv)
    s = get_settings()
    with make_session_factory(s)() as session:
        day = date.fromisoformat(a.day) if a.day else eastern_now().date()
        if a.follow:
            from trading_intel.memory.number_owners import mirror_check

            out = follow(session, a.follow, s, final=True)
            out["check"] = "failed: " + "; ".join(bad) if (bad := mirror_check(session, a.follow)) else "ok"
        elif a.repair:
            out = repair(session, a.repair, s)
        elif a.backfill:
            out = backfill(session, a.backfill)
        elif a.bank_backfill:
            out = bank_backfill(session, a.bank_backfill)
        else:
            out = late(session, day, s) if a.late else early(session, day)
    print("house_vol.done", out)
    return 1 if any(str(v).startswith("failed") for v in out.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
