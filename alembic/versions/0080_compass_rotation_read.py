"""compass_daily rot_read / rot_score - the ETF board's daily rotation call, kept so it can be scored (2026-11-23)

The hidden-rotation read (etf_board/rotation.py) is the board's OWN conclusion, written only by the etf_board job on
each board ETF's one compass_daily row (CLAUDE.md hard rule 8). Its inputs stay in their owner tables. Stored so the
paper track can score quiet buying / quiet selling against SPY 5 / 10 / 20 sessions later. Hand-written.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0080_compass_rotation_read"
down_revision: str | None = "0079_etf_holdings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        b.add_column(sa.Column("rot_read", sa.String(16), nullable=True))
        b.add_column(sa.Column("rot_score", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        b.drop_column("rot_score")
        b.drop_column("rot_read")
