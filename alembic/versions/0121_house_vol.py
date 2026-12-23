"""One IV / skew owner: IV90, the 30-day wings and the blank reason on compass_daily; source_checks (2026-12-22). Hand-written.

Mithil 12/22 19:28 / 19:51 (audit: project doc claude/iv-rv-skew-audit-20261222.md). Follows 0120. New columns nullable
(catalog-only ADD COLUMN in Postgres). source_checks = one line per nightly check of one source against another.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0121_house_vol"
down_revision: str | None = "0120_stock_facts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FLOATS = ("iv90", "put25_30", "call25_30")


def upgrade() -> None:
    for c in FLOATS:
        op.add_column("compass_daily", sa.Column(c, sa.Float(), nullable=True))
    op.add_column("compass_daily", sa.Column("vol_why", sa.String(120), nullable=True))
    op.create_table(
        "source_checks",
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("check_name", sa.String(40), primary_key=True),
        sa.Column("source", sa.String(60), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("limit_value", sa.Float(), nullable=True),
        sa.Column("n", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("source_checks")
    op.drop_column("compass_daily", "vol_why")
    for c in reversed(FLOATS):
        op.drop_column("compass_daily", c)
