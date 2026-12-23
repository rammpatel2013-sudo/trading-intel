"""SQLAlchemy ORM models for trading-intel.

This is the source of truth for the database schema. Every table here
must be created via an Alembic migration — never directly.

When adding a new model:
1. Add the class here
2. Generate a migration: `alembic revision --autogenerate -m "add foo table"`
3. Review and edit the generated migration
4. Apply: `alembic upgrade head`
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    ARRAY,
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from trading_intel.timeutils import eastern_now


class Base(DeclarativeBase):
    """Root of the ORM hierarchy."""


# ── Tickers and market data ────────────────────────────────────────────


class Ticker(Base):
    __tablename__ = "tickers"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(255))
    sector: Mapped[str | None] = mapped_column(String(64))
    industry: Mapped[str | None] = mapped_column(String(64))
    gics_id: Mapped[str | None] = mapped_column(String(16))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class QuoteDaily(Base):
    """READ ONLY since alembic 0065 (2026-11-19): a VIEW over equity_bars (watchlist symbols) with rv20 / rv60
    computed in the view. Write equity_bars instead. Kept as a mapped table so readers and SQLite tests work."""

    __tablename__ = "quotes_daily"
    __table_args__ = (UniqueConstraint("symbol", "date", name="uq_quotes_daily"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    date: Mapped[date] = mapped_column(Date)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[int] = mapped_column(BigInteger)  # index/aggregate volume can exceed int4
    rv20: Mapped[float | None] = mapped_column(Float)
    rv60: Mapped[float | None] = mapped_column(Float)


# ── Greeks ─────────────────────────────────────────────────────────────


class GreeksSnapshot(Base):
    """Aggregate per-ticker GEX/DEX/VEX/CHEX time series."""

    __tablename__ = "greeks_snapshots"
    __table_args__ = (UniqueConstraint("symbol", "ts", "source", name="uq_greeks_snap"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)
    spot: Mapped[float | None] = mapped_column(Float)
    gex_total: Mapped[float | None] = mapped_column(Float)
    dex_total: Mapped[float | None] = mapped_column(Float)
    vex_total: Mapped[float | None] = mapped_column(Float)
    chex_total: Mapped[float | None] = mapped_column(Float)
    gex_flip: Mapped[float | None] = mapped_column(Float)
    gex_rvol_ratio: Mapped[float | None] = mapped_column(Float)
    atm_iv: Mapped[float | None] = mapped_column(Float)
    dex_flip: Mapped[float | None] = mapped_column(Float)
    call_volume: Mapped[float | None] = mapped_column(Float)
    put_volume: Mapped[float | None] = mapped_column(Float)
    call_notional: Mapped[float | None] = mapped_column(Float)
    put_notional: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32), default="convex")  # convex, schwab_legacy, etc.
    # 0066 chain bank (2026-11-20; filled by source cvforge_bank): constant-maturity ATM IV (decimal),
    # IV30 / IV90, 30-day 25-delta put / call IV and put-minus-call skew, open interest, $ premium traded
    # (day volume x day VWAP x 100), contracts in the chain, write time (naive Eastern).
    iv30: Mapped[float | None] = mapped_column(Float)
    iv90: Mapped[float | None] = mapped_column(Float)
    ts_30_90: Mapped[float | None] = mapped_column(Float)
    skew25_30: Mapped[float | None] = mapped_column(Float)
    put25_30: Mapped[float | None] = mapped_column(Float)
    call25_30: Mapped[float | None] = mapped_column(Float)
    call_oi: Mapped[float | None] = mapped_column(Float)
    put_oi: Mapped[float | None] = mapped_column(Float)
    call_premium_usd: Mapped[float | None] = mapped_column(Float)
    put_premium_usd: Mapped[float | None] = mapped_column(Float)
    n_contracts: Mapped[int | None] = mapped_column(Integer)
    # 0088 (2026-12-02, skew board): the same reads at a constant 60 days
    iv60: Mapped[float | None] = mapped_column(Float)
    skew25_60: Mapped[float | None] = mapped_column(Float)
    put25_60: Mapped[float | None] = mapped_column(Float)
    call25_60: Mapped[float | None] = mapped_column(Float)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class GreeksChain(Base):
    """Per-strike snapshot. Heavier — 1/day + key intraday strikes."""

    __tablename__ = "greeks_chain"
    __table_args__ = (
        # 2026-11-20 (0066): root in the key - SPX (AM) and SPXW (PM) share expiry + strike on monthlies.
        UniqueConstraint(
            "symbol", "ts", "source", "root", "expiry", "strike", "cp", name="uq_greeks_chain_root"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))  # 'C' or 'P'
    oi: Mapped[int | None] = mapped_column(Integer)
    volume: Mapped[int | None] = mapped_column(Integer)
    delta: Mapped[float | None] = mapped_column(Float)
    gamma: Mapped[float | None] = mapped_column(Float)
    theta: Mapped[float | None] = mapped_column(Float)
    vega: Mapped[float | None] = mapped_column(Float)
    vanna: Mapped[float | None] = mapped_column(Float)
    charm: Mapped[float | None] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)
    gxoi: Mapped[float | None] = mapped_column(Float)
    dxoi: Mapped[float | None] = mapped_column(Float)
    vxoi: Mapped[float | None] = mapped_column(Float)
    cxoi: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32), default="convex")
    # 0066 chain bank (2026-11-20): option root (SPXW, NDXP ...; '' = not recorded), underlying price at the
    # snapshot, the contract's day VWAP and day close (option price), write time (naive Eastern).
    root: Mapped[str] = mapped_column(String(8), default="", server_default="")
    spot: Mapped[float | None] = mapped_column(Float)
    px_vwap: Mapped[float | None] = mapped_column(Float)
    px_close: Mapped[float | None] = mapped_column(Float)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)
    # 0082 (2026-11-25): minute chain bank (source 'convex_min', scripts/cvxmap/chain_bank_min.py) - the quote and the
    # vendor's measured buy / sell volume split (day-cumulative contracts), as the cockpit minute log carries them.
    bid: Mapped[float | None] = mapped_column(Float)
    ask: Mapped[float | None] = mapped_column(Float)
    vol_buy: Mapped[int | None] = mapped_column(Integer)
    vol_sell: Mapped[int | None] = mapped_column(Integer)


class TiltEvent(Base):
    """One Skew-tab tilt event (0082, 2026-11-25): calls / puts richer than normal for that minute of the day near
    the day's high / low / middle, a quadrant change, or a dealer re-price spike, with SPX 15 and 30 minutes later.
    Written nightly by scheduler/jobs/skew_tilt.py from the minute log + tas_prints (rule tilt-v0). Derived."""

    __tablename__ = "tilt_events"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    minute: Mapped[int] = mapped_column(SmallInteger, primary_key=True)   # minutes after midnight ET
    kind: Mapped[str] = mapped_column(String(32), primary_key=True)
    z_call: Mapped[float | None] = mapped_column(Float)
    z_put: Mapped[float | None] = mapped_column(Float)
    pos_in_range: Mapped[float | None] = mapped_column(Float)   # 0 = at the day's low so far, 1 = at the high
    spot: Mapped[float | None] = mapped_column(Float)
    chg_15m: Mapped[float | None] = mapped_column(Float)        # index points
    chg_30m: Mapped[float | None] = mapped_column(Float)
    chg_close: Mapped[float | None] = mapped_column(Float)      # 0087 (2026-12-02): SPX at the close minus spot
    strength: Mapped[float | None] = mapped_column(Float)       # spike: x normal
    rule: Mapped[str] = mapped_column(String(16), default="tilt-v0", server_default="tilt-v0")
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class FocusName(Base):
    """Mithil's focus names (2026-11-20): up to 4 single names a trading day, picked in the cockpit box.

    The picks drive the live ConvexValue focus pull (0-7 DTE, same fields as the index), whose minute files
    feed the cockpit like SPX / SPY / QQQ, and whose 5-minute snapshots land in greeks_chain /
    greeks_snapshots as source ``convex_focus``. A day's list can be changed until the 16:00 close that day (a name saved
    during the session goes live at once); after the close the box edits the next trading day."""

    __tablename__ = "focus_names"
    __table_args__ = (
        UniqueConstraint("day", "symbol", name="uq_focus_names_day_symbol"),
        UniqueConstraint("day", "slot", name="uq_focus_names_day_slot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    day: Mapped[date] = mapped_column(Date, index=True)  # the trading day the pick is for
    slot: Mapped[int] = mapped_column(Integer)  # 1-4, the order shown in the cockpit
    symbol: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(16), default="cockpit")  # where the pick was entered
    created_at: Mapped[datetime] = mapped_column(DateTime, default=eastern_now)  # naive Eastern


class OiChainDaily(Base):
    """Never-pruned per-(symbol, day) roll-up of ``oi_chain_eod``.

    ``oi_chain_eod`` is ~6M rows and pruned at ``OI_CHAIN_RETENTION_DAYS``; this
    keeps the few numbers the reports trend over forever (~450 rows/day): OI and
    volume by side, net greek-OI exposures, the 60-DTE call/put walls and a
    ~30-DTE ATM IV. Written by ``scheduler.jobs.oi_chain_daily`` (idempotent
    upsert on (symbol, ts)). Descriptor only (rule 4).
    """

    __tablename__ = "oi_chain_daily"
    __table_args__ = (UniqueConstraint("symbol", "ts", name="uq_oi_chain_daily"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    ts: Mapped[date] = mapped_column(Date, index=True)
    source: Mapped[str | None] = mapped_column(String(24))
    spot: Mapped[float | None] = mapped_column(Float)
    call_oi: Mapped[int | None] = mapped_column(BigInteger)
    put_oi: Mapped[int | None] = mapped_column(BigInteger)
    call_volume: Mapped[int | None] = mapped_column(BigInteger)
    put_volume: Mapped[int | None] = mapped_column(BigInteger)
    call_oi_change: Mapped[int | None] = mapped_column(BigInteger)
    put_oi_change: Mapped[int | None] = mapped_column(BigInteger)
    net_gxoi: Mapped[float | None] = mapped_column(Float)
    call_gxoi: Mapped[float | None] = mapped_column(Float)
    put_gxoi: Mapped[float | None] = mapped_column(Float)
    net_dxoi: Mapped[float | None] = mapped_column(Float)
    net_vxoi: Mapped[float | None] = mapped_column(Float)
    call_wall: Mapped[float | None] = mapped_column(Float)  # max call gxoi strike, dte<=60
    call_wall_gxoi: Mapped[float | None] = mapped_column(Float)
    put_wall: Mapped[float | None] = mapped_column(Float)  # max |put gxoi| strike, dte<=60
    put_wall_gxoi: Mapped[float | None] = mapped_column(Float)
    atm_iv_30d: Mapped[float | None] = mapped_column(Float)  # avg iv, 20-45 DTE, strike nearest spot
    n_contracts: Mapped[int | None] = mapped_column(Integer)


class WallLevel(Base):
    """THE owner table for call / put walls (2026-12-11 wall audit): one row per name x book day x book kind x
    DTE window, computed by the one shared definition (``greeks/wall_def.py``: raw OI since 12/21; rows from 12/12: raw OI + volume; before
    2026-12-12, the matched call/put OI view in matched_*; call wall
    at or above spot, put wall at or below it, own-IV fix on the 08:35 book). ``dte_max`` is the window the walls
    were picked over (0, 7, 30, 60), so a history can be read for the DTE you choose. The old wall columns on
    oi_chain_daily / compass_daily / sector_snapshots stay for one release as fixed-window copies. Derived;
    written by ``scheduler.jobs.wall_levels`` (upsert on the key). Descriptor only (rule 4)."""

    __tablename__ = "wall_levels"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    ts: Mapped[date] = mapped_column(Date, primary_key=True)             # the book's day
    book: Mapped[str] = mapped_column(String(4), primary_key=True)       # 'am' (08:35) | 'eod' (16:00 / vendor EOD)
    dte_max: Mapped[int] = mapped_column(Integer, primary_key=True)      # window: expiries 0..dte_max days out
    call_wall: Mapped[float | None] = mapped_column(Float)
    call_wall_gxoi: Mapped[float | None] = mapped_column(Float)
    put_wall: Mapped[float | None] = mapped_column(Float)
    put_wall_gxoi: Mapped[float | None] = mapped_column(Float)
    magnet: Mapped[float | None] = mapped_column(Float)                  # biggest gamma-OI strike either side
    magnet_gxoi: Mapped[float | None] = mapped_column(Float)
    spot: Mapped[float | None] = mapped_column(Float)
    matched_oi_removed: Mapped[float | None] = mapped_column(Float)      # contracts, both sides (matched view)
    # 0107 (2026-12-12): official = raw OI (+ volume until 12/21); the matched same-strike OI view beside it
    basis: Mapped[str | None] = mapped_column(String(40))
    matched_call_wall: Mapped[float | None] = mapped_column(Float)
    matched_put_wall: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String(24))               # the oi_chain_eod source of the book
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)       # eastern_now()


class PullCoverage(Base):
    """What each vendor pull actually holds (2026-12-12, Single Definition Plan stage 5): one row per source x
    symbol x pull stamp - expiries loaded vs listed, strike span vs spot. Read by the nightly coverage check
    (data_watch), never drawn on the map. Written by the ONE loader per vendor (od_chain_load for optionsdata.ai).
    Descriptor only (rule 4)."""

    __tablename__ = "pull_coverage"

    source: Mapped[str] = mapped_column(String(24), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    n_expiries: Mapped[int | None] = mapped_column(Integer)
    n_listed: Mapped[int | None] = mapped_column(Integer)
    first_expiry: Mapped[date | None] = mapped_column(Date)
    last_expiry: Mapped[date | None] = mapped_column(Date)
    strike_lo: Mapped[float | None] = mapped_column(Float)
    strike_hi: Mapped[float | None] = mapped_column(Float)
    spot: Mapped[float | None] = mapped_column(Float)
    lo_pct: Mapped[float | None] = mapped_column(Float)
    hi_pct: Mapped[float | None] = mapped_column(Float)
    rows: Mapped[int | None] = mapped_column(Integer)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class DataSource(Base):
    """Every place a live number can be pulled from, in the order the code tries them (2026-12-21, Mithil: "list what all
    area where we can pull live volm"). Rows = the registry in trading_intel/market/data_sources.py; ``share_pct`` /
    ``last_ok`` = what the live feed used last (SPX 0DTE volume). Written ONLY by sd_live.py through that module."""

    __tablename__ = "data_sources"

    concept: Mapped[str] = mapped_column(String(24), primary_key=True)
    source: Mapped[str] = mapped_column(String(24), primary_key=True)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    field: Mapped[str] = mapped_column(String(80), nullable=False)
    covers: Mapped[str] = mapped_column(String(120), nullable=False)
    refresh: Mapped[str] = mapped_column(String(24), nullable=False)
    side_known: Mapped[bool] = mapped_column(Boolean, nullable=False)
    stored_in: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(String(200))
    share_pct: Mapped[float | None] = mapped_column(Float)
    last_ok: Mapped[datetime | None] = mapped_column(DateTime)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)       # eastern_now()


class SourceCheck(Base):
    """One line per nightly check of one source against another (0121, 2026-12-22; Mithil: "We can use Schwab to verify
    trust"). ``value`` against ``limit_value`` -> status ok / off / not checked. Written ONLY by jobs/source_check.py."""

    __tablename__ = "source_checks"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    check_name: Mapped[str] = mapped_column(String(40), primary_key=True)
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    value: Mapped[float | None] = mapped_column(Float)
    limit_value: Mapped[float | None] = mapped_column(Float)
    n: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    note: Mapped[str | None] = mapped_column(String(300))
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)       # eastern_now()


class OdChainSnap(Base):
    """The live optionsdata.ai near chain every 15 minutes (2026-12-12, Mithil: "we are collecting more data, specifically
    OI chain" + "database is key"). One row per pull stamp x symbol x root x expiry x strike, call and put side by side,
    exactly as od_near.py pulled it (+-10% of spot, expiries to 60 days). Every minute of the same pull is also kept
    on disk (data/od_near/YYYYMMDD.ndjson.gz, never deleted). Inputs only: greeks are computed from these by
    trading_intel/greeks/defs.py, never stored twice. Written ONLY by od_near.py. Descriptor only (rule 4)."""

    __tablename__ = "od_chain_snap"

    ts: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    root: Mapped[str] = mapped_column(String(16), primary_key=True)
    expiry: Mapped[date] = mapped_column(Date, primary_key=True)
    strike: Mapped[float] = mapped_column(Float, primary_key=True)
    fam: Mapped[str | None] = mapped_column(String(4))
    spot: Mapped[float | None] = mapped_column(Float)
    call_oi: Mapped[float | None] = mapped_column(Float)
    put_oi: Mapped[float | None] = mapped_column(Float)
    call_vol: Mapped[float | None] = mapped_column(Float)
    put_vol: Mapped[float | None] = mapped_column(Float)
    call_iv: Mapped[float | None] = mapped_column(Float)
    put_iv: Mapped[float | None] = mapped_column(Float)
    call_mid: Mapped[float | None] = mapped_column(Float)
    put_mid: Mapped[float | None] = mapped_column(Float)
    call_gamma: Mapped[float | None] = mapped_column(Float)
    put_gamma: Mapped[float | None] = mapped_column(Float)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class SdLevel(Base):
    """The house-definition map numbers every minute (2026-12-12, Mithil decision 4: "map numbers also saved to the DB").
    One row per minute x symbol x book (0dte / week / month / all) from sd_live.py: gamma flip (official crossing inside
    3 expected moves) + zone flag + edge flag, vanna zero, max gamma level, GEX at spot, expected move and the IV used.
    Written ONLY by sd_live.py (+ 2026-12-20 the 08:35 'am835' row by scheduler/jobs/vanna_regime_am.py); read by
    flip_compare / the goal board / the Vanna tab. Descriptor only (rule 4)."""

    __tablename__ = "sd_levels"

    ts: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    book: Mapped[str] = mapped_column(String(8), primary_key=True)
    spot: Mapped[float | None] = mapped_column(Float)
    gamma_flip: Mapped[float | None] = mapped_column(Float)
    flip_edge: Mapped[bool | None] = mapped_column(Boolean)
    flip_zone: Mapped[bool | None] = mapped_column(Boolean)   # another crossing within 1% of the official one
    vanna_zero: Mapped[float | None] = mapped_column(Float)
    vanna_edge: Mapped[bool | None] = mapped_column(Boolean)
    max_gamma: Mapped[float | None] = mapped_column(Float)
    gex_at_spot_bn: Mapped[float | None] = mapped_column(Float)
    gross_bn: Mapped[float | None] = mapped_column(Float)
    em: Mapped[float | None] = mapped_column(Float)
    iv_h: Mapped[float | None] = mapped_column(Float)
    sessions: Mapped[float | None] = mapped_column(Float)
    n_contracts: Mapped[int | None] = mapped_column(Integer)
    same_as: Mapped[str | None] = mapped_column(String(8))
    note: Mapped[str | None] = mapped_column(String(120))
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)
    # 2026-12-20 (0116): vanna regime numbers (trading_intel/greeks/vanna_regime.py COLS) - book 'all' (sd_live, each
    # minute) and book 'am835' (the 08:35 SPX book, vanna_regime_am). OI-weighted, naive sign; $bn house units.
    vex_near_bn: Mapped[float | None] = mapped_column(Float)
    vex_all_bn: Mapped[float | None] = mapped_column(Float)
    vex_near_oi: Mapped[float | None] = mapped_column(Float)
    vex_c_near_bn: Mapped[float | None] = mapped_column(Float)
    vex_p_near_bn: Mapped[float | None] = mapped_column(Float)
    vex_c_all_bn: Mapped[float | None] = mapped_column(Float)
    vex_p_all_bn: Mapped[float | None] = mapped_column(Float)
    chex_near_bn: Mapped[float | None] = mapped_column(Float)
    chex_all_bn: Mapped[float | None] = mapped_column(Float)
    chex_near_oi: Mapped[float | None] = mapped_column(Float)
    chex_c_near_bn: Mapped[float | None] = mapped_column(Float)
    chex_p_near_bn: Mapped[float | None] = mapped_column(Float)
    chex_c_all_bn: Mapped[float | None] = mapped_column(Float)
    chex_p_all_bn: Mapped[float | None] = mapped_column(Float)
    gex_calls_bn: Mapped[float | None] = mapped_column(Float)
    gex_puts_bn: Mapped[float | None] = mapped_column(Float)
    oi_near: Mapped[float | None] = mapped_column(Float)
    oi_all: Mapped[float | None] = mapped_column(Float)
    iv_7d: Mapped[float | None] = mapped_column(Float)
    iv_30d: Mapped[float | None] = mapped_column(Float)


