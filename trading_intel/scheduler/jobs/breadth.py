"""Scheduled job (daily, after cash close): market breadth → ``breadth_snapshots``.

DSM 18:30 ET (moved from 16:30 on 2026-10-29: at 16:30 the vendor bars and our own
SPX bar were still the previous session's). The row is skipped, not mis-dated, when
the constituent bars are not from today.

Pulls S&P-500 constituent EOD closes through the CVForge FMP passthrough (existing
vendor — ADR-004, rule 1), computes the S&P-wide breadth suite (``market.breadth``:
%-above-50/200-MA, advancers/decliners, new-highs/lows), then adds the regime half:

* the CUMULATIVE Advance-Decline line (yesterday's level + today's net adv),
* the McClellan oscillator + summation index (from the banked net-adv history),
* the Norseman **Bull/Bear Line** = 0.90 × the SPX all-time INTRADAY high (real
  SPX bars; SPY ratio-scaled only if SPX lags), and
* the A-D-line-vs-price **divergence** read (state + duration).

Degrades gracefully: if the constituent feed is slow / quota-limited the breadth
columns land ``None`` but the Bull/Bear Line (which only needs our own SPY series)
still persists. Idempotent upsert on (ts, source) (rule 5). Descriptive only
(rule 4).

Manual run:
    python -m trading_intel.scheduler.jobs.breadth
"""

from __future__ import annotations

from datetime import timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.market import breadth as bm
from trading_intel.market import breadth_extra as bx
from trading_intel.memory.models import BreadthSnapshot
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)

_SOURCE = "fmp_sp500"
_HIST = 80  # prior snapshots pulled for McClellan / divergence context


def _spx_line_inputs(session: Session, as_of=None) -> tuple[list[float], float | None]:
    """(daily SPX intraday highs, ``as_of``'s SPX close) for the Bull/Bear Line.

    Norseman's line is 0.90 × the all-time INTRADAY high (verified 3/3 against his
    published lines, 2026-09-27) — not the weekly close. Uses real SPX bars, extended
    with ratio-scaled SPY when the SPX series lags (``strategies.norseman_regime``).
    The close is ``None`` unless the newest bar IS ``as_of``: a stale bar must not be
    filed under today (2026-10-29 fix — the 10/23 row carried the 10/22 close).
    """
    from trading_intel.strategies.norseman_regime import spx_bars

    as_of = as_of or eastern_now().date()
    bars = spx_bars(session, as_of=as_of)
    close = bars[-1].close if bars and bars[-1].d == as_of else None
    if bars and close is None:
        log.warning("breadth.spx_bar_stale", newest=str(bars[-1].d), as_of=str(as_of))
    return [b.high for b in bars], close


def heal_spx_closes(session: Session, as_of, *, days: int = 20) -> int:
    """Rewrite banked ``spx_close`` with the REAL SPX close once its bar has landed.

    2026-12-20 fix: at 18:30 the SPX daily bar is often not in yet, so ``spx_bars`` fills
    today with SPY x the last SPX/SPY ratio. That provisional close was banked for good:
    since 11/18 nearly every row was off 1-22 pts (12/18: 7,279.16 vs the real 7,301.33).
    Each run (weekends too) now swaps the provisional value for the real bar's close in
    the last ``days`` sessions and re-derives ``above_bbl``. Same owner table, idempotent.
    """
    from trading_intel.strategies.norseman_regime import _bars

    start = as_of - timedelta(days=int(days * 1.5) + 3)
    real = {b.d: b.close for b in _bars(session, "SPX", as_of=as_of) if b.d >= start}
    if not real:
        return 0
    rows = session.execute(
        select(BreadthSnapshot).where(
            BreadthSnapshot.source == _SOURCE, BreadthSnapshot.ts >= start, BreadthSnapshot.ts <= as_of,
        )
    ).scalars().all()
    n = 0
    for r in rows:
        c = real.get(r.ts)
        if c is None or (r.spx_close is not None and abs(float(r.spx_close) - c) < 0.005):
            continue
        r.spx_close = c
        if r.bull_bear_line is not None:
            r.above_bbl = c > float(r.bull_bear_line)
        n += 1
    if n:
        session.commit()
        log.info("breadth.spx_close_healed", n=n, as_of=str(as_of))
    return n


def _history(session: Session, cols, as_of, *filters) -> list:
    """The newest ``_HIST`` banked rows before ``as_of``, oldest → newest.

    Was ``order_by(ts).limit(_HIST)`` = the OLDEST 80 rows: once the A-D backfill
    added a year of history, McClellan was fed rows from 2025 plus today.
    """
    rows = session.execute(
        select(*cols)
        .where(BreadthSnapshot.source == _SOURCE, BreadthSnapshot.ts < as_of, *filters)
        .order_by(BreadthSnapshot.ts.desc())
        .limit(_HIST)
    ).all()
    return list(reversed(rows))


