"""OptionsDepth per-strike 0DTE customer positions, harvested from Doc's Discord charts (2026-12-10).

od_positions  one row per chart x as-of time x strike: OptionsDepth "0DTE Per-Strike Positioning", Total
              Customers net position in contracts - ``open_pos`` = start of day (the dot), ``current_pos`` = at the
              chart's as-of time (the bar). chart = Net / C / P (Net = C + P). Read from the PNGs by pixel + OCR;
              a second sign-tagged source beside Convex / our tape (12/10 compare: claude/doc-od-breakdown-harvest-20261210.md).
Created by migration 0101_od_positions. Loaded by scripts/od_positions_load.py from the harvest CSV.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from trading_intel.memory.models import Base


class OdPosition(Base):
    __tablename__ = "od_positions"
    __table_args__ = (UniqueConstraint("expiry", "as_of", "chart", "strike", name="uq_od_positions"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    expiry: Mapped[date] = mapped_column(Date, index=True)          # 0DTE: the session date
    as_of: Mapped[datetime] = mapped_column(DateTime)               # chart "as of", Eastern wall time
    chart: Mapped[str] = mapped_column(String(3))                   # Net / C / P
    strike: Mapped[float] = mapped_column(Float)
    open_pos: Mapped[float | None] = mapped_column(Float)           # start of day (customers, contracts)
    current_pos: Mapped[float | None] = mapped_column(Float)        # at as_of
    source: Mapped[str] = mapped_column(String(24), default="optionsdepth_discord")
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)  # eastern_now()