class OiChainEod(Base):
    """End-of-day wide (~180d) per-strike chain for the OI/flow change study.

    One row per (symbol, ts[day], expiry, strike, cp). Carries open interest,
    the vendor's day-over-day OI change (Convex ``oi_ch`` -> ``oi_change``),
    traded volume, signed greek-OI exposures and the raw greeks/iv. Day-over-day
    diffs (volume vs ΔOI vs ΔGEX) are computed downstream — regime descriptors,
    not signals (FlashAlpha rule 4).
    """

    __tablename__ = "oi_chain_eod"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "ts", "source", "expiry", "strike", "cp", name="uq_oi_chain_eod"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))  # 'C' or 'P'
    dte: Mapped[int | None] = mapped_column(Integer)
    oi: Mapped[int | None] = mapped_column(Integer)
    oi_change: Mapped[int | None] = mapped_column(Integer)
    volume: Mapped[int | None] = mapped_column(Integer)
    delta: Mapped[float | None] = mapped_column(Float)
    gamma: Mapped[float | None] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)
    gxoi: Mapped[float | None] = mapped_column(Float)
    dxoi: Mapped[float | None] = mapped_column(Float)
    vxoi: Mapped[float | None] = mapped_column(Float)
    # Closing quotes — a true mid (``(bid+ask)/2``) is what the Breeden-
    # Litzenberger density needs. Convex's ``price`` is the LAST TRADE and
    # ``theo`` its model value; neither is a quote.
    bid_price: Mapped[float | None] = mapped_column(Float)
    ask_price: Mapped[float | None] = mapped_column(Float)
    # Aggressor-split greek flow for the session (vendor-classified buy vs sell).
    # Day-cumulative and VOLUME-scaled, so this is today's signed FLOW, not a
    # position: ``gammas_buy - gammas_sell`` is net customer-initiated gamma,
    # and the dealer takes the other side. Unlike ``gxoi`` (gamma x open
    # interest) these carry a real side rather than an assumed one.
    gammas_buy: Mapped[float | None] = mapped_column(Float)
    gammas_sell: Mapped[float | None] = mapped_column(Float)
    deltas_buy: Mapped[float | None] = mapped_column(Float)
    deltas_sell: Mapped[float | None] = mapped_column(Float)
    # 2026-11-21 (0070): the day's SIGNED contract volume / premium (vendor aggressor split). Filled only by the
    # SPX full-chain step (source "cvx_full" / "cvx_full_set": every expiry, +-50%); NULL on every other row.
    vol_buy: Mapped[float | None] = mapped_column(Float)
    vol_sell: Mapped[float | None] = mapped_column(Float)
    val_buy: Mapped[float | None] = mapped_column(Float)
    val_sell: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32), default="convex")


class GexRolling(Base):
    """Long-dated (rolling) total GEX per symbol — EOD cadence.

    ``gex_total`` is net signed gxoi (calls +, puts -) summed across every
    expiration within ``window_days`` (default ~180 / 6 months). Tracks
    directional positioning drift over time. Paired with per-expiration detail
    in ``gex_term``.
    """

    __tablename__ = "gex_rolling"
    __table_args__ = (UniqueConstraint("symbol", "ts", "source", name="uq_gex_rolling"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)
    spot: Mapped[float | None] = mapped_column(Float)
    window_days: Mapped[int] = mapped_column(Integer)
    gex_total: Mapped[float | None] = mapped_column(Float)  # net signed gxoi over window
    n_expirations: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32), default="convex")


class GexTerm(Base):
    """Per-expiration net gxoi (term structure) for a rolling snapshot.

    One row per expiration; ties back to a ``gex_rolling`` row by the natural
    key (symbol, ts, source).
    """

    __tablename__ = "gex_term"
    __table_args__ = (UniqueConstraint("symbol", "ts", "source", "expiration", name="uq_gex_term"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)
    expiration: Mapped[date] = mapped_column(Date)
    dte: Mapped[int | None] = mapped_column(Integer)
    gex: Mapped[float | None] = mapped_column(Float)  # net signed gxoi for this expiration
    source: Mapped[str] = mapped_column(String(32), default="convex")


# ── VIX / macro ────────────────────────────────────────────────────────


class VixData(Base):
    __tablename__ = "vix_data"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    vix: Mapped[float | None] = mapped_column(Float)
    vvix: Mapped[float | None] = mapped_column(Float)
    move: Mapped[float | None] = mapped_column(Float)
    hy_oas: Mapped[float | None] = mapped_column(Float)
    ig_oas: Mapped[float | None] = mapped_column(Float)
    vix_sd20: Mapped[float | None] = mapped_column(Float)
    vvix_sd20: Mapped[float | None] = mapped_column(Float)
    vega_zone: Mapped[str | None] = mapped_column(String(16))  # low/mid/high
    # CBOE index term structure (persisted from vix_snapshot) + variance risk premium
    vix9d: Mapped[float | None] = mapped_column(Float)
    vix3m: Mapped[float | None] = mapped_column(Float)
    vix6m: Mapped[float | None] = mapped_column(Float)
    vrp: Mapped[float | None] = mapped_column(Float)  # VIX - SPX 20d realized vol (vol pts)
    # 2026-12-10 (alembic 0102, safety page repair checklist): Nasdaq-100 + Russell 2000 vol index closes
    vxn: Mapped[float | None] = mapped_column(Float)
    rvx: Mapped[float | None] = mapped_column(Float)


class MacroSeries(Base):
    """FRED macro series, one row per series per observation (alembic 0103, 2026-12-10).

    Raw owner table for the Swing Go/No-Go recession checks (trading_intel/market/swing_gate.py): T10Y3M, DGS10,
    DTB3, SAHMREALTIME, UNRATE, ICSA, IC4WSA, NFCI, STLFSI4, BAA10Y. ``available_date`` = FRED realtime_start of the
    stored value (no look-ahead). Writer: scheduler/jobs/macro_series.py. Descriptor data (rule 4).
    """

    __tablename__ = "macro_series"

    series_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    available_date: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="fred")
    ingested_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class VixExpiration(Base):
    """Standard (monthly) VIX expiration calendar — one row per settlement date.

    Fully deterministic (Cboe spec: the Wednesday 30 days before the following
    month's third-Friday SPX expiration, rolled back on holidays). Computed and
    upserted by ``scheduler/jobs/vix_expirations.py`` from ``vol.vix_calendar``;
    no vendor call. ``spx_ref_expiry`` is the paired SPX third Friday and
    ``holiday_adjusted`` flags rows that rolled off the normal Wednesday.
    Descriptive calendar data, not a signal (FlashAlpha rule 4).
    """

    __tablename__ = "vix_expirations"

    expiration: Mapped[date] = mapped_column(Date, primary_key=True)
    spx_ref_expiry: Mapped[date] = mapped_column(Date)
    holiday_adjusted: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[date] = mapped_column(Date)


class VolRichness(Base):
    """Daily vol-richness scan row per (symbol, trading-day, horizon).

    IV-vs-forward-RV variance-risk-premium standardized to the name's own
    trailing history (``vrp_pctile`` / ``iv_rank``), plus the term/skew context
    and the VEGA/VIX regime-gated descriptive ``label``. Populated EOD by
    ``scheduler/jobs/vol_richness.py`` from STORED data only.

    **UN-PRUNED on purpose:** this is the long IV/VRP percentile baseline the
    standardization reads back (``oi_chain_eod`` prunes at 90d, so it can't serve
    that role). Descriptor only — never a signal (FlashAlpha rule 4).
    """

    __tablename__ = "vol_richness"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", "horizon_dte", name="uq_vol_richness"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)  # trading day
    horizon_dte: Mapped[int] = mapped_column(Integer)  # 30 / 60
    iv_atm: Mapped[float | None] = mapped_column(Float)
    fcst_rv: Mapped[float | None] = mapped_column(Float)
    vrp_pts: Mapped[float | None] = mapped_column(Float)
    vrp_pctile: Mapped[float | None] = mapped_column(Float)
    iv_rank: Mapped[float | None] = mapped_column(Float)
    term_slope: Mapped[float | None] = mapped_column(Float)
    skew_25d: Mapped[float | None] = mapped_column(Float)
    regime_zone: Mapped[str | None] = mapped_column(String(16))  # low/mid/high
    richness_score: Mapped[float | None] = mapped_column(Float)
    label: Mapped[str | None] = mapped_column(String(64))


