"""jaguar_trades (2026-12-03): Fahad's own trades, one row per position, written from the daily email read

Mithil 12/03 ("create a tab for Jaguar: all trade, date, price he paid for that structure, current price even end
of day, and grade including stock price"; "u have to create one from email u read going forward"). Facts only:
what he bought/sold, when, the price (stated or filled in), the stock price at entry. Current option price, grade
and stock day/week/month change are computed on READ from oi_chain_eod + equity_bars (rule 1/8 - no copies).
Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0090_jaguar_trades"
down_revision: str | None = "0089_stage_scan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "jaguar_trades",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("entry_time", sa.String(8), nullable=True),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("structure", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(14), nullable=False),
        sa.Column("source_kind", sa.String(6), nullable=False, server_default="live"),
        sa.Column("legs", sa.JSON(), nullable=True),
        sa.Column("contracts", sa.Integer(), nullable=True),
        sa.Column("entry_price", sa.Float(), nullable=True),
        sa.Column("entry_price_source", sa.String(12), nullable=False, server_default="na"),
        sa.Column("entry_stock_price", sa.Float(), nullable=True),
        sa.Column("entry_stock_source", sa.String(12), nullable=False, server_default="na"),
        sa.Column("status", sa.String(8), nullable=False, server_default="open"),
        sa.Column("exit_date", sa.Date(), nullable=True),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("exit_price_source", sa.String(12), nullable=True),
        sa.Column("stated_level", sa.Float(), nullable=True),
        sa.Column("thesis", sa.String(240), nullable=True),
        sa.Column("source_msg_id", sa.String(32), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("trade_date", "symbol", "structure", name="uq_jaguar_trade"),
    )
    op.create_index("ix_jaguar_trades_symbol", "jaguar_trades", ["symbol"])


def downgrade() -> None:
    op.drop_index("ix_jaguar_trades_symbol", table_name="jaguar_trades")
    op.drop_table("jaguar_trades")
