"""Tape-signed full-chain SPX ledger tables (2026-12-05). Created by migration 0096_pos_tape_ledger.

pos_tape_ledger  one row per rule x SPX contract with a non-zero book after a trading day: every expiry, AM + PM.
                 ``net`` = the day's customer net from the tape (tas_prints, $5k floor) signed by ``rule``
                 (leg = lad-v2 own quote per print; pkg = lad-v1 one side per spread package); ``cvx_net`` = Convex
                 vol_buy - vol_sell for the same contract and day (the other ledger's input) for comparison.
                 ``pos`` running sum, ``pos_cap`` carried-in book capped at that morning's OI then + net.
pos_tape_health  one row per morning x rule x group x book: yesterday's tape book against this morning's OI (same
                 definitions as pos_full_health), plus ``agree_cvx_pct`` on the pos rows = share of that session's tape
                 size whose sign matches Convex's net on the same contract.
Written by trading_intel/scheduler/jobs/pos_ledger_tape.py (signing: trading_intel/positions/tape_sign.py).
Derived - rebuildable from tas_prints + oi_chain_eod (cvx_full*).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from trading_intel.memory.models import Base


class PosTapeLedger(Base):
    __tablename__ = "pos_tape_ledger"
    __table_args__ = (
        UniqueConstraint("trade_date", "rule", "settle", "expiry", "strike", "cp", name="uq_pos_tape_ledger"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)  # book after this day's flow
    rule: Mapped[str] = mapped_column(String(4))  # leg / pkg
    settle: Mapped[str] = mapped_column(String(2))  # PM (SPXW) / AM (SPX monthly + SPXO)
    expiry: Mapped[date] = mapped_column(Date)
    strike: Mapped[float] = mapped_column(Float)
    cp: Mapped[str] = mapped_column(String(1))
    dte: Mapped[int | None] = mapped_column(Integer)
    net: Mapped[float | None] = mapped_column(Float)  # the day's tape customer net under this rule
    cvx_net: Mapped[float | None] = mapped_column(Float)  # Convex vol_buy - vol_sell, same contract + day
    oi_am: Mapped[float | None] = mapped_column(Float)
    pos: Mapped[float] = mapped_column(Float)
    pos_cap: Mapped[float] = mapped_column(Float)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)  # eastern_now()


class PosTapeHealth(Base):
    __tablename__ = "pos_tape_health"
    __table_args__ = (UniqueConstraint("as_of_date", "rule", "grp", "book", name="uq_pos_tape_health"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    as_of_date: Mapped[date] = mapped_column(Date, index=True)  # the morning scored
    rule: Mapped[str] = mapped_column(String(4))
    grp: Mapped[str] = mapped_column(String(12))
    book: Mapped[str] = mapped_column(String(8))  # pos / pos_cap
    n: Mapped[int] = mapped_column(Integer)
    size: Mapped[float | None] = mapped_column(Float)
    impossible_n: Mapped[int | None] = mapped_column(Integer)
    impossible_size_pct: Mapped[float | None] = mapped_column(Float)
    excess_pct: Mapped[float | None] = mapped_column(Float)
    oi_cov_pct: Mapped[float | None] = mapped_column(Float)
    agree_cvx_pct: Mapped[float | None] = mapped_column(Float)  # pos rows: that session's tape sign vs Convex, % of size
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)  # eastern_now()
