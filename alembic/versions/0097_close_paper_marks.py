"""close_paper_marks (2026-12-05): nightly paper score of the 15:30 zero-line side and the 14:00 / 15:00 buyers'
Call/Put Centre midpoint (job close_paper). Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0097_close_paper_marks"
down_revision: str | None = "0096_pos_tape_ledger"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "close_paper_marks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("test", sa.String(8), nullable=False),
        sa.Column("mark", sa.String(5), nullable=False),
        sa.Column("spot", sa.Float(), nullable=True),
        sa.Column("level", sa.Float(), nullable=True),
        sa.Column("close", sa.Float(), nullable=True),
        sa.Column("pred", sa.Integer(), nullable=True),
        sa.Column("hit", sa.Boolean(), nullable=True),
        sa.Column("err_level", sa.Float(), nullable=True),
        sa.Column("err_spot", sa.Float(), nullable=True),
        sa.Column("n", sa.Integer(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),  # eastern_now()
        sa.UniqueConstraint("trade_date", "test", "mark", name="uq_close_paper_marks"),
    )
    op.create_index("ix_close_paper_marks_trade_date", "close_paper_marks", ["trade_date"])


def downgrade() -> None:
    op.drop_index("ix_close_paper_marks_trade_date", table_name="close_paper_marks")
    op.drop_table("close_paper_marks")
