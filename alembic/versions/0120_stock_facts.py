"""Float, share count, growth on equity_profiles; equity_bars_week_old; for the charts page (2026-12-22). Hand-written.

Mithil 12/22 04:37 "go for all" (plan: project doc claude/live-scan-charts-plan-20261222.md, step 2). Follows 0119.
All new columns nullable (catalog-only ADD COLUMN in Postgres).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0120_stock_facts"
down_revision: str | None = "0119_data_sources"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("shares_float", sa.Float()), ("shares_out", sa.Float()), ("sales_yoy", sa.Float()), ("eps_yoy", sa.Float()),
    ("growth_q", sa.Date()), ("facts_at", sa.DateTime()), ("hist_ref_date", sa.Date()), ("hist_ref_close", sa.Float()),
)


def upgrade() -> None:
    for c, ty in COLS:
        op.add_column("equity_profiles", sa.Column(c, ty, nullable=True))
    op.create_table(
        "equity_bars_week_old",
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("week", sa.Date(), primary_key=True),
        sa.Column("open", sa.Float(), nullable=True),
        sa.Column("high", sa.Float(), nullable=True),
        sa.Column("low", sa.Float(), nullable=True),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("equity_bars_week_old")
    for c, _ in reversed(COLS):
        op.drop_column("equity_profiles", c)