class SkewSnapshot(Base):
    """Daily per-name volatility-skew descriptor row per (symbol, day, horizon).

    Captures the FX-convention surface coordinates at 10D and 25D - risk
    reversals (``iv_put_d - iv_call_d``) and butterflies (``avg(wing) - atm``) -
    along with their trailing-window percentiles (63d / 252d), the front-vs-back
    skew slope, the name's 60d VIX beta, the abnormal RR (the residual of
    ``Drr_25d`` after removing what the name's VIX-beta predicts from ``DSDEX``),
    a shift-vs-slide label decomposing the day's surface move, and a descriptive
    summary ``label``. Populated EOD by ``scheduler/jobs/skew_snapshots.py`` from
    STORED data only.

    **UN-PRUNED on purpose:** this is the long skew percentile baseline the
    standardization reads back (``oi_chain_eod`` prunes at 90d, so it can't serve
    that role). Per ADR-003 (revision 2), skew is signal-eligible - but rule 4's
    architectural constraint stands: only ``strategies/skew.py`` writes to
    ``signals``; this descriptor table stays under ``vol/``.
    """

    __tablename__ = "skew_snapshots"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", "horizon_dte", name="uq_skew_snapshots"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)  # trading day
    horizon_dte: Mapped[int] = mapped_column(Integer)  # 30 / 60 / 90 / 180 / 365
    atm_iv: Mapped[float | None] = mapped_column(Float)
    rr_10d: Mapped[float | None] = mapped_column(Float)
    rr_25d: Mapped[float | None] = mapped_column(Float)
    bf_10d: Mapped[float | None] = mapped_column(Float)
    bf_25d: Mapped[float | None] = mapped_column(Float)
    rr_25d_pctile_63d: Mapped[float | None] = mapped_column(Float)
    rr_25d_pctile_252d: Mapped[float | None] = mapped_column(Float)
    bf_25d_pctile_252d: Mapped[float | None] = mapped_column(Float)
    front_back_rr_slope: Mapped[float | None] = mapped_column(Float)
    vix_beta_60d: Mapped[float | None] = mapped_column(Float)
    rr_25d_abnormal: Mapped[float | None] = mapped_column(Float)
    shift_slide_label: Mapped[str | None] = mapped_column(String(16))
    label: Mapped[str | None] = mapped_column(String(64))


class IvTenorSnapshot(Base):
    """Daily constant-maturity forward-IV row per (symbol, day, tenor).

    The index-ETF complement to ``skew_snapshots``: SPY / QQQ / SPX are kept
    OUT of the per-strike persisters (``CHAIN_EXCLUDE_ROOTS``), so the delta-
    surface machinery that feeds ``skew_snapshots`` has no stored chain for
    them. This table is populated EOD by ``scheduler/jobs/iv_tenor_snapshots.py``
    from a LIVE Convex chain pull (no per-strike rows persisted) — the surface is
    built in memory and only this small aggregate row is written.

    Each row is one *constant-maturity* tenor (``tenor_dte`` = 30 / 90 days),
    interpolated in total-variance space across the listed expiries so the
    historical line never sawtooths as expiries roll. Wings are stored per side
    in the equity sign convention: ``iv_put_*`` is the downside (-Δ) wing,
    ``iv_call_*`` the upside (+Δ) wing; 50Δ ≡ ATM is ``iv_atm``. A 25Δ risk
    reversal is therefore ``iv_put_25d - iv_call_25d`` at read time.

    Regime descriptor only (FlashAlpha rule 4) — emits no signals.
    """

    __tablename__ = "iv_tenor_snapshots"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", "tenor_dte", name="uq_iv_tenor_snapshots"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)  # trading day
    tenor_dte: Mapped[int] = mapped_column(Integer)  # constant maturity: 30 / 90
    iv_atm: Mapped[float | None] = mapped_column(Float)  # 50Δ ATM IV (decimal)
    iv_call_15d: Mapped[float | None] = mapped_column(Float)  # +15Δ upside wing
    iv_put_15d: Mapped[float | None] = mapped_column(Float)  # -15Δ downside wing
    iv_call_25d: Mapped[float | None] = mapped_column(Float)  # +25Δ upside wing
    iv_put_25d: Mapped[float | None] = mapped_column(Float)  # -25Δ downside wing
    spot: Mapped[float | None] = mapped_column(Float)  # underlying at capture
    n_expiries: Mapped[int | None] = mapped_column(Integer)  # expiries in the interp


class LetfSharesSnapshot(Base):
    """Daily shares-outstanding snapshot per (symbol, trading day) for LETFs.

    The primitive behind LETF net creation/redemption (issuance) flow. FMP's
    stable tier serves only the CURRENT shares figure, so ``scheduler/jobs/
    letf_flows.py`` snapshots it EOD and banks the series forward; Δshares, net
    issuance $ (= Δshares × price), issuer buckets, and the k(k-1)·assets·return
    forced-rebalance estimate are all computed downstream from this raw series.

    ``nav`` is the fund NAV/close at capture (joined from the price layer) so the
    $-flow descriptor is self-contained; ``vendor_date`` is the vendor's stated
    as-of for the shares figure (may lag ``ts``). Unique on (symbol, ts) for
    idempotent daily upserts (rule 5). Regime descriptor only (rule 4) — no signals.
    """

    __tablename__ = "letf_shares_snapshots"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", name="uq_letf_shares_snapshots"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)  # our snapshot trading day
    shares_outstanding: Mapped[int] = mapped_column(BigInteger)  # whole shares
    float_shares: Mapped[int | None] = mapped_column(BigInteger)  # free float, if given
    nav: Mapped[float | None] = mapped_column(Float)  # fund NAV/close at capture
    vendor_date: Mapped[date | None] = mapped_column(Date)  # vendor as-of for shares
    source: Mapped[str | None] = mapped_column(String(32))  # vendor tag (shares-float/quote)


class IndexSkewDaily(Base):
    """Index-level skew snapshot per trading day.

    Stores Cboe SKEW (third-moment estimator), Nations SkewDex (``SDEX`` -
    ATM-vs-1-sigma-OTM-put SPY skew), our own SPX 25-delta RR and its trailing
    percentile, mirrored VVIX, and the VIX-options-derived tail-hedging
    composite. Populated EOD by ``scheduler/jobs/index_skew.py``. Per ADR-003
    sections 2.3 and 3.4.
    """

    __tablename__ = "index_skew_daily"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    cboe_skew: Mapped[float | None] = mapped_column(Float)
    sdex: Mapped[float | None] = mapped_column(Float)
    spx_rr_25d_30d: Mapped[float | None] = mapped_column(Float)
    spx_rr_pctile_252d: Mapped[float | None] = mapped_column(Float)
    # 0081: 25-delta put IV / call IV at 30d - skew with the vol level taken out (the Sell Gate's skew sign)
    spx_skew_ratio_30d: Mapped[float | None] = mapped_column(Float)
    spx_skew_ratio_pctile_252d: Mapped[float | None] = mapped_column(Float)
    sdex_pctile_252d: Mapped[float | None] = mapped_column(Float)
    vvix: Mapped[float | None] = mapped_column(Float)
    vix_call_skew_25d: Mapped[float | None] = mapped_column(Float)
    vix_call_oi_share: Mapped[float | None] = mapped_column(Float)
    vix_tail_hedging_score: Mapped[float | None] = mapped_column(Float)
    # Nations Indexes family — added in migration 0022.
    # ``voli`` / ``tdex`` are Yahoo-sourced (^VOLI, ^TDEX).
    # ``*_proxy`` are computed from the SPX delta surface — Nations does not
    # publish CallDex/PutDex/RiskDex on Yahoo (subscription only); the proxies
    # use IV at 15Δ (≈1-sigma OTM) @ 30d, which carries the same regime info.
    voli: Mapped[float | None] = mapped_column(Float)
    voli_pctile_252d: Mapped[float | None] = mapped_column(Float)
    tdex: Mapped[float | None] = mapped_column(Float)
    tdex_pctile_252d: Mapped[float | None] = mapped_column(Float)
    calldex_proxy: Mapped[float | None] = mapped_column(Float)
    calldex_proxy_pctile_252d: Mapped[float | None] = mapped_column(Float)
    putdex_proxy: Mapped[float | None] = mapped_column(Float)
    putdex_proxy_pctile_252d: Mapped[float | None] = mapped_column(Float)
    riskdex_proxy: Mapped[float | None] = mapped_column(Float)
    riskdex_proxy_pctile_252d: Mapped[float | None] = mapped_column(Float)
    # VIX decomposition family — migration 0023. Term-structure raw tenors +
    # the five derived dimension descriptors the regime classifier reads.
    vix9d: Mapped[float | None] = mapped_column(Float)
    vix3m: Mapped[float | None] = mapped_column(Float)
    vix6m: Mapped[float | None] = mapped_column(Float)
    vix_voli_spread: Mapped[float | None] = mapped_column(Float)
    vix_term_9d_30d: Mapped[float | None] = mapped_column(Float)
    vix_term_3m_30d: Mapped[float | None] = mapped_column(Float)
    vix_spx_beta_60d: Mapped[float | None] = mapped_column(Float)
    vvix_vix_ratio: Mapped[float | None] = mapped_column(Float)
    vix_options_richness: Mapped[float | None] = mapped_column(Float)
    # Cboe implied-correlation / dispersion family — migration 0025.
    # ``cor1m`` / ``cor3m``: Cboe CDN, then FMP (Yahoo until 2026-11-14). High = correlation
    # (index-vol-led) regime; low = dispersion. ``cor1m - cor3m`` is the
    # correlation-curve slope (positive = near-term correlation stress).
    cor1m: Mapped[float | None] = mapped_column(Float)
    cor1m_pctile_252d: Mapped[float | None] = mapped_column(Float)
    cor3m: Mapped[float | None] = mapped_column(Float)
    cor3m_pctile_252d: Mapped[float | None] = mapped_column(Float)
    # Cboe constituent-vol / dispersion family — migration 0027.
    # ``vixeq`` (^VIXEQ) is single-stock vol; ``dspx`` (^DSPX) the official
    # dispersion index (DSPX^2 = VIXEQ^2 - VIX^2). ``vixeq_vix_spread`` =
    # VIXEQ - VIX (wide = high dispersion / low correlation).
    vixeq: Mapped[float | None] = mapped_column(Float)
    vixeq_pctile_252d: Mapped[float | None] = mapped_column(Float)
    dspx: Mapped[float | None] = mapped_column(Float)
    dspx_pctile_252d: Mapped[float | None] = mapped_column(Float)
    vixeq_vix_spread: Mapped[float | None] = mapped_column(Float)
    # Cboe 3-month delta implied correlation — migration 0073 (2026-11-22, Correlation Fuse).
    # ``cor10d`` = 10-delta call (upside) wing, ``cor90d`` = 90-delta call = 10-delta put (downside).
    cor10d: Mapped[float | None] = mapped_column(Float)
    cor90d: Mapped[float | None] = mapped_column(Float)


class VixOptionsChain(Base):
    """EOD snapshot of one VIX options chain row (per ts/expiry/strike/kind).

    Pulled via ``OptionsDataSource.vix_chain`` by
    ``scheduler/jobs/vix_options.py``. The dashboard reads this for the
    VIX-options view; the EOD index-skew job aggregates it into
    ``index_skew_daily``.
    """

    __tablename__ = "vix_options_chain"
    __table_args__ = (
        UniqueConstraint(
            "ts", "expiration", "strike", "opt_kind", name="uq_vix_options_chain"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[date] = mapped_column(Date)
    expiration: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    opt_kind: Mapped[str] = mapped_column(String(4))  # call / put
    delta: Mapped[float | None] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)
    oi: Mapped[float | None] = mapped_column(Float)
    oi_change: Mapped[float | None] = mapped_column(Float)
    volume: Mapped[float | None] = mapped_column(Float)


class DeltaFlow(Base):
    """Intraday cumulative traded delta-notional per symbol/snapshot.

    Five-minute snapshots of the running dollar-delta of the day's option flow,
    split call vs put and ALL expiries vs the NEXT (nearest) expiry. Powers the
    delta-notional flow chart (price overlaid with cumulative call/put delta).
    Written by ``scheduler/jobs/delta_flow.py``. Descriptor only (rule 4).
    """

    __tablename__ = "delta_flow"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", "source", name="uq_delta_flow"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)  # 5-min slot
    spot: Mapped[float | None] = mapped_column(Float)
    next_expiry: Mapped[date | None] = mapped_column(Date)
    call_notional_all: Mapped[float | None] = mapped_column(Float)
    put_notional_all: Mapped[float | None] = mapped_column(Float)
    call_notional_next: Mapped[float | None] = mapped_column(Float)
    put_notional_next: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32), default="convex")


class LiveGex(Base):
    """Intraday (live) per-strike GEX snapshot — delta-band, pruned at EOD.

    Refreshed every few minutes during RTH for the live GEX view, filtered to the
    near-the-money delta band (|delta| ~0.30-0.70). Rows are pruned at end of day
    (the daily ``greeks_chain`` / ``greeks_snapshots`` stay for historical trend).
    Descriptor only — not a signal (FlashAlpha rule 4).
    """

    __tablename__ = "live_gex"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", "strike", "cp", "expiry", name="uq_live_gex"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))  # 'C' or 'P'
    expiry: Mapped[date | None] = mapped_column(Date)  # per-expiry decomposition
    spot: Mapped[float | None] = mapped_column(Float)
    delta: Mapped[float | None] = mapped_column(Float)
    gamma: Mapped[float | None] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)
    gxoi: Mapped[float | None] = mapped_column(Float)
    dxoi: Mapped[float | None] = mapped_column(Float)
    oi: Mapped[float | None] = mapped_column(Float)  # open interest (for charm/vanna exposure)
    vanna: Mapped[float | None] = mapped_column(Float)  # raw greek; exposure = vanna * oi
    charm: Mapped[float | None] = mapped_column(Float)  # raw greek; exposure = charm * oi
    # Today's signed flow from ConvexValue ``flowsum`` (migration 0018). Nullable
    # — until the NAS image is rebuilt to pull flow, these stay NULL and the
    # gamma-profile / force-attribution consumers fall back to OI-only.
    volm_buy: Mapped[float | None] = mapped_column(Float)
    volm_sell: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32), default="convex")


