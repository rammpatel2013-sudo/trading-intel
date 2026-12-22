"""data_sources - every place a live number can be pulled from, in order (2026-12-21). Hand-written. Follows 0118.

Mithil 12/21 16:42: "Our foundation data table should list what all area where we can pull live volm". First concept =
live_volume. Rows come from trading_intel/market/data_sources.py (the one registry), written by sd_live.py.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0119_data_sources"
down_revision: str | None = "0118_avwap_lowry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "data_sources",
        sa.Column("concept", sa.String(24), primary_key=True),
        sa.Column("source", sa.String(24), primary_key=True),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("field", sa.String(80), nullable=False),
        sa.Column("covers", sa.String(120), nullable=False),
        sa.Column("refresh", sa.String(24), nullable=False),
        sa.Column("side_known", sa.Boolean(), nullable=False),
        sa.Column("stored_in", sa.String(120), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("note", sa.String(200), nullable=True),
        sa.Column("share_pct", sa.Float(), nullable=True),
        sa.Column("last_ok", sa.DateTime(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("data_sources")
