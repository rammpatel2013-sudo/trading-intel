"""Anchored VWAP columns on compass_daily, Lowry points on breadth_snapshots (2026-12-21). Hand-written. Follows 0117.

Mithil 12/21 05:27: VWAP "on daily and 4 hr to find stock for swing trade ... for all stock"; "lowry: yes".
No new table (hard rule 8). All columns nullable (catalog-only ADD COLUMN in Postgres).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0118_avwap_lowry"
down_revision: str | None = "0117_post_routes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLS: tuple[tuple[str, str, sa.types.TypeEngine], ...] = (
    *(("compass_daily", c, sa.Float()) for c in ("av_ytd", "av_high", "av_low", "av_vol", "av_stop")),
    ("compass_daily", "av_state", sa.String(8)), ("compass_daily", "av_n", sa.Integer()),
    ("compass_daily", "av_5up", sa.Boolean()),
    ("breadth_snapshots", "points_gained", sa.Float()), ("breadth_snapshots", "points_lost", sa.Float()),
)


def upgrade() -> None:
    for t, c, ty in COLS:
        op.add_column(t, sa.Column(c, ty, nullable=True))


def downgrade() -> None:
    for t, c, _ in reversed(COLS):
        op.drop_column(t, c)
