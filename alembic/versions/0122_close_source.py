"""equity_bars.close_src: where a close written by the price owner minutes after the bell came from (2026-12-22). Hand-written.

Mithil 12/22 20:31 / 20:49 "one source of trust. One close ..." (audit: project doc claude/price-one-source-audit-20261222.md).
Follows 0121. NULL = the official daily bar; 'schwab' / 'fmp_quote' = provisional index close (jobs/index_close), replaced by
the official bar when it lands. Nullable, catalog-only ADD COLUMN; the quotes_daily / desk_bars views are not touched.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0122_close_source"
down_revision: str | None = "0121_house_vol"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("equity_bars", sa.Column("close_src", sa.String(12), nullable=True))


def downgrade() -> None:
    op.drop_column("equity_bars", "close_src")
