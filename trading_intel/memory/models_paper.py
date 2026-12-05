"""close_paper_marks (2026-12-05). Created by migration 0097_close_paper_marks.

One row per session x paper test x mark: the 15:30 zero-line side (z16) and the 14:00 / 15:00 Call/Put Centre
midpoint of buyers (mid), with spot, the level, the official close and the score. Written by
trading_intel/scheduler/jobs/close_paper.py (maths: trading_intel/market/close_paper.py). Derived - rebuildable from
oi_chain_eod (convex_am) + tas_prints + equity_bars.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from trading_intel.memory.models import Base


class ClosePaperMark(Base):
    __tablename__ = "close_paper_marks"
    __table_args__ = (UniqueConstraint("trade_date", "test", "mark", name="uq_close_paper_marks"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    test: Mapped[str] = mapped_column(String(8))   # z16 / mid
    mark: Mapped[str] = mapped_column(String(5))   # "15:30" / "14:00" / "15:00" Eastern
    spot: Mapped[float | None] = mapped_column(Float)    # SPX at the mark (tape)
    level: Mapped[float | None] = mapped_column(Float)   # zero line (z16) or buyers' midpoint (mid)
    close: Mapped[float | None] = mapped_column(Float)   # official close (equity_bars)
    pred: Mapped[int | None] = mapped_column(Integer)    # +1 up / -1 down (toward the level)
    hit: Mapped[bool | None] = mapped_column(Boolean)    # close moved the predicted way
    err_level: Mapped[float | None] = mapped_column(Float)   # |close - level|
    err_spot: Mapped[float | None] = mapped_column(Float)    # |close - spot| (the do-nothing baseline)
    n: Mapped[int | None] = mapped_column(Integer)       # contracts behind the level
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)  # eastern_now()
