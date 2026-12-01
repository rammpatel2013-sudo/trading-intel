"""map_daily sigma_pts / sigma_src / grade_v2 / graded_v2_at - card sigma + MAP grade v2 (2026-12-01, 0u)

Mithil 11/30 (tolerance test decisions): sigma = the 09:31 0DTE AM straddle / 0.7979, saved per session; the
fragility tolerance and the grade use it; grade v2 = 6 levels + range70 with a band of max(8, 0.2 sigma) on the
stale-tick-filtered minute path. Written only by the map_grade job (rule 8). Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0084_map_daily_v2"
down_revision: str | None = "0083_compass_impl_corr"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("map_daily") as b:
        b.add_column(sa.Column("sigma_pts", sa.Float(), nullable=True))
        b.add_column(sa.Column("sigma_src", sa.String(length=24), nullable=True))
        b.add_column(sa.Column("grade_v2", sa.JSON(), nullable=True))
        b.add_column(sa.Column("graded_v2_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("map_daily") as b:
        b.drop_column("graded_v2_at")
        b.drop_column("grade_v2")
        b.drop_column("sigma_src")
        b.drop_column("sigma_pts")
