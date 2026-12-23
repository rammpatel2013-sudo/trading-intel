"""Scheduled job (EOD): constant-maturity forward IV for index ETFs.

The index-ETF complement to ``skew_snapshots``. SPY / QQQ / SPX are deliberately
kept out of the per-strike persisters (``CHAIN_EXCLUDE_ROOTS``), so the delta-
surface pipeline that feeds ``skew_snapshots`` has no stored chain for them.
This job instead pulls a LIVE chain from the ``OptionsDataSource`` (one wide
``chain_long`` call per root), builds the delta surface in memory, and writes
only a small aggregate row per (symbol, day, tenor) — no per-strike rows are
persisted, so the exclusion's storage intent is preserved.

For each configured constant-maturity tenor (``IV_TENOR_DTE``, e.g. 30 / 90 days)
it interpolates IV in TOTAL-VARIANCE space across the listed expiries so the
historical line never sawtooths as expiries roll. Stored per side in the equity
sign convention: ``iv_put_*`` is the downside (-Δ) wing, ``iv_call_*`` the upside
(+Δ) wing; 50Δ ≡ ATM is ``iv_atm``. A 25Δ risk reversal is ``iv_put_25d -
iv_call_25d`` at read time.

Idempotent: ``INSERT … ON CONFLICT (symbol, ts, tenor_dte) DO UPDATE`` (CLAUDE.md
rule 5). Regime descriptor only (FlashAlpha rule 4) — emits no signals.

Manual run:
    python -m trading_intel.scheduler.jobs.iv_tenor_snapshots
"""

from __future__ import annotations

import uuid
from datetime import date

import numpy as np
import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.clients import OptionsDataSource
from trading_intel.config import Settings, get_settings
from trading_intel.errors import ComputationError, TradingIntelError
from trading_intel.greeks.surface import build_delta_surface
from trading_intel.memory.models import IvTenorSnapshot, Ticker
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)

#: Pull breadth. Index ETFs list near-daily expirations, so the *nearest* 40
#: expiries can all fall inside 90 DTE and fail to bracket the 3-month tenor.
#: Pull (and keep) enough expiries to reach well past the longest tenor under
#: either a daily (~80 expiries ≈ 112 calendar days) or weekly cadence. The
#: constant-maturity interp is piecewise-linear, so the extra long-dated nodes
#: never distort a nearer-tenor read — they only guarantee a bracketing pair.
_MAX_EXPS = 80
_MAX_EXPIRIES = 80  # keep every liquid expiry the pull returns for the interp
_STRIKE_RANGE = 0.30

_UQ_COLS = ["symbol", "ts", "tenor_dte"]
_UPDATE_COLS = (
    "iv_atm",
    "iv_call_15d",
    "iv_put_15d",
    "iv_call_25d",
    "iv_put_25d",
    "spot",
    "n_expiries",
)


# ── Constant-maturity interpolation ────────────────────────────────────


def cm_interp(dte: np.ndarray, vals: np.ndarray, target: float) -> float | None:
    """IV at ``target`` DTE via linear interpolation in total variance.

    ``var = iv**2 * dte/365`` is interpolated linearly against DTE and converted
    back to vol — the standard constant-maturity construction. Returns ``None``
    when fewer than two finite (dte, iv) points exist or ``target`` falls outside
    the observed DTE span (no extrapolation: a constant-maturity read needs a
    bracketing pair, otherwise the line would lie).
    """
    d = np.asarray(dte, dtype=float)
    v = np.asarray(vals, dtype=float)
    mask = np.isfinite(d) & np.isfinite(v) & (d > 0) & (v > 0)
    d, v = d[mask], v[mask]
    if d.size < 2:
        return None
    order = np.argsort(d)
    d, v = d[order], v[order]
    if target < d[0] or target > d[-1]:
        return None
    var = v**2 * d / 365.0
    var_t = float(np.interp(target, d, var))
    iv2 = var_t / (target / 365.0)
    return float(np.sqrt(iv2)) if iv2 > 0 else None


#: Bad-expiry guard (2026-12-02): the 12/01 SPX row banked 1M ATM IV 51.7% (VIX ~20)
#: with inverted wings — one broken expiry in the chain dragged the interp. An expiry
#: whose ATM IV is more than 1.5x (or under 1/1.5x) the median of its neighbours is
#: dropped before interpolating, as is any ATM IV outside 2%-150%.
_OUTLIER_RATIO = 1.5
_NEIGHBORS = 3
_IV_MIN, _IV_MAX = 0.02, 1.5