_SMALL_SOURCE = "fmp_sp600"
_SMALL_ETF = "IJR"  # iShares Core S&P Small-Cap — holdings = the S&P 600


def small_cap_counts(bars: dict[str, list[tuple]], days: list) -> dict:
    """{day: (advancers, decliners, n)} from per-name (date, close) bars sorted by date. Pure.

    A name counts on a day only when it has that day's bar AND the bar before it."""
    out: dict = {d: [0, 0, 0] for d in days}
    want = set(days)
    for rows in bars.values():
        for (d0, c0), (d1, c1) in zip(rows, rows[1:], strict=False):
            if d1 in want and c0 and c1:
                cell = out[d1]
                cell[2] += 1
                cell[0] += c1 > c0
                cell[1] += c1 < c0
    return {d: tuple(v) for d, v in out.items()}


def bank_small_caps(session: Session, client: object, as_of, *, lookback: int = 60) -> dict | None:
    """S&P 600 advance/decline + cumulative A-D (Norseman's first rail to roll, N4).

    Universe = IJR holdings (CVForge passthrough). 2026-12-04: the day change now comes from the stored daily
    bars (``equity_bars``, filled by exchange_breadth for every NYSE/Nasdaq name) - CVForge dropped FMP
    ``batch-quote`` (404 "unknown FMP endpoint"), which silently stopped this rail on 2026-10-23. Banks every
    missing session up to the newest bar day, so a gap heals itself. Best-effort: returns None on failure.
    """
    from datetime import timedelta

    from trading_intel.market import breadth_history as bh
    from trading_intel.memory.models_equity import EquityBar

    try:
        syms = [s for s in bh.holdings_any(client, _SMALL_ETF) if s != _SMALL_ETF]
    except Exception as exc:  # noqa: BLE001
        log.warning("breadth.small_caps_failed", error=str(exc))
        return None
    if len(syms) < 200:
        log.warning("breadth.small_caps_universe_thin", n=len(syms))
        return None
    last_banked = session.execute(
        select(BreadthSnapshot.ts).where(BreadthSnapshot.source == _SMALL_SOURCE).order_by(BreadthSnapshot.ts.desc())
    ).scalars().first()
    start = (last_banked or as_of - timedelta(days=lookback)) - timedelta(days=10)
    rows = session.execute(
        select(EquityBar.symbol, EquityBar.date, EquityBar.close)
        .where(EquityBar.symbol.in_(syms), EquityBar.date >= start, EquityBar.date <= as_of)
        .order_by(EquityBar.symbol, EquityBar.date)
    ).all()
    bars: dict[str, list[tuple]] = {}
    for sym, d, c in rows:
        bars.setdefault(sym, []).append((d, c))
    days = sorted({d for _, d, _ in rows if (last_banked is None or d > last_banked) and is_trading_session(d)})
    counts = small_cap_counts(bars, days)
    prev = session.execute(
        select(BreadthSnapshot.ad_line).where(BreadthSnapshot.source == _SMALL_SOURCE)
        .order_by(BreadthSnapshot.ts.desc())
    ).scalars().first()
    values = None
    for d in days:
        adv, dec, n = counts[d]
        if n < 0.6 * len(syms):  # vendor not caught up for that day - stop, retry next run
            break
        prev = bm.ad_line_next(prev, adv, dec)
        values = {"ts": d, "source": _SMALL_SOURCE, "advancers": adv, "decliners": dec, "net_adv": adv - dec,
                  "ad_line": prev, "n_constituents": n}
        stmt = pg_insert(BreadthSnapshot).values(values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_breadth_ts_source",
            set_={c: stmt.excluded[c] for c in values if c not in ("ts", "source")},
        )
        session.execute(stmt)
    session.commit()
    log.info("breadth.small_caps_banked", through=str(values["ts"]) if values else None, days=len(days))
    return values


