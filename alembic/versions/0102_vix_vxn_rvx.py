"""vix_data + VXN / RVX closes (2026-12-10). Hand-written - never autogenerate.

Mithil 12/10 (market repair checklist on the safety page): "VXN below 50-SMA" and "RVX below 50-SMA" need a daily
history. vix_data is the raw owner table for the Cboe vol indices (one row per day), so the two closes go there as
columns, not a new table (CLAUDE.md rule 8).

  vxn   Cboe Nasdaq-100 volatility index close (FMP ^VXN, else Cboe VXN_History.csv)
  rvx   Cboe Russell 2000 volatility index close (FMP ^RVX, else Cboe RVX_History.csv)
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0102_vix_vxn_rvx"
down_revision: str | None = "0101_od_positions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("vix_data") as b:
        b.add_column(sa.Column("vxn", sa.Float(), nullable=True))
        b.add_column(sa.Column("rvx", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("vix_data") as b:
        b.drop_column("rvx")
        b.drop_column("vxn")