def clean_term_mask(dte: np.ndarray, atm: np.ndarray) -> np.ndarray:
    """Boolean mask of expiries to KEEP: finite, in range, and not a term-structure spike."""
    d = np.asarray(dte, dtype=float)
    v = np.asarray(atm, dtype=float)
    keep = np.isfinite(d) & np.isfinite(v) & (d > 0) & (v > _IV_MIN) & (v < _IV_MAX)
    idx = np.where(keep)[0]
    if idx.size < 4:
        return keep
    order = idx[np.argsort(d[idx], kind="stable")]
    out = keep.copy()
    for pos, i in enumerate(order):
        lo, hi = max(0, pos - _NEIGHBORS), min(order.size, pos + _NEIGHBORS + 1)
        nb = [order[j] for j in range(lo, hi) if j != pos]
        med = float(np.median(v[nb]))
        if med > 0 and not (1 / _OUTLIER_RATIO <= v[i] / med <= _OUTLIER_RATIO):
            out[i] = False
    return out


#: Index roots whose 25d put IV always sits above the 25d call IV. On 12/01 SPX banked
#: put 14% / call 32% (1M) and put 9% / call 64% (3M) — the whole surface was broken,
#: so the neighbour filter above could not see it (every expiry agreed). A row like
#: that is skipped instead of written.
_INDEX_ROOTS = frozenset({"SPX", "SPY", "QQQ", "IWM", "DIA", "NDX", "RUT", "XSP"})
_SKEW_FLIP_TOL = 0.03


def row_is_sane(symbol: str, row: dict) -> bool:
    """False for a constant-maturity row that cannot be real (skip it, don't bank it)."""
    atm = row.get("iv_atm")
    if atm is not None and not (_IV_MIN < atm < 1.0):
        return False
    put25, call25 = row.get("iv_put_25d"), row.get("iv_call_25d")
    if symbol.upper() in _INDEX_ROOTS and put25 is not None and call25 is not None:
        if put25 < call25 - _SKEW_FLIP_TOL:
            return False
    return True


def _delta_col(deltas: np.ndarray, target: float) -> int:
    """Column index of the delta grid point nearest ``target`` (in percent)."""
    return int(np.argmin(np.abs(deltas - float(target))))


def stored_chain(session: Session | None, symbol: str, day: date):  # noqa: ANN201
    """The day's stored closing chain with our own IV and delta; None without a session or a stored chain."""
    from trading_intel.vol.house_chain import solved_chain

    return solved_chain(session, symbol, day) if session is not None else None


def stored_close(session: Session | None, symbol: str, day: date) -> float | None:
    """The close those quotes belong to (not the after-hours price a vendor call returns at 17:05)."""
    from trading_intel.market.book_spot import close_price

    got = close_price(session, symbol, day) if session is not None else None
    return got[0] if got else None


# ── Row assembly ───────────────────────────────────────────────────────


