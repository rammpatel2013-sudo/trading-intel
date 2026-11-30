"""index_skew_daily.spx_skew_ratio_30d + pctile (2026-11-23)

SPX 25-delta put IV divided by 25-delta call IV at the 30-day rung (vol_surface_cm). The existing put-minus-call
risk reversal (spx_rr_25d_30d) is in vol points, so it grows whenever vol is high; the ratio takes the vol level
out (Cboe Macro Volatility Digest 11/23: their ratio was at the 80th pct on 11/20 while our RR hit 100%). The 0DTE
Sell Gate's skew sign reads the ratio percentile. Market-level row per day (not per name). Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0081_skew_ratio"
down_revision: str | None = "0080_compass_rotation_read"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("index_skew_daily", sa.Column("spx_skew_ratio_30d", sa.Float(), nullable=True))
    op.add_column("index_skew_daily", sa.Column("spx_skew_ratio_pctile_252d", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("index_skew_daily", "spx_skew_ratio_pctile_252d")
    op.drop_column("index_skew_daily", "spx_skew_ratio_30d")
