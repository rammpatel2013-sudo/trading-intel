"""compass_daily absorbs etf_board_daily (2026-11-22, CLAUDE.md hard rule 8: ONE derived row per symbol per session)

etf_board_daily (0064) was a second per-name daily table for the 48 board ETFs and copied numbers owned elsewhere
(last / prev close / OHLC / volume from equity_bars, call / put volume / P/C / IVs from flow_und_daily). Only the
board's OWN numbers move onto compass_daily (buy/sell $, BSR, strength, building, price_vol, stretch, Mo1-3, RelVol,
change from the open, corr vs QQQ 10 / 20, minutes used); the copies are dropped - the board and its MCP tool
recompute them from the owner tables. Downgrade recreates etf_board_daily with the stored numbers (the copied
columns come back empty). Hand-written (never autogenerate).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0077_fold_etf_board"
down_revision: str | None = "0076_fold_auction"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# etf_board_daily column -> compass_daily column
FLOATS = {"buy_usd": "buy_usd", "sell_usd": "sell_usd", "bsr": "bsr", "strength": "strength",
          "building": "building", "price_vol": "price_vol", "stretch": "stretch", "mo1": "mo1", "mo2": "mo2",
          "relvol": "relvol", "chg_open": "chg_open", "corr10": "corr10_qqq", "corr20": "corr20_qqq"}
INTS = {"mo3": "mo3", "n_minutes": "board_minutes"}
OLD_FLOATS = (
    "last prev_close chg_1d chg_5d open high low vwap chg_open volume relvol buy_usd sell_usd bsr strength "
    "building price_vol stretch mo1 mo2 corr10 corr20 call_vol put_vol pc_ratio iv iv_front iv_back iv_diff "
    "iv_chg_1d iv_chg_5d"
).split()


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for c in FLOATS.values():
            b.add_column(sa.Column(c, sa.Float(), nullable=True))
        for c in INTS.values():
            b.add_column(sa.Column(c, sa.Integer(), nullable=True))
    m = {**FLOATS, **INTS}
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in m.values())
    op.execute(f"INSERT INTO compass_daily (symbol, date, {', '.join(m.values())}) "
               f"SELECT symbol, date, {', '.join(m)} FROM etf_board_daily "
               f"ON CONFLICT (symbol, date) DO UPDATE SET {sets}")
    op.drop_table("etf_board_daily")


def downgrade() -> None:
    op.create_table(
        "etf_board_daily",
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("mo3", sa.Integer()),
        sa.Column("n_minutes", sa.Integer()),
        sa.Column("trades_24h", sa.Boolean()),
        sa.Column("computed_at", sa.DateTime()),
        *[sa.Column(c, sa.Float()) for c in OLD_FLOATS],
    )
    m = {**FLOATS, **INTS}
    op.execute(f"INSERT INTO etf_board_daily (symbol, date, {', '.join(m)}) "
               f"SELECT symbol, date, {', '.join(m.values())} FROM compass_daily WHERE board_minutes IS NOT NULL")
    with op.batch_alter_table("compass_daily") as b:
        for c in (*reversed(list(INTS.values())), *reversed(list(FLOATS.values()))):
            b.drop_column(c)
