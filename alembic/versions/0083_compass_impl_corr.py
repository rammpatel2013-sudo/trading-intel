"""compass_daily impl_corr_30d / impl_corr_cover - sector implied correlation on the ETF's row (2026-11-30)

McElligott round 2, Q3: rho = (ETF IV^2 - sum w^2 iv^2) / (sum_{i != j} w_i w_j iv_i iv_j) from 30-day ATM IVs we
already bank (compass_daily.iv30) and etf_holdings weights. The board's own number, written only by the etf_board
job on each board ETF's one compass_daily row (CLAUDE.md hard rule 8). Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0083_compass_impl_corr"
down_revision: str | None = "0082_minute_chain_tilt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        b.add_column(sa.Column("impl_corr_30d", sa.Float(), nullable=True))
        b.add_column(sa.Column("impl_corr_cover", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        b.drop_column("impl_corr_cover")
        b.drop_column("impl_corr_30d")
