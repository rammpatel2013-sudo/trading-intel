"""futures_l1_1s - ES / NQ futures, one row per second from the Schwab stream (2026-12-10). Hand-written - never autogenerate.

Mithil 12/10: "es is from schwab live, why we dont have tick data, we should have futures volume" -> probe: Schwab
streams level-1 futures about once a second (trades lumped, no per-trade tape) + 1-minute bars -> "yes", start 08:00.

Raw owner table (CLAUDE.md rule 8): symbol + ts + source. The 1-minute bars go to the existing bars_1m (source
'schwab', symbols ES / NQ) - no new bar table. Writer: scripts/cvxmap/es_stream.py (container cvxmap-es).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0105_futures_l1_1s"
down_revision: str | None = "0104_cross_asset_vol"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "futures_l1_1s",
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("last", sa.Float(), nullable=True),
        sa.Column("bid", sa.Float(), nullable=True),
        sa.Column("ask", sa.Float(), nullable=True),
        sa.Column("bid_size", sa.Float(), nullable=True),
        sa.Column("ask_size", sa.Float(), nullable=True),
        sa.Column("total_volume", sa.Float(), nullable=True),
        sa.Column("vol", sa.Float(), nullable=True),
        sa.Column("buy_vol", sa.Float(), nullable=True),
        sa.Column("sell_vol", sa.Float(), nullable=True),
        sa.Column("n_updates", sa.Integer(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("symbol", "ts", "source"),
    )


def downgrade() -> None:
    op.drop_table("futures_l1_1s")
