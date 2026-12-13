"""D18 price names (2026-12-12): price_source_age (the delay log) + compass_daily px_* day marks.
Hand-written - never autogenerate.

Mithil 12/12: "there is live price, last pull price, last close price ... day high, day low, night high, night low,
RTH low, high" (16:04); "need to know also where is which price come from and how delay quote is" (16:18); "pull from
vendor to store in database and then use database to calculate" (16:34). One owner, scripts/cvxmap/price_feed.py:
  bars_1m (existing, source 'price_feed')  the live price as 1-minute bars - no new table (rule 8)
  price_source_age (new, raw)              per minute x source x name: calls ok / failed, median and max age
  compass_daily px_* (new columns)         the day marks per name per session (rule 8: the one per-name daily row)
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0110_price_names"
down_revision: str | None = "0109_od_chain_snap_sd_levels"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PX = ("px_open", "px_rth_high", "px_rth_low", "px_night_high", "px_night_low", "px_pre_high", "px_pre_low",
      "px_day_high", "px_day_low")


def upgrade() -> None:
    op.create_table(
        "price_source_age",
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("n_ok", sa.Integer(), nullable=True),
        sa.Column("n_err", sa.Integer(), nullable=True),
        sa.Column("age_med", sa.Float(), nullable=True),
        sa.Column("age_max", sa.Float(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("ts", "source", "symbol"),
    )
    for c in PX:
        op.add_column("compass_daily", sa.Column(c, sa.Float(), nullable=True))


def downgrade() -> None:
    for c in reversed(PX):
        op.drop_column("compass_daily", c)
    op.drop_table("price_source_age")
