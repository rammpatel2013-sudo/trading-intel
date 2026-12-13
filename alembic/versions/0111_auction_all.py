"""Auction for every symbol (2026-12-13): compass_daily auc_method + time-at-price levels tpo_poc / tpo_vah / tpo_val.
Hand-written - never autogenerate.

Mithil 12/13 14:12 "some index dont need volume and thats fine. we collect lots of index data and auction theory should
applied to all". Indexes (no traded volume) get their value area from time at price; traded names keep the volume
profile and get the time-at-price one beside it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0111_auction_all"
down_revision: str | None = "0110_price_names"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("compass_daily", sa.Column("auc_method", sa.String(8), nullable=True))
    for c in ("tpo_poc", "tpo_vah", "tpo_val"):
        op.add_column("compass_daily", sa.Column(c, sa.Float(), nullable=True))


def downgrade() -> None:
    for c in ("tpo_val", "tpo_vah", "tpo_poc", "auc_method"):
        op.drop_column("compass_daily", c)
