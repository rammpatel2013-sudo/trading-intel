"""tilt_events.chg_close (2026-12-02, Mithil: Skew tab to the close + Fredy Sarmiento's 3:50 setup). Hand-written.

SPX at the close minus spot for each tilt event, so the new "calls rich late near the high" kind (15:00 on) is scored
by where SPX closes, not 30 minutes later (most of its 30-minute windows run past 16:00). Nullable; the nightly
skew_tilt job fills it (one back-fill run with --all fills the stored days).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0087_tilt_chg_close"
down_revision: str | None = "0086_daytrade_tech"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tilt_events", sa.Column("chg_close", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("tilt_events", "chg_close")