def run(session: Session, settings: Settings, *, client: object | None = None) -> dict:
    """Compute + bank one breadth row for today. Returns the persisted values."""
    as_of = eastern_now().date()
    if not is_trading_session(as_of):
        # Weekend/holiday runs would re-bank Friday's stale constituent counts as
        # a new session and cumulate them into ad_line. Skip, don't upsert.
        log.info("breadth.skipped_non_session", as_of=str(as_of))
        return {"skipped": "not_a_trading_session", "as_of": str(as_of),
                "spx_healed": heal_spx_closes(session, as_of)}

    # 1) constituent breadth (best-effort — never crashes the row)
    cvforge = client
    if cvforge is None:
        from trading_intel.clients.cvforge import CVForgeClient

        cvforge = CVForgeClient(settings)
    closes: dict[str, list[float]] = {}
    last_dates: dict[str, str] = {}
    last_volumes: dict[str, float] = {}
    try:
        syms = bm.sp500_symbols(cvforge)
        if syms:
            closes = bm.fetch_closes(cvforge, syms, last_dates=last_dates, last_volumes=last_volumes)
    except Exception as exc:  # noqa: BLE001 — degrade to Bull/Bear-Line-only
        log.warning("breadth.constituent_fetch_failed", error=str(exc))
    data_day = bm.data_session(last_dates)
    if closes and data_day != as_of.isoformat():
        # The constituent bars are from an earlier session (vendor not updated yet).
        # Filing them under today is how the 10/23 row came to hold 10/22's breadth,
        # and a cumulative A-D line can't be patched afterwards by the next run.
        # Skip; scripts/rebuild_breadth_history_20261029.py fills any missed day.
        log.error("breadth.source_stale", data_day=data_day, as_of=str(as_of))
        return {"skipped": "source_stale", "as_of": str(as_of), "data_day": data_day,
                "small_caps": bank_small_caps(session, cvforge, as_of)}
    b = bm.compute_breadth(closes) if closes else None

    # 2) prior snapshot (STRICTLY before today) — for the A-D cumulation + McClellan
    prev = session.execute(
        select(BreadthSnapshot)
        .where(BreadthSnapshot.source == _SOURCE, BreadthSnapshot.ts < as_of)
        .order_by(BreadthSnapshot.ts.desc())
    ).scalars().first()

    # 3) Norseman Bull/Bear Line = 0.90 × SPX all-time intraday high
    highs, spx_close = _spx_line_inputs(session, as_of)
    bbl = bm.bull_bear_line(highs)
    above_bbl = (spx_close > bbl) if (spx_close is not None and bbl is not None) else None

    # 4) net advances + cumulative A-D line
    net_adv = (b.advancers - b.decliners) if b else None
    prev_ad = prev.ad_line if prev else None
    ad_line = (
        bm.ad_line_next(prev_ad, b.advancers, b.decliners) if b else prev_ad
    )

    # 5) McClellan from banked net-adv history + today
    hist_net = [r[0] for r in _history(session, (BreadthSnapshot.net_adv,), as_of,
                                       BreadthSnapshot.net_adv.isnot(None))]
    net_series = list(hist_net) + ([net_adv] if net_adv is not None else [])
    mcc_osc, mcc_sum = bm.mcclellan(net_series, prev.mcclellan_sum if prev else None)

    # 6) divergence: banked (spx_close, ad_line) history + today
    heal_spx_closes(session, as_of)  # swap earlier provisional (SPY-scaled) closes for real ones
    hist_rows = _history(
        session, (BreadthSnapshot.spx_close, BreadthSnapshot.ad_line), as_of,
        BreadthSnapshot.spx_close.isnot(None), BreadthSnapshot.ad_line.isnot(None),
    )
    price_series = [float(r[0]) for r in hist_rows]
    ad_series = [float(r[1]) for r in hist_rows]
    if spx_close is not None and ad_line is not None:
        price_series.append(float(spx_close))
        ad_series.append(float(ad_line))
    div = bm.breadth_divergence(price_series, ad_series)

    values = {
        "ts": as_of,
        "source": _SOURCE,
        "advancers": b.advancers if b else None,
        "decliners": b.decliners if b else None,
        "net_adv": net_adv,
        "ad_line": ad_line,
        "new_highs": b.new_highs if b else None,
        "new_lows": b.new_lows if b else None,
        "pct_above_50": b.pct_above_50 if b else None,
        "pct_above_200": b.pct_above_200 if b else None,
        "mcclellan_osc": mcc_osc,
        "mcclellan_sum": mcc_sum,
        "n_constituents": b.n if b else None,
        "spx_close": spx_close,
        "bull_bear_line": bbl,
        "above_bbl": above_bbl,
        "divergence_state": div.get("state"),
        "divergence_len": div.get("length"),
        # 2026-11-13 overnight: up/down volume, Stockbee counts, % > 40-day, setup supply
        **(bx.extras(closes, last_volumes) if closes else {}),
    }

    stmt = pg_insert(BreadthSnapshot).values(values)
    update_cols = {c: stmt.excluded[c] for c in values if c not in ("ts", "source")}
    stmt = stmt.on_conflict_do_update(
        constraint="uq_breadth_ts_source", set_=update_cols
    )
    session.execute(stmt)
    session.commit()
    values["small_caps"] = bank_small_caps(session, cvforge, as_of)
    log.info(
        "breadth.banked",
        ts=str(as_of),
        n=values["n_constituents"],
        bbl=bbl,
        above_bbl=above_bbl,
        div=div.get("state"),
    )
    return values


def main() -> None:
    """Manual/scheduled entrypoint."""
    import sys

    from trading_intel.memory.db import make_session_factory

    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    settings = get_settings()
    session_factory = make_session_factory(settings)
    with session_factory() as session:
        if "--heal-days" in sys.argv:  # one-off back-fill: python -m ...breadth --heal-days 400
            days = int(sys.argv[sys.argv.index("--heal-days") + 1])
            print(f"spx_close healed: {heal_spx_closes(session, eastern_now().date(), days=days)} rows")
            return
        run(session, settings)


if __name__ == "__main__":
    main()
