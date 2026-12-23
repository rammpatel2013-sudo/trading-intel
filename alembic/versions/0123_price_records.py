"""compass_daily: after-hours high / low and the all-time records, for every stock (2026-12-23). Hand-written.

Mithil 12/22 (audit: project doc claude/price-one-source-audit-20261222.md) "ATH = highest intraday, ATH close = highest
close, same for ATL; per day for ALL stocks: pre-market high low, intraday high low, open, close, post-market high low";
12/23 02:55 "yes, build to fill the real gap". Open / high / low / close stay in equity_bars (their owner); only what was
stored nowhere is added. Written ONLY by jobs/price_marks. Follows 0122. Nullable, catalog-only ADD COLUMN.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0123_price_records"
down_revision: str | None = "0122_close_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FLOATS = ("px_post_high", "px_post_low", "px_ath", "px_ath_close", "px_atl", "px_atl_close")
DATES = ("px_ath_on", "px_ath_close_on", "px_atl_on", "px_atl_close_on", "px_hist_from")


def upgrade() -> None:
    for c in FLOATS:
        op.add_column("compass_daily", sa.Column(c, sa.Float(), nullable=True))
    for c in DATES:
        op.add_column("compass_daily", sa.Column(c, sa.Date(), nullable=True))
    op.add_column("compass_daily", sa.Column("px_ext_src", sa.String(12), nullable=True))


def downgrade() -> None:
    op.drop_column("compass_daily", "px_ext_src")
    for c in reversed(FLOATS + DATES):
        op.drop_column("compass_daily", c)
