"""bars_15m (2026-12-05): 15-minute bars, 24 hours, for the ES / NQ auction read (job futures_bars). FMP serves
futures only at 15 min and up, so this is its own grain next to bars_1m (rule 8). Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0098_bars_15m"
down_revision: str | None = "0097_close_paper_marks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bars_15m",
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("ts", sa.DateTime(), primary_key=True),
        sa.Column("source", sa.String(16), primary_key=True),
        sa.Column("open", sa.Float(), nullable=True),
        sa.Column("high", sa.Float(), nullable=True),
        sa.Column("low", sa.Float(), nullable=True),
        sa.Column("close", sa.Float(), nullable=True),
        sa.Column("volume", sa.Float(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),  # eastern_now()
    )
    op.create_index("ix_bars_15m_ts", "bars_15m", ["ts"])


def downgrade() -> None:
    op.drop_index("ix_bars_15m_ts", table_name="bars_15m")
    op.drop_table("bars_15m")