def build_rows(
    source: OptionsDataSource,
    settings: Settings,
    *,
    as_of: date | None = None,
    symbols: list[str] | None = None,
    session: Session | None = None,
) -> list[dict]:
    """Compute the day's ``iv_tenor_snapshots`` rows from a live chain (no upsert)."""
    as_of = as_of or eastern_now().date()
    symbols = symbols or settings.iv_tenor_symbols
    tenors = settings.iv_tenor_dtes
    deltas = settings.iv_tenor_deltas
    # The two wing points we persist columns for (defaults 15/25); resolve to the
    # nearest configured delta so a custom IV_TENOR_DELTAS still maps cleanly.
    d15 = min(deltas, key=lambda x: abs(x - 15.0))
    d25 = min(deltas, key=lambda x: abs(x - 25.0))

    records: list[dict] = []
    for symbol in symbols:
        # 2026-12-22: our own IVs from the stored closing chain (optionsdata, then Convex prices); the live vendor
        # chain with the vendor's IV column is only the backup when that chain is not stored
        chain = stored_chain(session, symbol, as_of)
        if chain is None:
            log.warning("iv_tenor.vendor_iv_used", symbol=symbol)
            try:
                chain = source.chain_long(
                    symbol, max_exps=_MAX_EXPS, strike_range=_STRIKE_RANGE
                )
            except TradingIntelError as exc:
                log.warning("iv_tenor.chain_failed", symbol=symbol, error=str(exc))
                continue
        if chain is None or chain.empty:
            log.warning("iv_tenor.chain_empty", symbol=symbol)
            continue

        try:
            surface = build_delta_surface(chain, n_expiries=_MAX_EXPIRIES, ref=as_of)
        except ComputationError as exc:
            log.warning("iv_tenor.surface_failed", symbol=symbol, error=str(exc))
            continue
        if surface.n_expiries < 2:
            continue  # need a bracketing pair for the constant-maturity interp

        spot: float | None
        try:
            spot = stored_close(session, symbol, as_of) or float(source.spot(symbol))
        except TradingIntelError:
            spot = None  # spot is diagnostic only — never fail the row for it

        c15 = _delta_col(surface.deltas, d15)
        c25 = _delta_col(surface.deltas, d25)
        keep = clean_term_mask(surface.dte, surface.atm_iv)
        if not keep.all():
            log.warning("iv_tenor.dropped_bad_expiries", symbol=symbol,
                        dropped=int((~keep).sum()),
                        dte=[float(x) for x in np.asarray(surface.dte)[~keep]])
        atm = np.asarray(surface.atm_iv)[keep]  # (T,)
        dte = np.asarray(surface.dte)[keep]
        iv_call = np.asarray(surface.iv_call)[keep]
        iv_put = np.asarray(surface.iv_put)[keep]

        for tenor in tenors:
            iv_atm = cm_interp(dte, atm, tenor)
            iv_call_15d = cm_interp(dte, iv_call[:, c15], tenor)
            iv_put_15d = cm_interp(dte, iv_put[:, c15], tenor)
            iv_call_25d = cm_interp(dte, iv_call[:, c25], tenor)
            iv_put_25d = cm_interp(dte, iv_put[:, c25], tenor)
            if all(
                x is None
                for x in (iv_atm, iv_call_15d, iv_put_15d, iv_call_25d, iv_put_25d)
            ):
                continue  # nothing interpolated at this tenor — skip the row

            row = {
                "iv_atm": iv_atm,
                "iv_put_25d": iv_put_25d,
                "iv_call_25d": iv_call_25d,
            }
            if not row_is_sane(symbol, row):
                log.warning("iv_tenor.row_rejected", symbol=symbol, tenor=int(tenor),
                            iv_atm=iv_atm, iv_put_25d=iv_put_25d, iv_call_25d=iv_call_25d)
                continue

            records.append(
                {
                    "symbol": symbol,
                    "ts": as_of,
                    "tenor_dte": int(tenor),
                    "iv_atm": iv_atm,
                    "iv_call_15d": iv_call_15d,
                    "iv_put_15d": iv_put_15d,
                    "iv_call_25d": iv_call_25d,
                    "iv_put_25d": iv_put_25d,
                    "spot": spot,
                    "n_expiries": int(surface.n_expiries),
                }
            )
    return records


def _ensure_tickers(session: Session, symbols: set[str]) -> None:
    """Idempotently seed ``tickers`` rows so the FK on the snapshot holds.

    Index ETFs may not be in the static watchlist; insert a bare row (symbol
    only) for any we are about to reference. ``ON CONFLICT DO NOTHING`` keeps it
    safe to re-run and never clobbers an existing, richer ticker row.
    """
    if not symbols:
        return
    stmt = pg_insert(Ticker).values([{"symbol": s} for s in sorted(symbols)])
    stmt = stmt.on_conflict_do_nothing(index_elements=["symbol"])
    session.execute(stmt)


def _upsert(session: Session, records: list[dict]) -> None:
    """Idempotent upsert into ``iv_tenor_snapshots`` (refresh on the natural key)."""
    if not records:
        return
    stmt = pg_insert(IvTenorSnapshot).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=_UQ_COLS,
        set_={c: stmt.excluded[c] for c in _UPDATE_COLS},
    )
    session.execute(stmt)


def run(
    session: Session,
    source: OptionsDataSource,
    *,
    settings: Settings | None = None,
    symbols: list[str] | None = None,
    as_of: date | None = None,
) -> None:
    """Build today's constant-maturity IV rows and upsert them."""
    settings = settings or get_settings()
    correlation_id = uuid.uuid4().hex
    bound = log.bind(correlation_id=correlation_id, job="iv_tenor_snapshots")

    as_of = as_of or eastern_now().date()
    if not is_trading_session(as_of):
        # Weekend runs banked Friday's surface again as Sat/Sun rows (10/17, 10/18,
        # 10/24, 10/25 before 2026-10-29). Skip.
        bound.info("iv_tenor_snapshots.skipped_non_session", as_of=as_of.isoformat())
        return
    records = build_rows(source, settings, as_of=as_of, symbols=symbols, session=session)
    _ensure_tickers(session, {r["symbol"] for r in records})
    _upsert(session, records)
    session.commit()

    n_symbols = len({r["symbol"] for r in records})
    bound.info(
        "iv_tenor_snapshots.done",
        as_of=as_of.isoformat(),
        rows=len(records),
        symbols=n_symbols,
    )


def main() -> None:
    """Manual entrypoint: wire Settings -> session -> ConvexClient, run once."""
    from trading_intel.clients.convex import ConvexClient
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    source = ConvexClient(settings)
    session_factory = make_session_factory(settings)
    with session_factory() as session:
        run(session, source, settings=settings)


if __name__ == "__main__":
    main()
