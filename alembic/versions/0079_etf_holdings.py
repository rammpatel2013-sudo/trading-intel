"""etf_holdings - raw ETF constituents + weights (2026-11-23)

For the ETF board's component-breadth leg ([stated] Mithil 11/23: "looking into component stock n how they r doing.
Tell tell sign is: is breakout working. Also slope of MA is key"). RAW owner table (FMP etf/holdings via CVForge,
weekly); every number computed from it is recomputed from equity_bars on each board build - nothing derived is
stored. Hand-written (never autogenerate).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0079_etf_holdings"
down_revision: str | None = "0078_fold_stock_factors"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "etf_holdings",
        sa.Column("etf", sa.String(16), primary_key=True),
        sa.Column("symbol", sa.String(24), primary_key=True),
        sa.Column("as_of", sa.Date(), primary_key=True),
        sa.Column("weight", sa.Float()),
        sa.Column("source", sa.String(16), nullable=False, server_default="fmp"),
        sa.Column("ingested_at", sa.DateTime()),
    )


def downgrade() -> None:
    op.drop_table("etf_holdings")
