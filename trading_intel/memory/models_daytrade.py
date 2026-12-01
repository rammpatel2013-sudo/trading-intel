"""Day-trade tables (batch5, 2026-12-01; migration 0086_daytrade_tech). Same ``Base`` as models.py.

(the all-stock technical study is NOT here: per-name daily numbers live in compass_daily, tc_* columns - rule 8)
dt_events    intraday break events on the trading list (opening range / prior-day / HOD-LOD breaks, failed breaks,
             wall-hold reads), with the paper-track outcome filled that night (ret_30 / ret_60 / ret_close /
             mfe / mae, %). Written by scripts/daytrade_live.py (events) and the daytrade_score job (outcomes).
wall_reads   every ~5 minutes per trading-list name: next weekly (Friday) expiry call / put wall (largest optionsdata gamma $ OI
             strike above / below spot), ATM + wall-strike IV, bid / ask / mid / day volume, and the 3-condition
             hold read (level stable + price at level + wall-strike vol offered). Raw snapshot from optionsdata.ai.
od_minute    minute IV / mid / delta / bid / ask for the option contracts the wall read used that day, saved after
             the close from optionsdata.ai series (their archive is not promised - we keep our own). Raw.
Descriptors only (rule 4); no AI (rule 7).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from trading_intel.memory.models import Base


class DtEvent(Base):
    __tablename__ = "dt_events"
    __table_args__ = (UniqueConstraint("day", "symbol", "kind", "ts", name="uq_dt_events"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    day: Mapped[date] = mapped_column(Date)
    ts: Mapped[datetime] = mapped_column(DateTime)               # naive Eastern minute
    symbol: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(24))               # or30_bo / or30_bd / pdh_bo / pdl_bd / hod / lod / fail_bo / fail_bd / wall_hold / wall_test
    side: Mapped[int | None] = mapped_column(Integer)           # +1 long idea, -1 short idea, 0 info
    price: Mapped[float | None] = mapped_column(Float)
    level: Mapped[float | None] = mapped_column(Float)
    relvol: Mapped[float | None] = mapped_column(Float)         # day volume vs the 20-day average, time-adjusted
    detail: Mapped[str | None] = mapped_column(String(200))
    ret_30: Mapped[float | None] = mapped_column(Float)         # paper track, % in the event's direction
    ret_60: Mapped[float | None] = mapped_column(Float)
    ret_close: Mapped[float | None] = mapped_column(Float)
    mfe: Mapped[float | None] = mapped_column(Float)
    mae: Mapped[float | None] = mapped_column(Float)
    scored_at: Mapped[datetime | None] = mapped_column(DateTime)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class WallRead(Base):
    __tablename__ = "wall_reads"
    __table_args__ = (UniqueConstraint("symbol", "ts", "expiry", name="uq_wall_reads"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    day: Mapped[date] = mapped_column(Date)
    ts: Mapped[datetime] = mapped_column(DateTime)
    symbol: Mapped[str] = mapped_column(String(16))
    expiry: Mapped[date] = mapped_column(Date)
    spot: Mapped[float | None] = mapped_column(Float)
    atm_k: Mapped[float | None] = mapped_column(Float)
    atm_iv: Mapped[float | None] = mapped_column(Float)
    cw_k: Mapped[float | None] = mapped_column(Float)
    cw_gex: Mapped[float | None] = mapped_column(Float)         # optionsdata gamma_dollar_oi at the strike (calls)
    cw_iv: Mapped[float | None] = mapped_column(Float)
    cw_mid: Mapped[float | None] = mapped_column(Float)
    cw_bid: Mapped[float | None] = mapped_column(Float)
    cw_ask: Mapped[float | None] = mapped_column(Float)
    cw_vol: Mapped[float | None] = mapped_column(Float)
    cw_iid: Mapped[int | None] = mapped_column(BigInteger)
    pw_k: Mapped[float | None] = mapped_column(Float)
    pw_gex: Mapped[float | None] = mapped_column(Float)
    pw_iv: Mapped[float | None] = mapped_column(Float)
    pw_mid: Mapped[float | None] = mapped_column(Float)
    pw_bid: Mapped[float | None] = mapped_column(Float)
    pw_ask: Mapped[float | None] = mapped_column(Float)
    pw_vol: Mapped[float | None] = mapped_column(Float)
    pw_iid: Mapped[int | None] = mapped_column(BigInteger)
    atm_iid_c: Mapped[int | None] = mapped_column(BigInteger)
    atm_iid_p: Mapped[int | None] = mapped_column(BigInteger)
    cw_read: Mapped[str | None] = mapped_column(String(12))     # hold / test / - (see daytrade/wallread.py)
    pw_read: Mapped[str | None] = mapped_column(String(12))
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class OdMinute(Base):
    __tablename__ = "od_minute"

    iid: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, primary_key=True)   # bucket end, naive Eastern
    symbol: Mapped[str | None] = mapped_column(String(16))
    iv: Mapped[float | None] = mapped_column(Float)
    mid: Mapped[float | None] = mapped_column(Float)
    delta: Mapped[float | None] = mapped_column(Float)
    bid: Mapped[float | None] = mapped_column(Float)
    ask: Mapped[float | None] = mapped_column(Float)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)
