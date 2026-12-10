"""od_positions (2026-12-10): OptionsDepth 0DTE per-strike customer positions from Doc's Discord charts

Mithil 12/10: OptionsDepth is sign-tagged data like VolSignals - keep it as data. One row per chart (Net / C / P) x
as-of time x strike: start-of-day and current customer net position. Loaded by scripts/od_positions_load.py.
Nothing existing is touched. Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0101_od_positions"
down_revision: str | None = "0100_stock_tab"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "od_positions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("as_of", sa.DateTime(), nullable=False),
        sa.Column("chart", sa.String(3), nullable=False),
        sa.Column("strike", sa.Float(), nullable=False),
        sa.Column("open_pos", sa.Float(), nullable=True),
        sa.Column("current_pos", sa.Float(), nullable=True),
        sa.Column("source", sa.String(24), nullable=False, server_default="optionsdepth_discord"),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("expiry", "as_of", "chart", "strike", name="uq_od_positions"),
    )
    op.create_index("ix_od_positions_expiry", "od_positions", ["expiry"])


def downgrade() -> None:
    op.drop_index("ix_od_positions_expiry", table_name="od_positions")
    op.drop_table("od_positions")