# ── Earnings ───────────────────────────────────────────────────────────


class EarningsEvent(Base):
    __tablename__ = "earnings_events"
    # (symbol, date) unique so the earn_cal collector can upsert idempotently
    # (CLAUDE.md rule 5). Added by migration 0037; the table itself is 0001.
    __table_args__ = (UniqueConstraint("symbol", "date", name="uq_earnings_events"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    date: Mapped[date] = mapped_column(Date)
    time: Mapped[str | None] = mapped_column(String(8))  # 'BMO' or 'AMC'
    actual: Mapped[float | None] = mapped_column(Float)
    estimate: Mapped[float | None] = mapped_column(Float)
    surprise_pct: Mapped[float | None] = mapped_column(Float)
    read_through_class: Mapped[str | None] = mapped_column(String(32))
    peer_impacts: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class PreEarningsStraddle(Base):
    """The implied expected-move BASELINE captured just before an earnings print.

    The EM-break detector (``earnings/em_break.py``) needs the options-implied
    range as it stood pre-earnings to measure how far the realized gap broke it.
    The ``pre_earnings_straddle`` collector snapshots the ~30-DTE (earnings-
    bracketing) ATM straddle for each name with an upcoming ``earnings_events``
    date and upserts one row per (symbol, earnings_date) — so the row always holds
    the freshest pre-print read. ``em_pct`` = ``straddle / spot``.

    Regime descriptor input only (FlashAlpha rule 4).
    """

    __tablename__ = "pre_earnings_straddle"
    __table_args__ = (
        UniqueConstraint("symbol", "earnings_date", name="uq_pre_earnings_straddle"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    earnings_date: Mapped[date] = mapped_column(Date)
    snap_ts: Mapped[datetime] = mapped_column(DateTime)
    dte: Mapped[int | None] = mapped_column(Integer)
    straddle: Mapped[float | None] = mapped_column(Float)
    em_pct: Mapped[float | None] = mapped_column(Float)  # straddle / spot
    atm_iv: Mapped[float | None] = mapped_column(Float)
    spot: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32), default="convex")


# ── Macro themes (Layer 1: pgvector) ──────────────────────────────────


class Theme(Base):
    __tablename__ = "themes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    scope: Mapped[str] = mapped_column(Enum("macro", "sector", "company", name="theme_scope"))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("themes.id"))


class ThemeObservation(Base):
    __tablename__ = "theme_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    theme_id: Mapped[int] = mapped_column(ForeignKey("themes.id"))
    symbol: Mapped[str | None] = mapped_column(String(16))
    date: Mapped[date] = mapped_column(Date)
    sentiment: Mapped[float | None] = mapped_column(Float)  # -1.0 to 1.0
    source_doc_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    quote_text: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    path: Mapped[str] = mapped_column(String(512))
    source: Mapped[str | None] = mapped_column(String(32))  # internal, broker, sec, etc.
    type: Mapped[str | None] = mapped_column(String(32))  # pdf, transcript, etc.
    kind: Mapped[str] = mapped_column(
        String(16), server_default="methodology", default="methodology", nullable=False
    )  # methodology (LLM reasoning) | research (company/theme RAG)
    # DB column is timestamptz (drift report 2026-11-19): store an aware UTC instant.
    ingested_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(UTC))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    page_count: Mapped[int | None] = mapped_column(Integer)


# Note: Chunk model with pgvector requires the pgvector extension to be
# installed in Postgres. The Vector column type is imported lazily.
class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_idx", name="uq_chunks_doc_idx",
                         postgresql_nulls_not_distinct=True),   # 2026-11-19 (0059)
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    chunk_idx: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    # embedding column added via migration using pgvector's Vector type
    theme_ids: Mapped[list[int] | None] = mapped_column(ARRAY(Integer))
    symbols: Mapped[list[str] | None] = mapped_column(ARRAY(String(16)))
    date: Mapped[date | None] = mapped_column(Date)


# ── Signals + alerts ───────────────────────────────────────────────────


class Signal(Base):
    """All triggered signals. Only `strategies/*` modules write to this table."""

    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime)
    symbol: Mapped[str] = mapped_column(String(16))
    signal_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    confidence: Mapped[float | None] = mapped_column(Float)


class PipelineRun(Base):
    """One scheduled job run (2026-11-19, CLAUDE.md rule 5): start / finish / status / rows / error.

    Written by ``trading_intel.scheduler.track``. ``run_date`` is the Eastern session date the
    job ran for; ``status`` is running / ok / failed. Times are naive Eastern."""

    __tablename__ = "pipeline_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job: Mapped[str] = mapped_column(String(64), index=False)
    run_date: Mapped[date] = mapped_column(Date)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=eastern_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(16), default="running")
    rows_attempted: Mapped[int | None] = mapped_column(Integer)
    rows_written: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    host: Mapped[str | None] = mapped_column(String(64))


class SignalOutcome(Base):
    """Realized outcome of a signal — the P6 backtest ledger (bank-forward).

    The ``em_break_validation`` job walks ``quotes_daily`` forward from each banked
    ``EM_BREAK_REENTRY`` signal and records whether the call-wall target or the
    put-wall stop was hit first, with the R-multiple. Read-only analytics on top of
    ``signals`` (never mutates it). One row per signal (unique ``signal_id``); an
    OPEN trade is re-evaluated and overwritten until it closes. See
    ``docs/em_break_backtest.md``.
    """

    __tablename__ = "signal_outcomes"
    __table_args__ = (UniqueConstraint("signal_id", name="uq_signal_outcomes_signal"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id"))
    symbol: Mapped[str] = mapped_column(String(16))
    signal_type: Mapped[str] = mapped_column(String(64))
    entry_date: Mapped[date] = mapped_column(Date)
    entry: Mapped[float | None] = mapped_column(Float)
    target: Mapped[float | None] = mapped_column(Float)
    stop: Mapped[float | None] = mapped_column(Float)
    result: Mapped[str | None] = mapped_column(String(8))  # win / loss / open
    exit_date: Mapped[date | None] = mapped_column(Date)
    exit_price: Mapped[float | None] = mapped_column(Float)
    days_held: Mapped[int | None] = mapped_column(Integer)
    r_multiple: Mapped[float | None] = mapped_column(Float)
    conviction: Mapped[float | None] = mapped_column(Float)
    max_days: Mapped[int | None] = mapped_column(Integer)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime, default=eastern_now)


# ── AM summaries ──────────────────────────────────────────────────────


class AmSummary(Base):
    __tablename__ = "am_summaries"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    markdown: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON)
    claude_model: Mapped[str | None] = mapped_column(String(64))
    tokens_used: Mapped[int | None] = mapped_column(Integer)


# ── Intraday 0DTE/1DTE volume-weighted flow ────────────────────────────


class IntradayFlow(Base):
    """Per-strike intraday 0DTE/1DTE volume-weighted exposures.

    Populated by the 5-minute ``intraday_flow`` collector for a focused symbol
    set (SPX/SPY/QQQ) at a tight strike range. Each row carries the raw greeks
    and traded volume plus the volume-weighted gamma/delta/vanna/charm — both
    on cumulative day volume (``*_vol``) and on the per-cycle increment
    (``*_vol_iv``). The aggregate intraday time series is derived by summing the
    ``*_vol`` columns per ``ts``; the per-strike bars use the latest ``ts``.

    Regime descriptor only (FlashAlpha rule 4) — no signals.
    """

    __tablename__ = "intraday_flow"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "ts", "source", "expiry", "strike", "cp", name="uq_intraday_flow"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(32), default="convex")
    expiry: Mapped[date] = mapped_column(Date)
    dte: Mapped[int | None] = mapped_column(Integer)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))  # 'C' or 'P'
    spot: Mapped[float | None] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)
    gamma: Mapped[float | None] = mapped_column(Float)
    delta: Mapped[float | None] = mapped_column(Float)
    vanna: Mapped[float | None] = mapped_column(Float)
    charm: Mapped[float | None] = mapped_column(Float)
    volume: Mapped[int | None] = mapped_column(Integer)  # cumulative day volume
    volume_interval: Mapped[int | None] = mapped_column(Integer)  # fresh vs prior cycle
    # Cumulative-volume-weighted exposures.
    gamma_vol: Mapped[float | None] = mapped_column(Float)
    delta_vol: Mapped[float | None] = mapped_column(Float)
    vanna_vol: Mapped[float | None] = mapped_column(Float)
    charm_vol: Mapped[float | None] = mapped_column(Float)
    # Interval-volume-weighted exposures.
    gamma_vol_iv: Mapped[float | None] = mapped_column(Float)
    delta_vol_iv: Mapped[float | None] = mapped_column(Float)
    vanna_vol_iv: Mapped[float | None] = mapped_column(Float)
    charm_vol_iv: Mapped[float | None] = mapped_column(Float)


# ── Options flow snapshots ─────────────────────────────────────────────


class FlowSnapshot(Base):
    """Aggregate options-flow snapshot per symbol/timestamp.

    Populated by the ``flow_snapshot`` collector from ConvexValue flow + time &
    sales: call/put premium notional, the put/call tilt, net premium, the
    largest prints (``top_prints`` JSON) and notable multi-leg packages
    (``packages`` JSON). Powers the Flow dashboard page.

    Regime descriptor only (FlashAlpha rule 4) — never a signal.
    """

    __tablename__ = "flow_snapshots"
    __table_args__ = (UniqueConstraint("symbol", "ts", "source", name="uq_flow_snapshots"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(32), default="convex")
    call_notional: Mapped[float | None] = mapped_column(Float)
    put_notional: Mapped[float | None] = mapped_column(Float)
    net_premium: Mapped[float | None] = mapped_column(Float)
    put_call_ratio: Mapped[float | None] = mapped_column(Float)
    tilt: Mapped[str | None] = mapped_column(String(32))
    n_prints: Mapped[int | None] = mapped_column(Integer)
    top_prints: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    packages: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)


# ── Options time & sales (Phase 3 — NAS tape capture) ──────────────────


class TasPrint(Base):
    """One large option print captured from the market-wide time-and-sales tape.

    The ``tas`` feed is live-only and market-wide; the NAS ``tas_capture_job``
    polls it during RTH, keeps prints with ``notional >= TAS_MIN_PREMIUM`` and
    upserts them here (one decoded row per print). ``symbol`` is the raw Convex
    contract (``.NVDA260619C230``); ``root``/``expiry``/``strike``/``cp`` are the
    decoded fields. Raw prints are pruned at ``TAS_RETENTION_DAYS`` (the small
    per-day roll-up is kept long-term). Descriptive flow only — never a signal
    (FlashAlpha rule 4). Idempotent via the natural print key.
    """

    __tablename__ = "tas_prints"
    __table_args__ = (
        UniqueConstraint(
            "ts", "symbol", "price", "size", "source", name="uq_tas_prints",
            postgresql_nulls_not_distinct=True,  # 0059 (2026-11-19): NULLs can't slip past the key
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime)  # when we pulled it (ET)
    ts: Mapped[datetime] = mapped_column(DateTime)  # vendor print time
    trade_date: Mapped[date] = mapped_column(Date)  # session day (grouping / prune)
    symbol: Mapped[str] = mapped_column(String(32))  # raw contract, e.g. .NVDA260619C230
    root: Mapped[str | None] = mapped_column(String(16))
    expiry: Mapped[date | None] = mapped_column(Date)
    strike: Mapped[float | None] = mapped_column(Float)
    cp: Mapped[str | None] = mapped_column(String(1))  # 'C' or 'P'
    side: Mapped[str | None] = mapped_column(String(8))  # buy / sell / mid / unknown
    price: Mapped[float | None] = mapped_column(Float)
    size: Mapped[int | None] = mapped_column(Integer)
    notional: Mapped[float | None] = mapped_column(Float)  # price * size * 100
    spot: Mapped[float | None] = mapped_column(Float)
    delta: Mapped[float | None] = mapped_column(Float)
    gamma: Mapped[float | None] = mapped_column(Float)
    vega: Mapped[float | None] = mapped_column(Float)
    theta: Mapped[float | None] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)
    condition: Mapped[str | None] = mapped_column(String(8))  # exchange_sale_conditions code
    is_sweep: Mapped[bool | None] = mapped_column(Boolean)  # ISO sweep (condition == 'I')
    # 0062 (2026-11-19): gth / pre / rth / post / curb from the print time (trading_intel.tape_sessions).
    # NULL = captured before 11/20 (RTH-only capture then).
    session: Mapped[str | None] = mapped_column(String(5))
    is_block: Mapped[bool | None] = mapped_column(Boolean)  # negotiated / large block
    is_financing: Mapped[bool | None] = mapped_column(Boolean)  # deep-ITM call / LEAP (non-directional)
    leg_group: Mapped[str | None] = mapped_column(String(24))  # same-poll structure cluster id
    # 2026-11-04 (0052): where the print traded vs its own quote at trade time
    # (at_ask / at_bid / mid / inside / outside / no_quote) + the vendor's spread-leg flag.
    quote_loc: Mapped[str | None] = mapped_column(String(8))
    spread_leg: Mapped[bool | None] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(String(32), default="convex")
    # 2026-12-19 (0113): the print's own quote at trade time (vendor bid_price / ask_price) - was read only to
    # set quote_loc and dropped. Gives every leg of a package its exact mid at the print, any strike.
    bid: Mapped[float | None] = mapped_column(Float)
    ask: Mapped[float | None] = mapped_column(Float)


