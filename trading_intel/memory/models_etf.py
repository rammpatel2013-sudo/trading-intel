"""ETF board storage map (2026-11-19; reworked 2026-11-22). The board has NO table of its own any more.

Migration 0077 folded ``etf_board_daily`` into compass_daily (CLAUDE.md hard rule 8: ONE derived row per symbol per
session). The board job (scheduler/jobs/etf_board.py) writes only the numbers it computes and nobody else stores:
the columns below on the ETF's compass_daily row. Everything else on the board (last, prev close, 1D / 5D change,
OHLC, VWAP, volume, call / put volume, P/C, IVs and their changes) is recomputed on read from its owner tables
(equity_bars, bars_1m, flow_und_daily) by ``etf_board.build(store=False)`` - never copied.
Meanings: ``trading_intel/etf_board/calc.py``. buy/sell in USD; mo1, mo2, price_vol in % points.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from trading_intel.memory.models import Base

# board row key -> compass_daily column
BOARD_COLS: dict[str, str] = {
    "buy_usd": "buy_usd", "sell_usd": "sell_usd", "bsr": "bsr", "strength": "strength", "building": "building",
    "price_vol": "price_vol", "stretch": "stretch", "mo1": "mo1", "mo2": "mo2", "mo3": "mo3", "relvol": "relvol",
    "chg_open": "chg_open", "corr10": "corr10_qqq", "corr20": "corr20_qqq", "n_minutes": "board_minutes",
    "rot_read": "rot_read", "rot_score": "rot_score",  # 0080: the day's rotation call, kept for the paper track
    # 0083 (2026-11-30): sector implied correlation from the ETF's and its holdings' IV30 (etf_board/impl_corr.py)
    "impl_corr_30d": "impl_corr_30d", "impl_corr_cover": "impl_corr_cover",
}
BOARD_INT = ("mo3", "board_minutes")
# every number the board shows (stored or recomputed) - the MCP tool's column list
FLOAT_COLS = (
    "last prev_close chg_1d chg_5d open high low vwap chg_open volume relvol buy_usd sell_usd bsr strength "
    "building price_vol stretch mo1 mo2 corr10 corr20 call_vol put_vol pc_ratio iv iv_front iv_back iv_diff "
    "iv_chg_1d iv_chg_5d"
).split()


class EtfHolding(Base):
    """etf_holdings (0079, 2026-11-23) - RAW owner of ETF constituents + weights (FMP etf/holdings via CVForge),
    refreshed weekly by the etf_board collect step for the board ETFs that hold stocks. One row per ETF x holding x
    snapshot date. Read by the board's component-breadth leg (etf_board/components.py)."""

    __tablename__ = "etf_holdings"

    etf: Mapped[str] = mapped_column(String(16), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(24), primary_key=True)    # our spelling (BRK.B -> BRK-B)
    as_of: Mapped[date] = mapped_column(Date, primary_key=True)          # day we pulled it
    weight: Mapped[float | None] = mapped_column(Float)                  # % of the fund
    source: Mapped[str] = mapped_column(String(16), default="fmp")
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)
