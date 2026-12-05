"""Full-chain SPX position ledger tables (2026-12-05). Created by migration 0093_pos_full_ledger.

pos_full_ledger  one row per SPX contract with a non-zero book after a trading day: every expiry, AM + PM settled.
                 ``pos`` = running customer net (Convex vol_buy - vol_sell), never capped; ``pos_cap`` = carried-in
                 position capped at that morning's OI, then the day's net (display guard). Dealer = minus these.
pos_full_health  one row per morning x group x book: yesterday's book against this morning's OI (impossible size %,
                 excess %, OI coverage %). Groups: all / pm / am / pm_0_30 / dte_0 / dte_1 / dte_2_7 / dte_8_30 /
                 dte_31_90 / dte_91p.
Written by trading_intel/scheduler/jobs/pos_ledger_full.py (maths: trading_intel/positions/ledger_full.py).
Derived - rebuildable from oi_chain_eod (cvx_full / cvx_full_set, kept forever by prune_oi_chain).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from trading_intel.memory.models import Base


class PosFullLedger(Base):
    __tablename__ = "pos_full_ledger"
    __table_args__ = (
        UniqueConstraint(
            "trade_date", "settle", "expiry", "strike", "cp", name="uq_pos_full_ledger"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)  # book after this day's flow
    settle: Mapped[str] = mapped_column(String(2))  # PM (SPXW) / AM (SPX monthly, LEAPS)
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))  # C / P
    dte: Mapped[int | None] = mapped_column(Integer)  # calendar days to expiry on trade_date
    net: Mapped[float | None] = mapped_column(Float)  # the day's customer net (vol_buy - vol_sell)
    oi_am: Mapped[float | None] = mapped_column(Float)  # that morning's OI
    pos: Mapped[float] = mapped_column(Float)  # running customer net, never capped
    pos_cap: Mapped[float] = mapped_column(Float)  # capped at each morning's OI, then + net
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)  # eastern_now()


class PosFullHealth(Base):
    __tablename__ = "pos_full_health"
    __table_args__ = (UniqueConstraint("as_of_date", "grp", "book", name="uq_pos_full_health"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    as_of_date: Mapped[date] = mapped_column(Date, index=True)  # the morning scored
    grp: Mapped[str] = mapped_column(String(12))
    book: Mapped[str] = mapped_column(String(8))  # pos / pos_cap
    n: Mapped[int] = mapped_column(Integer)
    size: Mapped[float | None] = mapped_column(Float)
    impossible_n: Mapped[int | None] = mapped_column(Integer)
    impossible_size_pct: Mapped[float | None] = mapped_column(Float)
    excess_pct: Mapped[float | None] = mapped_column(Float)
    oi_cov_pct: Mapped[float | None] = mapped_column(Float)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)  # eastern_now()