class TasSessionFlow(Base):
    """Per-(trade_date, session, root) roll-up of the option tape (0062, 2026-11-19).

    Same numbers as ``tas_daily_flow`` split by session (gth / pre / rth / post / curb), so the
    overnight and pre-market flow survive the 30-day raw-print prune. Built by ``tas_daily_rollup``.
    Descriptive only (rule 4)."""

    __tablename__ = "tas_session_flow"
    __table_args__ = (
        UniqueConstraint("trade_date", "session", "root", name="uq_tas_session_flow"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    session: Mapped[str] = mapped_column(String(5))
    root: Mapped[str] = mapped_column(String(16))
    prints: Mapped[int | None] = mapped_column(Integer)
    contracts: Mapped[float | None] = mapped_column(Float)
    total_notional: Mapped[float | None] = mapped_column(Float)
    call_notional: Mapped[float | None] = mapped_column(Float)
    put_notional: Mapped[float | None] = mapped_column(Float)
    buy_notional: Mapped[float | None] = mapped_column(Float)
    sell_notional: Mapped[float | None] = mapped_column(Float)
    net_dollar_delta: Mapped[float | None] = mapped_column(Float)  # buy +, sell -
    first_ts: Mapped[datetime | None] = mapped_column(DateTime)
    last_ts: Mapped[datetime | None] = mapped_column(DateTime)


class TasDailyFlow(Base):
    """Per-(trade_date, root) daily roll-up of the option tape — the DURABLE layer.

    The EOD ``tas_daily_rollup`` job aggregates each session's ``tas_prints`` into
    one row per name and upserts it here. This survives the 30-day raw-print prune,
    so the accumulation/distribution scorecard can look back months. Buy vs sell
    premium + signed ``net_dollar_delta`` are the accumulation tell. Descriptive
    only — never a signal (FlashAlpha rule 4). Idempotent on (trade_date, root).
    """

    __tablename__ = "tas_daily_flow"
    __table_args__ = (
        UniqueConstraint("trade_date", "root", name="uq_tas_daily_flow"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date)
    root: Mapped[str] = mapped_column(String(16))
    prints: Mapped[int | None] = mapped_column(Integer)
    total_notional: Mapped[float | None] = mapped_column(Float)
    call_notional: Mapped[float | None] = mapped_column(Float)
    put_notional: Mapped[float | None] = mapped_column(Float)
    buy_notional: Mapped[float | None] = mapped_column(Float)
    sell_notional: Mapped[float | None] = mapped_column(Float)
    net_dollar_delta: Mapped[float | None] = mapped_column(Float)  # buy +, sell -
    gross_dollar_delta: Mapped[float | None] = mapped_column(Float)
    net_premium_call_put: Mapped[float | None] = mapped_column(Float)
    pct_buy: Mapped[float | None] = mapped_column(Float)
    dominant_side: Mapped[str | None] = mapped_column(String(8))  # buy / sell / mixed
    signable_pct: Mapped[float | None] = mapped_column(Float)  # 0052: share of premium signed at bid/ask
    pct_buy_all: Mapped[float | None] = mapped_column(Float)  # 0052: buy share incl. Convex's mid guesses
    created_at: Mapped[datetime | None] = mapped_column(DateTime)


class TasDailyContract(Base):
    """Per-(trade_date, root, expiry, strike, cp) daily roll-up — repeat-contract grain.

    The contract-level companion to ``tas_daily_flow``: which exact strikes/expiries
    are being accumulated or distributed, kept long-term beyond the raw-print prune.
    ``buy_prints``/``sell_prints`` + ``dominant_side`` drive the repeat-contract view.
    Descriptive only (rule 4). Idempotent on (trade_date, root, expiry, strike, cp).
    """

    __tablename__ = "tas_daily_contract"
    __table_args__ = (
        UniqueConstraint(
            "trade_date", "root", "expiry", "strike", "cp",
            name="uq_tas_daily_contract", postgresql_nulls_not_distinct=True,   # 2026-11-19 (0059)
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date)
    root: Mapped[str] = mapped_column(String(16))
    expiry: Mapped[date | None] = mapped_column(Date)
    strike: Mapped[float | None] = mapped_column(Float)
    cp: Mapped[str | None] = mapped_column(String(1))
    n_prints: Mapped[int | None] = mapped_column(Integer)
    total_notional: Mapped[float | None] = mapped_column(Float)
    total_size: Mapped[int | None] = mapped_column(Integer)
    avg_price: Mapped[float | None] = mapped_column(Float)
    spot: Mapped[float | None] = mapped_column(Float)  # avg underlying at trade time
    avg_delta: Mapped[float | None] = mapped_column(Float)  # avg option delta
    buy_prints: Mapped[int | None] = mapped_column(Integer)
    sell_prints: Mapped[int | None] = mapped_column(Integer)
    buy_notional: Mapped[float | None] = mapped_column(Float)
    sell_notional: Mapped[float | None] = mapped_column(Float)
    net_dollar_delta: Mapped[float | None] = mapped_column(Float)
    dominant_side: Mapped[str | None] = mapped_column(String(8))
    # Notional that printed as part of a multi-leg structure (tas_prints.leg_group
    # is not null). The tape already clusters legs; without carrying the total here
    # the roll-up discarded it and the report had to re-infer structures badly.
    legged_notional: Mapped[float | None] = mapped_column(Float)
    # Notional the tape itself tagged is_financing (deep-ITM / box / LEAP legs).
    # Carried so the flow report reads the tape's own tag instead of re-deriving it.
    financing_notional: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime | None] = mapped_column(DateTime)


# ── Dynamic (research-driven) watchlist ────────────────────────────────


class ResearchNote(Base):
    """Per-ticker narrative research note (PDF + 10-K + FMP + regime via LLM).

    Written nightly by the research-note job, stored on the NAS Postgres, one row
    per (symbol, as_of). Shown on the Research Watchlist page. Descriptive
    research read-through only (FlashAlpha rule 4).
    """

    __tablename__ = "research_notes"
    __table_args__ = (UniqueConstraint("symbol", "as_of", name="uq_research_notes"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    as_of: Mapped[date] = mapped_column(Date)
    note_md: Mapped[str] = mapped_column(Text)
    sources: Mapped[str | None] = mapped_column(String(128))
    model: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime | None] = mapped_column(DateTime)

class SurfaceReport(Base):
    """Per-ticker interpretive surface + flow report (3-part narrative via LLM).

    Written nightly by the surface-report job from the latest oi_chain_eod
    snapshot (surface metrics), the option flow (stored flow_snapshots overnight),
    and KB grounding. One row per (symbol, as_of). Shown on the Vol Lab page so
    the slow CPU-Ollama generation happens overnight, not on page load.
    Descriptive regime read-through only (FlashAlpha rule 4).
    """

    __tablename__ = "surface_reports"
    __table_args__ = (UniqueConstraint("symbol", "as_of", name="uq_surface_reports"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    as_of: Mapped[date] = mapped_column(Date)
    report_md: Mapped[str] = mapped_column(Text)
    flow_source: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime | None] = mapped_column(DateTime)


class WatchlistEntry(Base):
    """A ticker surfaced from uploaded company research, with LLM rationale.

    Populated by the research-ingest pipeline: an uploaded report is run through
    the LLM, which extracts the tickers it discusses plus a one-line rationale,
    a sentiment (-1 bearish .. 1 bullish) and themes. One row per
    (symbol, source document). The Research Watchlist page lists these and
    cross-references whatever regime metrics exist for the symbol.

    ``symbol`` is intentionally NOT a FK (a researched name may not be in the
    collection watchlist / ``tickers`` yet). Descriptive context only — never a
    trade signal (FlashAlpha rule 4).
    """

    __tablename__ = "watchlist_entries"
    __table_args__ = (
        UniqueConstraint("symbol", "source_doc_id", name="uq_watchlist_entries",
                         postgresql_nulls_not_distinct=True),   # 2026-11-19 (0059)
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    source_doc_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    rationale: Mapped[str | None] = mapped_column(Text)
    sentiment: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float | None] = mapped_column(Float)
    themes: Mapped[list[str] | None] = mapped_column(JSON)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=eastern_now)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class FilingHolding(Base):
    """A 13F holding snapshot row (per fund CIK / report period / CUSIP).

    Banked by the ``filings_fetch`` job from SEC EDGAR 13F information tables so a
    fund's holdings can be diffed quarter-over-quarter (new / added / trimmed /
    exited) and surfaced to the research watchlist. A 13F carries CUSIP + issuer,
    not a ticker (``ticker`` is best-effort, resolved later). Descriptive research
    context only — never a trade signal (FlashAlpha rule 4).
    """

    __tablename__ = "filing_holdings"
    __table_args__ = (UniqueConstraint("cik", "period", "cusip", name="uq_filing_holdings"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cik: Mapped[str] = mapped_column(String(10))
    fund: Mapped[str | None] = mapped_column(String(64))
    period: Mapped[str] = mapped_column(String(10))  # report date, YYYY-MM-DD
    cusip: Mapped[str] = mapped_column(String(12))
    issuer: Mapped[str | None] = mapped_column(String(128))
    ticker: Mapped[str | None] = mapped_column(String(16))
    value_usd: Mapped[float | None] = mapped_column(Float)
    shares: Mapped[float | None] = mapped_column(Float)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=eastern_now)


class SwingFeature(Base):
    """Daily per-name swing feature snapshot (one row per symbol per trading day).

    Banks the Stage-1 feature vector so its percentile features (IV-rank, IV/RV,
    skew, GEX/DEX positioning) mature into a real trailing distribution for the
    Stage-2 fitted model (see the swing-trade-system build). Written on demand /
    daily by ``scripts/swing_features.py`` from CVForge (ADR-004) — convexlib is
    untouched. Percentiles are standardized against the name's own trailing 252d
    from this table (today excluded), matching the ``skew_snapshots`` contract.

    Descriptive features only — not signals (FlashAlpha rule 4). The validated
    ``SignalGenerator`` (P4) under ``strategies/`` is the only writer to ``signals``.
    """

    __tablename__ = "swing_features"
    __table_args__ = (UniqueConstraint("symbol", "ts", name="uq_swing_features"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)  # trading day

    # Raw daily features (decimals unless noted).
    spot: Mapped[float | None] = mapped_column(Float)
    atm_iv: Mapped[float | None] = mapped_column(Float)
    rv20: Mapped[float | None] = mapped_column(Float)
    iv_rv: Mapped[float | None] = mapped_column(Float)  # atm_iv / rv20
    rsi14: Mapped[float | None] = mapped_column(Float)
    sma50: Mapped[float | None] = mapped_column(Float)
    px_vs_sma50: Mapped[float | None] = mapped_column(Float)  # spot / sma50 - 1
    skew_25d: Mapped[float | None] = mapped_column(Float)  # 25d put_iv - call_iv
    gex: Mapped[float | None] = mapped_column(Float)
    dex: Mapped[float | None] = mapped_column(Float)

    # Trailing-252d percentiles (0..1, min_history 20; NULL until history banks).
    atm_iv_rank_252d: Mapped[float | None] = mapped_column(Float)
    iv_rv_pctile_252d: Mapped[float | None] = mapped_column(Float)
    skew_pctile_252d: Mapped[float | None] = mapped_column(Float)
    gex_pctile_252d: Mapped[float | None] = mapped_column(Float)
    dex_pctile_252d: Mapped[float | None] = mapped_column(Float)


class FundamentalsSnapshot(Base):
    """Weekly per-name fundamental inputs + cross-sectional factor scores.

    Banked by ``scheduler/jobs/factor_scores.py`` from CVForge FMP fundamentals
    (ADR-005 — no new vendor). Raw ratio/growth/momentum inputs plus the
    universe-relative factor z-scores (Value/Quality/Growth/Momentum/Risk) and the
    weighted composite. Unique on (symbol, ts) for idempotent weekly upserts
    (rule 5). Descriptive research scores only (FlashAlpha rule 4).
    """

    __tablename__ = "fundamentals_snapshots"
    __table_args__ = (UniqueConstraint("symbol", "ts", name="uq_fundamentals_snapshots"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)
    # Raw inputs (ratios/margins as decimals; returns as fractions).
    pe: Mapped[float | None] = mapped_column(Float)
    pb: Mapped[float | None] = mapped_column(Float)
    ps: Mapped[float | None] = mapped_column(Float)
    ev_ebitda: Mapped[float | None] = mapped_column(Float)
    roe: Mapped[float | None] = mapped_column(Float)
    roic: Mapped[float | None] = mapped_column(Float)
    gross_margin: Mapped[float | None] = mapped_column(Float)
    net_margin: Mapped[float | None] = mapped_column(Float)
    fcf_margin: Mapped[float | None] = mapped_column(Float)
    debt_to_equity: Mapped[float | None] = mapped_column(Float)
    current_ratio: Mapped[float | None] = mapped_column(Float)
    revenue_growth: Mapped[float | None] = mapped_column(Float)
    eps_growth: Mapped[float | None] = mapped_column(Float)
    beta: Mapped[float | None] = mapped_column(Float)
    ret_3m: Mapped[float | None] = mapped_column(Float)
    ret_12m: Mapped[float | None] = mapped_column(Float)
    # Cross-sectional factor z-scores + composite (universe-relative).
    value_score: Mapped[float | None] = mapped_column(Float)
    quality_score: Mapped[float | None] = mapped_column(Float)
    growth_score: Mapped[float | None] = mapped_column(Float)
    momentum_score: Mapped[float | None] = mapped_column(Float)
    risk_score: Mapped[float | None] = mapped_column(Float)
    composite_score: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String(32))


class SentimentSnapshot(Base):
    """Weekly per-name sentiment: institutional 13F + analyst ratings/targets.

    Banked by ``scheduler/jobs/sentiment.py`` from CVForge FMP (ADR-005 — no new
    vendor): institutional-ownership (latest 13F quarter), price-target-consensus,
    grades-consensus, quote. Raw fields + two pure derivations (implied upside to the
    average target, Buy-share of the panel). Unique on (symbol, ts) for the idempotent
    weekly upsert (rule 5). Descriptive descriptors only (FlashAlpha rule 4) — the
    *trend* (target-cut rate, institutional accumulation) is the signal, not one row.
    """

    __tablename__ = "sentiment_snapshots"
    __table_args__ = (UniqueConstraint("symbol", "ts", name="uq_sentiment_snapshots"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)
    # Institutional (latest 13F quarter; counts/shares stored as Float per convention).
    inst_pct: Mapped[float | None] = mapped_column(Float)
    inst_holders: Mapped[float | None] = mapped_column(Float)
    inst_shares: Mapped[float | None] = mapped_column(Float)
    inst_net_share_change: Mapped[float | None] = mapped_column(Float)
    inst_new_positions: Mapped[float | None] = mapped_column(Float)
    inst_closed_positions: Mapped[float | None] = mapped_column(Float)
    inst_put_call: Mapped[float | None] = mapped_column(Float)
    # Analyst price targets + rating panel.
    pt_avg: Mapped[float | None] = mapped_column(Float)
    pt_high: Mapped[float | None] = mapped_column(Float)
    pt_low: Mapped[float | None] = mapped_column(Float)
    rating_buy: Mapped[float | None] = mapped_column(Float)
    rating_hold: Mapped[float | None] = mapped_column(Float)
    rating_sell: Mapped[float | None] = mapped_column(Float)
    num_analysts: Mapped[float | None] = mapped_column(Float)
    rating_consensus: Mapped[str | None] = mapped_column(String(16))
    price: Mapped[float | None] = mapped_column(Float)
    # Pure derivations.
    pt_upside_pct: Mapped[float | None] = mapped_column(Float)
    buy_share: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String(32))


class SurfaceSnapshot(Base):
    """Near-money per-STRIKE IV surface for index ETFs, banked daily (fixed-strike).

    One row per (symbol, ts, expiry_date, strike): the OTM-wing IV at each near-money
    listed strike (|delta| ~0.05..0.95), plus the stored ``delta`` (a delta view is
    derivable) and ``spot``. Keyed by STRIKE so day-over-day changes and the vol
    footprint track the SAME contract — fixed strike is the receipt; fixed delta gets
    smeared as spot slides along the skew. Written by
    ``scheduler/jobs/surface_snapshots.py`` from the live chain (SPX/QQQ/SPY). Unique on
    (symbol, ts, expiry_date, strike) for the idempotent upsert (rule 5). Descriptor only
    (FlashAlpha rule 4).
    """

    __tablename__ = "surface_snapshots"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", "expiry_date", "strike", name="uq_surface_snapshots"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date)
    dte: Mapped[int] = mapped_column(Integer)
    strike: Mapped[float] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)
    delta: Mapped[float | None] = mapped_column(Float)
    spot: Mapped[float | None] = mapped_column(Float)


class EstimateSnapshot(Base):
    """Weekly analyst EPS/revenue estimate snapshot (CVForge FMP).

    One row per (symbol, ts) for the nearest upcoming fiscal period, banked
    forward so the *revision* (this week's estimate vs a prior week's) can be
    read as the trend — the highest-quality of the alignment signals. Written by
    ``scheduler/jobs/estimate_snapshots.py``. Descriptive descriptor only
    (FlashAlpha rule 4).
    """

    __tablename__ = "estimate_snapshots"
    __table_args__ = (UniqueConstraint("symbol", "ts", name="uq_estimate_snapshots"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), ForeignKey("tickers.symbol"))
    ts: Mapped[date] = mapped_column(Date)
    period_date: Mapped[date | None] = mapped_column(Date)  # fiscal period the estimate is for
    eps_avg: Mapped[float | None] = mapped_column(Float)
    eps_high: Mapped[float | None] = mapped_column(Float)
    eps_low: Mapped[float | None] = mapped_column(Float)
    eps_num: Mapped[float | None] = mapped_column(Float)  # number of analysts
    revenue_avg: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String(32))


class SectorCorrSnapshot(Base):
    """Daily realized sector-ETF correlation regime (11 SPDRs) — descriptor only.

    Realized complement to the option-implied COR1M/COR3M in the VIX complex:
    21d/63d average PAIRWISE correlation (off-diagonal only) + cross-sectional
    dispersion, plus the latest correlation matrix. One row per (as_of, source).
    """

    __tablename__ = "sector_corr_snapshots"
    __table_args__ = (UniqueConstraint("as_of", "source", name="uq_sector_corr_snap"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    as_of: Mapped[date] = mapped_column(Date)
    avg_corr_21: Mapped[float | None] = mapped_column(Float)
    avg_corr_63: Mapped[float | None] = mapped_column(Float)
    dispersion: Mapped[float | None] = mapped_column(Float)
    n_etfs: Mapped[int | None] = mapped_column(Integer)
    matrix: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    computed_at: Mapped[datetime | None] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(32), default="fmp")


class SectorSnapshot(Base):
    """Per-SPDR sector-layer snapshot (CVForge) — skew + walls + fixed-strike IV grid.

    Complements the aggregate ``greeks_snapshots`` row (built from the SAME
    CVForge chain): the 25Δ risk-reversal, the call/put gamma walls, and the
    near-money per-strike IV grid whose day-over-day diff is the fixed-strike
    "offered vs bid" footprint (wall holds vs breaks — "a wall is not a wall").
    One row per (as_of, symbol, source). Descriptor only (FlashAlpha rule 4).
    """

    __tablename__ = "sector_snapshots"
    __table_args__ = (UniqueConstraint("as_of", "symbol", "source", name="uq_sector_snap"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    as_of: Mapped[date] = mapped_column(Date)
    symbol: Mapped[str] = mapped_column(String(16))
    spot: Mapped[float | None] = mapped_column(Float)
    net_gex: Mapped[float | None] = mapped_column(Float)
    net_dex: Mapped[float | None] = mapped_column(Float)
    gex_flip: Mapped[float | None] = mapped_column(Float)
    atm_iv: Mapped[float | None] = mapped_column(Float)
    rr25: Mapped[float | None] = mapped_column(Float)
    rr25_dte: Mapped[int | None] = mapped_column(Integer)
    call_wall: Mapped[float | None] = mapped_column(Float)
    put_wall: Mapped[float | None] = mapped_column(Float)
    strike_iv: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    computed_at: Mapped[datetime | None] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(32), default="cvforge")


class KpiSnapshot(Base):
    """Per-quarter operating KPIs extracted from the earnings call transcript.

    NRR/cRPO/margin/customer-counts pulled by ``earnings.kpi_extract`` (local
    Ollama) and banked per report so the swing dossier shows a trend, not a
    point. Idempotent on (symbol, period_label). Descriptive only (rule 4)."""

    __tablename__ = "kpi_snapshots"
    __table_args__ = (UniqueConstraint("symbol", "period_label", name="uq_kpi_symbol_period"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    period_label: Mapped[str] = mapped_column(String(16))
    ts: Mapped[date] = mapped_column(Date)
    dbnrr_pct: Mapped[float | None] = mapped_column(Float)
    revenue_growth_yoy_pct: Mapped[float | None] = mapped_column(Float)
    gross_margin_pct: Mapped[float | None] = mapped_column(Float)
    operating_margin_pct: Mapped[float | None] = mapped_column(Float)
    crpo_growth_yoy_pct: Mapped[float | None] = mapped_column(Float)
    rpo_growth_yoy_pct: Mapped[float | None] = mapped_column(Float)
    customers_over_100k: Mapped[float | None] = mapped_column(Float)
    customers_over_1m: Mapped[float | None] = mapped_column(Float)
    fcf_margin_pct: Mapped[float | None] = mapped_column(Float)
    guidance_direction: Mapped[str | None] = mapped_column(String(16))
    one_line_kpi_read: Mapped[str | None] = mapped_column(String(256))
    source: Mapped[str | None] = mapped_column(String(32))


class ShortInterestSnapshot(Base):
    """FINRA short data — daily Reg SHO short-volume proxy + optional settled SI.

    Banked by ``scheduler.jobs.short_interest_snapshots``. Idempotent on
    (symbol, ts, source). Descriptive only (rule 4)."""

    __tablename__ = "short_interest_snapshots"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", "source", name="uq_shortint_symbol_ts_source"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    ts: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(24))
    short_volume: Mapped[float | None] = mapped_column(Float)
    total_volume: Mapped[float | None] = mapped_column(Float)
    short_volume_ratio: Mapped[float | None] = mapped_column(Float)
    short_volume_ratio_avg: Mapped[float | None] = mapped_column(Float)
    short_interest: Mapped[float | None] = mapped_column(Float)
    avg_daily_volume: Mapped[float | None] = mapped_column(Float)
    days_to_cover: Mapped[float | None] = mapped_column(Float)
    settlement_date: Mapped[date | None] = mapped_column(Date)


class BreadthSnapshot(Base):
    """Daily market-breadth + regime row (one per calendar day, per source).

    Banked by ``scheduler.jobs.breadth``. The constituent columns (advancers /
    decliners / %-above-MA / new-highs-lows / McClellan) come from the S&P-wide
    FMP-constituent compute (``market.breadth``); ``ad_line`` is the CUMULATIVE
    Advance-Decline line (prior level + today's net). ``bull_bear_line`` is the
    Norseman regime floor (0.90 × running-max weekly SPX-equivalent close, from
    the maintained SPY series ×10). ``divergence_*`` is the A-D-line-vs-price read.
    Idempotent upsert on (ts, source). Descriptive only (rule 4)."""

    __tablename__ = "breadth_snapshots"
    __table_args__ = (UniqueConstraint("ts", "source", name="uq_breadth_ts_source"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[date] = mapped_column(Date, index=True)
    source: Mapped[str] = mapped_column(String(24), default="fmp_sp500")
    # constituent breadth
    advancers: Mapped[int | None] = mapped_column(Integer)
    decliners: Mapped[int | None] = mapped_column(Integer)
    net_adv: Mapped[int | None] = mapped_column(Integer)
    ad_line: Mapped[float | None] = mapped_column(Float)  # cumulative A-D line
    new_highs: Mapped[int | None] = mapped_column(Integer)
    new_lows: Mapped[int | None] = mapped_column(Integer)
    pct_above_50: Mapped[int | None] = mapped_column(Integer)
    pct_above_200: Mapped[int | None] = mapped_column(Integer)
    mcclellan_osc: Mapped[float | None] = mapped_column(Float)
    mcclellan_sum: Mapped[float | None] = mapped_column(Float)
    n_constituents: Mapped[int | None] = mapped_column(Integer)
    # regime line (Norseman Bull/Bear Line, SPX-equivalent)
    spx_close: Mapped[float | None] = mapped_column(Float)
    bull_bear_line: Mapped[float | None] = mapped_column(Float)
    above_bbl: Mapped[bool | None] = mapped_column(Boolean)
    # breadth-vs-price divergence
    divergence_state: Mapped[str | None] = mapped_column(String(16))
    divergence_len: Mapped[int | None] = mapped_column(Integer)
    # 2026-11-13 overnight (brief item 5): extra counts from the same constituent bars
    up_volume: Mapped[int | None] = mapped_column(BigInteger)
    down_volume: Mapped[int | None] = mapped_column(BigInteger)
    # 2026-12-21 (0118): Lowry points, dollars gained by rising / lost by falling stocks (nyse, nasdaq, nyse_nasdaq rows)
    points_gained: Mapped[float | None] = mapped_column(Float)
    points_lost: Mapped[float | None] = mapped_column(Float)
    up4: Mapped[int | None] = mapped_column(Integer)
    down4: Mapped[int | None] = mapped_column(Integer)
    up25q: Mapped[int | None] = mapped_column(Integer)
    down25q: Mapped[int | None] = mapped_column(Integer)
    pct_above_40: Mapped[int | None] = mapped_column(Integer)
    setups_base: Mapped[int | None] = mapped_column(Integer)
    setups_pullback: Mapped[int | None] = mapped_column(Integer)


class NewsletterLevel(Base):
    """A concrete price/vol LEVEL a newsletter stated (Doc gamma flip / walls,
    Norseman Bull/Bear Line, VolSignals/Kurt gamma levels, …).

    Banked by ``scheduler.jobs.letters_fetch`` via the local-Ollama
    ``synthesis.newsletter_extract`` pass. Used to CROSS-CHECK the author's stated
    number against our computed value and as interim data. Idempotent upsert on
    (source, as_of, name). Descriptive only (rule 4)."""

    __tablename__ = "newsletter_levels"
    __table_args__ = (UniqueConstraint("source", "as_of", "name", name="uq_nl_source_asof_name"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(24), index=True)  # DOC | VOLSIGNALS | KURT | NORSEMAN
    as_of: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(40))  # gamma_flip | call_wall | bull_bear_line | ...
    value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(12))
    note: Mapped[str | None] = mapped_column(String(160))


class NewsletterScenario(Base):
    """A conditional IF-THEN scenario a newsletter narrated ("if SPX holds X →
    grind Y; lose X → air Z") — Doc's "if vol does this, price does that".

    Banked alongside ``NewsletterLevel``. Feeds the if-then / trigger layer of the
    synthesis engine. Idempotent upsert on (source, as_of, idx). Descriptive
    only (rule 4)."""

    __tablename__ = "newsletter_scenarios"
    __table_args__ = (UniqueConstraint("source", "as_of", "idx", name="uq_ns_source_asof_idx"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(24), index=True)
    as_of: Mapped[date] = mapped_column(Date)
    idx: Mapped[int] = mapped_column(Integer)  # position in the letter (0-based)
    trigger: Mapped[str] = mapped_column(String(256))
    consequence: Mapped[str | None] = mapped_column(String(256))
    direction: Mapped[str | None] = mapped_column(String(12))  # bullish | bearish | neutral
    confidence: Mapped[str | None] = mapped_column(String(12))  # high | medium | low
    # 2026-12-17 (0112): the day plan - OUR_PLAN (synthesis/day_plan.py) and DOC_PLAN (Doc's letter parsed for the
    # side-by-side only). kind meta / level / if; empty on the LLM rows.
    kind: Mapped[str | None] = mapped_column(String(8))
    role: Mapped[str | None] = mapped_column(String(12))  # lid gate anchor chop fast up a b big (level rows)
    level: Mapped[float | None] = mapped_column(Float)
    level_hi: Mapped[float | None] = mapped_column(Float)
    labels: Mapped[str | None] = mapped_column(String(200))


class GexTransitionDaily(Base):
    """Daily dealer-gamma transition state — the "quiet unwind" detector.

    One EOD row per (symbol, trading day). Banks the state series so it never
    re-gaps and so forward returns (fwd5/10/21) can accumulate for eventual
    in-house validation of the taken-as-given cReserve edge. Populated by
    ``scheduler/jobs/gex_transition.py`` from the clean reads (net GEX via
    ``get_gamma_history`` EOD, ATM IV via ``iv_tenor_snapshots``).

    ``d_gex_z`` is the unit-free trigger input (z of ΔGEX vs its own trailing
    distribution); ``state`` is one of base / gex_drop / quiet_unwind /
    confirmed / rebuild. Descriptor / research track only (FlashAlpha rule 4) —
    NOT a write to the ``signals`` table.
    """

    __tablename__ = "gex_transition_daily"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", name="uq_gex_transition_daily"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[date] = mapped_column(Date)  # trading day (EOD)
    net_gex: Mapped[float | None] = mapped_column(Float)  # EOD net signed GEX (normalised)
    d_gex: Mapped[float | None] = mapped_column(Float)  # day-over-day ΔGEX (contiguous only)
    d_gex_z: Mapped[float | None] = mapped_column(Float)  # z of ΔGEX vs trailing distribution
    atm_iv: Mapped[float | None] = mapped_column(Float)  # clean ATM IV, vol points (iv_tenor)
    d_iv_pt: Mapped[float | None] = mapped_column(Float)  # day-over-day ΔIV, vol points
    state: Mapped[str | None] = mapped_column(String(24))  # base/gex_drop/quiet_unwind/confirmed/rebuild
    spot: Mapped[float | None] = mapped_column(Float)
    flip: Mapped[float | None] = mapped_column(Float)  # gamma flip level
    fwd5: Mapped[float | None] = mapped_column(Float)  # forward 5d return (filled later)
    fwd10: Mapped[float | None] = mapped_column(Float)
    fwd21: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(48), default="gamma_history+iv_tenor")


class VolSurfaceCM(Base):
    """Constant-maturity delta-vol surface — the ^SPX vol-surface-changes board.

    One row per (symbol, trading day, constant-maturity rung, delta, wing). The
    full smile (5Δ..50Δ ATM, both wings) is interpolated in total-variance space
    onto FIXED forward horizons (``dte`` rungs 7/14/21/30/60/90d) every EOD, so
    the "fixed timeframe" rolls forward automatically (today's 90d ≈ Sep; a month
    on ≈ Oct) and the day-over-day / weekly vol CHANGE is always same-horizon —
    no roll discontinuity. Populated by ``scheduler/jobs/vol_surface_cm.py`` from
    a live chain + ``greeks.surface.build_delta_surface`` + the iv_tenor
    ``cm_interp``. ``near_expiry`` is the nearest real listed expiry to the rung
    (display label only). Regime descriptor (FlashAlpha rule 4) — emits no signal.
    """

    __tablename__ = "vol_surface_cm"
    __table_args__ = (
        UniqueConstraint("symbol", "ts", "dte", "delta", "side", name="uq_vol_surface_cm"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    ts: Mapped[date] = mapped_column(Date)  # trading day (EOD)
    dte: Mapped[int] = mapped_column(Integer)  # constant-maturity rung in days (7/14/21/30/60/90)
    delta: Mapped[float] = mapped_column(Float)  # |delta| grid point, 5..50 (50 ≡ ATM)
    side: Mapped[str] = mapped_column(String(4))  # 'call' (+Δ upside) | 'put' (-Δ downside)
    iv: Mapped[float | None] = mapped_column(Float)  # interpolated IV (decimal)
    spot: Mapped[float | None] = mapped_column(Float)  # underlying at capture
    near_expiry: Mapped[date | None] = mapped_column(Date)  # nearest real expiry (display label)


class SqueezeMetricsDaily(Base):
    """SqueezeMetrics daily DIX + GEX (their free public ``DIX.csv``).

    One row per session from ``https://squeezemetrics.com/monitor/static/DIX.csv``
    (columns date / price / dix / gex, 2011→). ``gex`` is THEIR dealer-gamma
    model in dollars; ``dix`` is their dark-pool buying share (0..1). Used as a
    second, independent gamma lane: read it by **percentile, not sign** (on
    2026-10-23 it printed +$4.0bn while our OI-based book read short gamma —
    level correlation with ours 0.66, daily-change correlation 0.36). Populated
    by ``scheduler/jobs/squeezemetrics.py``. Regime descriptor (rule 4) — the
    fear-release signal only uses it as a strength LABEL, never as a trigger.
    """

    __tablename__ = "squeezemetrics_daily"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    spx_price: Mapped[float | None] = mapped_column(Float)
    dix: Mapped[float | None] = mapped_column(Float)
    gex: Mapped[float | None] = mapped_column(Float)


class MapDaily(Base):
    """One row per (symbol, session): the morning MAP card, then its grade.

    Written twice a day. The pre-open brief banks what the map SAID (levels,
    the three-way odds, the 70% range, the IV±1 fragility shifts); the evening
    grading job fills in what the tape DID from the SPX daily high/low/close.

    Keeping both halves on one row is deliberate — the only question worth
    asking of this table is "when the map said X, what happened?", and that is
    a single-row read. It also makes the Monday calibration check ("the 70%
    range contained 68%") one GROUP BY instead of a join.

    Descriptor only (FlashAlpha rule 4): this records and scores a description
    of the book. Nothing here emits a signal.
    """

    __tablename__ = "map_daily"
    __table_args__ = (UniqueConstraint("symbol", "date", name="uq_map_daily"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    date: Mapped[date] = mapped_column(Date)

    # --- what the map said, pre-open ------------------------------------
    spot: Mapped[float | None] = mapped_column(Float)
    book_flip: Mapped[float | None] = mapped_column(Float)
    day_flip: Mapped[float | None] = mapped_column(Float)
    long_gamma: Mapped[bool | None] = mapped_column(Boolean)
    net_gamma_dollars: Mapped[float | None] = mapped_column(Float)
    floor: Mapped[float | None] = mapped_column(Float)  # 0-7 DTE put wall
    cap: Mapped[float | None] = mapped_column(Float)  # 0-7 DTE call wall
    day_floor: Mapped[float | None] = mapped_column(Float)  # same-day put wall
    day_cap: Mapped[float | None] = mapped_column(Float)  # same-day call wall
    p_below: Mapped[float | None] = mapped_column(Float)
    p_between: Mapped[float | None] = mapped_column(Float)
    p_above: Mapped[float | None] = mapped_column(Float)
    atm_iv: Mapped[float | None] = mapped_column(Float)
    range70_lo: Mapped[float | None] = mapped_column(Float)
    range70_hi: Mapped[float | None] = mapped_column(Float)

    # --- fragility (§6), walls and flip scored separately ---------------
    frag_tol: Mapped[float | None] = mapped_column(Float)
    frag_wall_move: Mapped[float | None] = mapped_column(Float)
    frag_flip_move: Mapped[float | None] = mapped_column(Float)
    walls_firm: Mapped[bool | None] = mapped_column(Boolean)
    flip_firm: Mapped[bool | None] = mapped_column(Boolean)
    levels_firm: Mapped[bool | None] = mapped_column(Boolean)

    # --- what the tape did (filled after the close) ---------------------
    high: Mapped[float | None] = mapped_column(Float)
    low: Mapped[float | None] = mapped_column(Float)
    close: Mapped[float | None] = mapped_column(Float)
    bucket: Mapped[str | None] = mapped_column(String(8))  # below / between / above
    floor_touched: Mapped[bool | None] = mapped_column(Boolean)
    cap_touched: Mapped[bool | None] = mapped_column(Boolean)
    floor_held: Mapped[bool | None] = mapped_column(Boolean)  # touched but closed back inside
    cap_held: Mapped[bool | None] = mapped_column(Boolean)
    inside_range70: Mapped[bool | None] = mapped_column(Boolean)
    wall_broke: Mapped[bool | None] = mapped_column(Boolean)  # closed beyond either wall
    graded_at: Mapped[datetime | None] = mapped_column(DateTime)

    # --- 0084 (2026-12-01, 0u): card sigma + grade v2 (market/grading_v2.py) --------------------
    sigma_pts: Mapped[float | None] = mapped_column(Float)  # 09:31 0DTE AM straddle / 0.7979
    sigma_src: Mapped[str | None] = mapped_column(String(24))  # straddle_snapshots source it came from
    grade_v2: Mapped[dict | None] = mapped_column(JSON)  # 6 levels + range70, band max(8, 0.2 sigma)
    graded_v2_at: Mapped[datetime | None] = mapped_column(DateTime)


# ── Signed-position ledger (0–11 DTE) ────────────────────────────────


class PosDay(Base):
    """One row per (trade_date, symbol, expiry, strike, right) capturing the
    day's signed flow from the raw collector dump.

    ``vb`` / ``vs`` are the customer buy / sell volumes at the last good
    snapshot (16:20–17:00 ET).  The dealer takes the other side.

    This is a stage-2 transform: it reads the banked raw NDJSON, never the
    Convex API.  See ``scripts/cvxmap/pos_ledger.py``.
    """

    __tablename__ = "pos_days"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "trade_date", "expiry", "strike", "right",
            name="uq_pos_days",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    trade_date: Mapped[date] = mapped_column(Date)
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    right: Mapped[str] = mapped_column(String(1))  # 'C' or 'P'
    dte_at_date: Mapped[int | None] = mapped_column(Integer)
    # Signed flow from the raw dump (customer side)
    vb: Mapped[float | None] = mapped_column(Float)   # volume buy
    vs: Mapped[float | None] = mapped_column(Float)   # volume sell
    vol: Mapped[float | None] = mapped_column(Float)  # total volume (vb + vs)
    # Gamma-weighted signed flow
    gb: Mapped[float | None] = mapped_column(Float)   # gammas_buy
    gs: Mapped[float | None] = mapped_column(Float)   # gammas_sell
    # Delta-weighted signed flow
    db: Mapped[float | None] = mapped_column(Float)   # deltas_buy
    ds: Mapped[float | None] = mapped_column(Float)   # deltas_sell
    # Value-weighted signed flow
    val_b: Mapped[float | None] = mapped_column(Float)  # value_buy
    val_s: Mapped[float | None] = mapped_column(Float)  # value_sell
    # OI at the morning's first pull (prior close OI)
    oi_am: Mapped[int | None] = mapped_column(Integer)
    # Snapshot metadata
    snap_ts: Mapped[datetime | None] = mapped_column(DateTime)  # ET timestamp of the snapshot used
    n_snaps: Mapped[int | None] = mapped_column(Integer)  # how many pulls saw this contract today


class PosLedger(Base):
    """Running signed-position state as of each morning before the open.

    One row per (symbol, as_of_date, expiry, strike, right).  Updated nightly
    after the close by accumulating the day's ``PosDay`` into the running
    ``pos_raw`` / ``pos_oi`` tallies.

    This is a SECOND VIEW beside the frozen MAP — it never replaces the naive
    OI base view (MAP rule).  See ``scripts/cvxmap/pos_ledger.py``.
    """

    __tablename__ = "pos_ledger"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "as_of_date", "expiry", "strike", "right",
            name="uq_pos_ledger",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    as_of_date: Mapped[date] = mapped_column(Date)  # morning this state is valid
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    right: Mapped[str] = mapped_column(String(1))  # 'C' or 'P'
    dte_at_date: Mapped[int | None] = mapped_column(Integer)
    # Variant A: pure flow accumulation
    pos_raw: Mapped[float | None] = mapped_column(Float)  # running sum(vb - vs)
    # Variant B: OI-reconciled
    pos_oi: Mapped[float | None] = mapped_column(Float)   # reconciled against overnight OI
    # Coverage
    coverage_days: Mapped[int | None] = mapped_column(Integer)  # days of ledger history
    days_since_listing: Mapped[int | None] = mapped_column(Integer)
    seed_gap: Mapped[bool | None] = mapped_column(Boolean)  # listed before depth window
    # Flags
    low_confidence: Mapped[bool | None] = mapped_column(Boolean)  # |dOI| > volume etc.
    # Spread annotation (gated)
    gate_ratio: Mapped[float | None] = mapped_column(Float)  # |net|/total within cluster
    spread_label: Mapped[str | None] = mapped_column(String(32))  # e.g. "bull_call_spread"
    # OI for reconciliation
    oi_prior: Mapped[int | None] = mapped_column(Integer)  # OI at prior close
    oi_current: Mapped[int | None] = mapped_column(Integer)  # OI at this morning


# ── Phase 5 (2026-11-04): Vol EOD tab + beta-reset monitor ─────────────


class VixSignalSnapshot(Base):
    """V1 VIX overshoot: actual VIX vs what the day's SPX move predicts.

    Rolling 126-session OLS of dVIX on 100*ln(SPX/SPX[-1]), fitted on the PRIOR
    sessions only. ``flag`` = residual > +2 vol points. Written (and backfilled
    for every missing date) by ``scheduler.jobs.vol_tab``. Descriptor only (rule 4).
    """

    __tablename__ = "vix_signal_snapshots"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    vix_actual: Mapped[float | None] = mapped_column(Float)
    vix_prev: Mapped[float | None] = mapped_column(Float)
    spx_ret_pct: Mapped[float | None] = mapped_column(Float)
    alpha: Mapped[float | None] = mapped_column(Float)
    beta: Mapped[float | None] = mapped_column(Float)
    vix_model: Mapped[float | None] = mapped_column(Float)
    residual: Mapped[float | None] = mapped_column(Float)
    flag: Mapped[bool | None] = mapped_column(Boolean)
    n_fit: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime | None] = mapped_column(DateTime)


class StraddleSnapshot(Base):
    """V3 0DTE ATM straddle as % of spot, one row per (symbol, day).

    ``source`` = ``replay`` (the nightly replay's AM straddle at the first two-sided
    pull >= 09:30, from ``reports/replay/history.csv``) or ``map_iv`` (estimate
    0.8 * spot * atm_iv * sqrt(6.5h) from ``map_daily`` when no replay row exists).
    """

    __tablename__ = "straddle_snapshots"
    __table_args__ = (UniqueConstraint("symbol", "date", name="uq_straddle_snapshots"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16))
    date: Mapped[date] = mapped_column(Date)
    spot: Mapped[float | None] = mapped_column(Float)
    straddle: Mapped[float | None] = mapped_column(Float)
    pct_of_spot: Mapped[float | None] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)
    on_straddle: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime | None] = mapped_column(DateTime)


class BetaResetDaily(Base):
    """B1 beta-reset monitor — low-beta break x high-beta hold, one row per day.

    Spec ``claude/beta-reset-build-plan.md``; maths ``market/beta_reset.py``.
    Written by ``scheduler.jobs.beta_reset`` (full recompute, idempotent upsert).
    """

    __tablename__ = "beta_reset_daily"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    spx: Mapped[float | None] = mapped_column(Float)
    splv: Mapped[float | None] = mapped_column(Float)
    sphb: Mapped[float | None] = mapped_column(Float)
    cor3m: Mapped[float | None] = mapped_column(Float)
    cor10d: Mapped[float | None] = mapped_column(Float)
    cor90d: Mapped[float | None] = mapped_column(Float)
    cor_skew_ratio: Mapped[float | None] = mapped_column(Float)
    splv_off_high: Mapped[float | None] = mapped_column(Float)
    spx_wk: Mapped[float | None] = mapped_column(Float)
    abs_break: Mapped[bool | None] = mapped_column(Boolean)
    rel_break: Mapped[bool | None] = mapped_column(Boolean)
    splv_beta20: Mapped[float | None] = mapped_column(Float)
    beta_hi: Mapped[bool | None] = mapped_column(Boolean)
    cor_jump: Mapped[bool | None] = mapped_column(Boolean)
    corr_break: Mapped[bool | None] = mapped_column(Boolean)
    low_beta_state: Mapped[str | None] = mapped_column(String(12))
    episode_start: Mapped[date | None] = mapped_column(Date)
    beta_frozen: Mapped[float | None] = mapped_column(Float)
    sphb_resid: Mapped[float | None] = mapped_column(Float)
    high_beta_state: Mapped[str | None] = mapped_column(String(12))
    label: Mapped[str | None] = mapped_column(String(48))
    hyg_iei: Mapped[float | None] = mapped_column(Float)
    credit_vs_ma: Mapped[float | None] = mapped_column(Float)
    credit_chg20: Mapped[float | None] = mapped_column(Float)
    credit_state: Mapped[str | None] = mapped_column(String(12))
    credit_turning: Mapped[bool | None] = mapped_column(Boolean)
    verdict: Mapped[str | None] = mapped_column(String(64))


class TasCrowdMinute(Base):
    """SPX/SPXW tape summed per minute x contract x size bucket (2026-11-13, backlog #97).

    The raw ``tas_prints`` table keeps SPX/SPXW prints only from $5k premium (about 11% of
    0DTE contracts near spot), so the small "crowd" is missing. ``tas_capture_job`` adds
    EVERY SPX/SPXW print it sees here instead, summed: one row per (minute, root, expiry,
    strike, cp, bucket) where bucket = ``whale`` (size >= TAS_WHALE_MIN_SIZE) or ``crowd``.
    Compact (a few hundred rows a minute), no extra Convex calls. ``signed_delta`` = sum of
    side x size x delta x 100 (customer share-delta: buy +, sell -; mid/unknown not signed).
    ``last_ts`` = newest print time in the row (restart guard against double counting).
    Descriptive flow only (rule 4).
    """

    __tablename__ = "tas_crowd_minute"
    __table_args__ = (
        UniqueConstraint(
            "trade_date", "minute", "root", "expiry", "strike", "cp", "bucket",
            name="uq_tas_crowd_minute",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    minute: Mapped[datetime] = mapped_column(DateTime)  # print time floored to the minute (ET, naive)
    root: Mapped[str] = mapped_column(String(8))
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))
    bucket: Mapped[str] = mapped_column(String(6))  # whale / crowd
    n_prints: Mapped[int] = mapped_column(Integer, default=0)
    buy_contracts: Mapped[int] = mapped_column(Integer, default=0)
    sell_contracts: Mapped[int] = mapped_column(Integer, default=0)
    other_contracts: Mapped[int] = mapped_column(Integer, default=0)  # mid / unknown side
    buy_premium: Mapped[float] = mapped_column(Float, default=0.0)
    sell_premium: Mapped[float] = mapped_column(Float, default=0.0)
    signed_delta: Mapped[float] = mapped_column(Float, default=0.0)
    spot: Mapped[float | None] = mapped_column(Float)  # last spot seen in the row
    last_ts: Mapped[datetime | None] = mapped_column(DateTime)


class TasUnusualContract(Base):
    """Unusual single-stock contracts (2026-12-05, 0099): MOD-like flow caught from EVERY tape print.

    ``tas_capture_job`` adds every single-stock print (any size) to a running count per contract in memory
    (trading_intel/flow/unusual_contracts.py); a contract that passes rule v1 - lots >= 100, >= 3x its open interest
    before today (newest chain-bank close) and >= 5% of the name's normal day (compass_daily.opt_vol20) - gets ONE
    row per day here, its totals growing every poll. ``build`` = flagged on the previous session too. ``oi_next`` /
    ``oi_read`` = the next session's chain-bank OI (opened / closed / mixed), filled by scripts/unusual_contracts.py
    --eod. Lots are all prints, not the $25k tape: can't be rebuilt (raw-dagger). Descriptive only (rule 4).
    """

    __tablename__ = "tas_unusual_contract"
    __table_args__ = (
        UniqueConstraint("trade_date", "root", "expiry", "strike", "cp", name="uq_tas_unusual_contract"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    root: Mapped[str] = mapped_column(String(8))           # option root (MOD, MOD1 = adjusted)
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))
    symbol: Mapped[str] = mapped_column(String(16))        # the stock (MOD for root MOD1)
    lots: Mapped[int] = mapped_column(Integer, default=0)  # contracts traded today so far, every print
    buy_lots: Mapped[int] = mapped_column(Integer, default=0)   # printed at / near the ask
    sell_lots: Mapped[int] = mapped_column(Integer, default=0)  # printed at / near the bid
    n_prints: Mapped[int] = mapped_column(Integer, default=0)
    premium_usd: Mapped[float | None] = mapped_column(Float)
    avg_price: Mapped[float | None] = mapped_column(Float)
    spot: Mapped[float | None] = mapped_column(Float)      # stock price at the last print
    oi_prev: Mapped[int | None] = mapped_column(Integer)   # open interest before today (chain bank)
    x_oi: Mapped[float | None] = mapped_column(Float)      # lots / max(oi_prev, 1)
    name_vol20: Mapped[float | None] = mapped_column(Float)    # the name's normal day, contracts (all strikes)
    pct_name: Mapped[float | None] = mapped_column(Float)      # lots as % of the normal day
    otm_pct: Mapped[float | None] = mapped_column(Float)       # % out of the money (negative = in the money)
    dte: Mapped[int | None] = mapped_column(Integer)
    first_ts: Mapped[datetime | None] = mapped_column(DateTime)    # first print today (ET)
    last_ts: Mapped[datetime | None] = mapped_column(DateTime)     # newest print counted (restart guard)
    flagged_ts: Mapped[datetime | None] = mapped_column(DateTime)  # when the rule was first met
    peak_min_lots: Mapped[int | None] = mapped_column(Integer)    # most lots in any one minute today
    peak_min_prints: Mapped[int | None] = mapped_column(Integer)  # trades in that minute (clips = worked order)
    peak_min_ts: Mapped[datetime | None] = mapped_column(DateTime)  # that minute (ET)
    spread_lots: Mapped[int | None] = mapped_column(Integer)      # lots marked as spread legs (structure / hedge)
    bid: Mapped[float | None] = mapped_column(Float)              # last quote seen with a print
    ask: Mapped[float | None] = mapped_column(Float)
    iv: Mapped[float | None] = mapped_column(Float)               # last implied volatility seen
    # context, filled by scripts/unusual_feed.py (trading_intel/flow/unusual_context.py) - 2026-12-05 evening
    accum_days: Mapped[int | None] = mapped_column(Integer)       # earlier sessions (of 5) this line traded >= its OI
    prem_x_name: Mapped[float | None] = mapped_column(Float)      # premium / the name's 20-day average daily premium
    trend: Mapped[str | None] = mapped_column(String(80))         # e.g. "above 8/21/50/200 - 50 rising - reclaimed 50"
    trend_ok: Mapped[bool | None] = mapped_column(Boolean)        # trend agrees with the side (calls up / puts down)
    ext_atr: Mapped[float | None] = mapped_column(Float)          # (price - 21-day average) / 14-day ATR
    market: Mapped[str | None] = mapped_column(String(8))         # market gate colour that day
    gamma_level: Mapped[float | None] = mapped_column(Float)      # strike with the most gamma near the price
    vanna_level: Mapped[float | None] = mapped_column(Float)      # strike with the most vanna near the price
    invalid_px: Mapped[float | None] = mapped_column(Float)       # thesis-wrong price: 20-day low (calls) / high (puts)
    next_earn: Mapped[date | None] = mapped_column(Date)          # next earnings (known, or last + 91 days)
    earn_est: Mapped[bool | None] = mapped_column(Boolean)        # next_earn is an estimate
    confluence: Mapped[int | None] = mapped_column(Integer)       # checks met: flow, trend, market, levels, entry (0-5)
    informed: Mapped[int | None] = mapped_column(Integer)         # MOD-like pattern score 0-8
    informed_tags: Mapped[str | None] = mapped_column(String(160))
    close_day: Mapped[float | None] = mapped_column(Float)        # stock close that day
    move_1d: Mapped[float | None] = mapped_column(Float)          # stock % move to the next close (what happened next)
    move_5d: Mapped[float | None] = mapped_column(Float)          # ... to the 5th close after
    ctx_at: Mapped[datetime | None] = mapped_column(DateTime)
    build: Mapped[bool | None] = mapped_column(Boolean)            # flagged on the previous session too
    rule: Mapped[str | None] = mapped_column(String(8))
    oi_next: Mapped[int | None] = mapped_column(Integer)       # next session's chain-bank OI
    oi_read: Mapped[str | None] = mapped_column(String(8))     # opened / closed / mixed
    source: Mapped[str] = mapped_column(String(16), default="convex_tape")
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class FlowAlert(Base):
    """Sorted big single-stock option prints, one row per contract per day (2026-12-20, 0115).

    Built from tas_prints by trading_intel/flow/flow_alerts.py (scripts/flow_alerts.py, called every minute from the
    whales feed): prints at or above the stock's market-cap tier floor ($100K micro .. $2M mega), each sorted as
    single / vert / rr / roll / leg by its partner prints (same stock, +-1 s, 0.45-2.2x size), with the sure-side
    share and bull / bear direction. Single-leg sure-side rows are the alerts (Discord #optionflow); ``oi_next`` /
    ``oi_read`` = the next morning's OCC open interest (optionsdata.ai, else the chain bank). Labels rebuildable
    (--backfill); oi_next is raw. Descriptive flow only (rule 4)."""

    __tablename__ = "flow_alert"
    __table_args__ = (UniqueConstraint("trade_date", "root", "expiry", "strike", "cp", name="uq_flow_alert"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    root: Mapped[str] = mapped_column(String(16))
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    kind: Mapped[str] = mapped_column(String(8))                  # single | vert | rr | roll | leg
    direction: Mapped[int] = mapped_column(SmallInteger)          # +1 bullish, -1 bearish, 0 unclear
    sure_pct: Mapped[float | None] = mapped_column(Float)         # share of lots on a sure side of the quote
    tier: Mapped[str | None] = mapped_column(String(6))           # micro | small | mid | large | mega
    market_cap_usd: Mapped[float | None] = mapped_column(Float)
    lots: Mapped[int | None] = mapped_column(Integer)
    premium_usd: Mapped[float | None] = mapped_column(Float)
    buy_lots: Mapped[int | None] = mapped_column(Integer)
    sell_lots: Mapped[int | None] = mapped_column(Integer)
    n_prints: Mapped[int | None] = mapped_column(Integer)
    avg_price: Mapped[float | None] = mapped_column(Float)
    spot: Mapped[float | None] = mapped_column(Float)
    first_ts: Mapped[datetime | None] = mapped_column(DateTime)   # ET
    last_ts: Mapped[datetime | None] = mapped_column(DateTime)
    posted_ts: Mapped[datetime | None] = mapped_column(DateTime)  # live line sent to Discord (ET)
    oi_prev: Mapped[int | None] = mapped_column(Integer)          # open interest at the day's start
    oi_next: Mapped[int | None] = mapped_column(Integer)          # open interest after the day
    oi_read: Mapped[str | None] = mapped_column(String(8))        # opened | closed | mixed
    oi_source: Mapped[str | None] = mapped_column(String(12))     # optionsdata | bank
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class FinraDixDaily(Base):
    """Our own DIX from FINRA's free daily short-volume file (2026-11-13 overnight, Phase 6, ADR-008).

    dix = sum(short volume x price) / sum(total volume x price) over S&P 500 names. Descriptor only.
    """

    __tablename__ = "finra_dix_daily"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    dix: Mapped[float | None] = mapped_column(Float)
    short_dollars: Mapped[float | None] = mapped_column(Float)
    total_dollars: Mapped[float | None] = mapped_column(Float)
    n_symbols: Mapped[int | None] = mapped_column(Integer)



class JaguarTrade(Base):
    """One Jaguar (Fahad Khalid) trade = one position, written from the daily email read.

    Facts only: date, symbol, structure, price paid (``entry_price_source`` = stated | day_close | estimated | na),
    stock price at entry. Current option price, grade and stock 1d/1w/1m change are computed on read from
    oi_chain_eod + equity_bars (hard rule 8 - no copies). Idempotent upsert on (trade_date, symbol, structure)
    via ``scripts/jaguar_trades_load.py``. Descriptive only (rule 4)."""

    __tablename__ = "jaguar_trades"
    __table_args__ = (UniqueConstraint("trade_date", "symbol", "structure", name="uq_jaguar_trade"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date)
    entry_time: Mapped[str | None] = mapped_column(String(8))  # ET "07:30" when stated
    symbol: Mapped[str] = mapped_column(String(12), index=True)
    structure: Mapped[str] = mapped_column(String(80))  # "CALL 270 2026-12-04"
    kind: Mapped[str] = mapped_column(String(14))  # call | put | call_spread | put_spread | stock | other
    source_kind: Mapped[str] = mapped_column(String(6), default="live")  # mpt (official tracker) | live (live room)
    legs: Mapped[Any | None] = mapped_column(JSON)  # [{cp, strike, expiry, qty}]
    contracts: Mapped[int | None] = mapped_column(Integer)
    entry_price: Mapped[float | None] = mapped_column(Float)  # per share (option premium)
    entry_price_source: Mapped[str] = mapped_column(String(12), default="na")  # stated|day_close|estimated|na
    entry_stock_price: Mapped[float | None] = mapped_column(Float)
    entry_stock_source: Mapped[str] = mapped_column(String(12), default="na")  # stated|day_close|na
    status: Mapped[str] = mapped_column(String(8), default="open")  # open | closed
    exit_date: Mapped[date | None] = mapped_column(Date)
    exit_price: Mapped[float | None] = mapped_column(Float)
    exit_price_source: Mapped[str | None] = mapped_column(String(12))
    stated_level: Mapped[float | None] = mapped_column(Float)  # his target/line, e.g. 275
    thesis: Mapped[str | None] = mapped_column(String(240))  # own words, short
    source_msg_id: Mapped[str | None] = mapped_column(String(32))
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)
