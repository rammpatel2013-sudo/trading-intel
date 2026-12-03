"""Stage scan (2026-12-02): stage score / stage / Mansfield RS / stage-change price in compass_daily

Mithil 12/02 ("i want that kind of scan table view all of this" - stageanalysis.net GICS screener, group page and
member charts): every liquid NYSE + Nasdaq stock gets our own 0-10 stage score (weekly + daily), a Weinstein stage
label, Mansfield RS and the price that changes the stage. Rule 8: per-name daily numbers are compass_daily columns
(written only by jobs/stage_scan.py). Group numbers are computed on read (stages.json), no new table.
Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0089_stage_scan"
down_revision: str | None = "0088_skew_board"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        b.add_column(sa.Column("sa_w", sa.Integer(), nullable=True))
        b.add_column(sa.Column("sa_d", sa.Integer(), nullable=True))
        b.add_column(sa.Column("sa_stage", sa.String(4), nullable=True))
        b.add_column(sa.Column("sa_mrs", sa.Float(), nullable=True))
        b.add_column(sa.Column("sa_next", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for c in ("sa_next", "sa_mrs", "sa_stage", "sa_d", "sa_w"):
            b.drop_column(c)
