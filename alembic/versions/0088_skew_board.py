"""Skew board (2026-12-02): 60-day skew in the chain bank + Compass skew / liquidity columns

Mithil 12/01-12/02 (after Kris Abdelmessih's HOOD trade on a Moontower "Names by skew" table): a cross-name skew
board on CVForge data, 30-day AND 60-day 25-delta skew, liquid names only, with a one-time 1-year history for all
names (jobs/skew_history.py) so the percentiles are real from day one.

greeks_snapshots (chain bank rows): iv60, skew25_60, put25_60, call25_60.
compass_daily (rule 8 - the one per-name daily row): skew25_60, skew_rank60, iv60, skew_pct, opt_vol20, opt_oi,
skew_src ('bank' / 'hist'). Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0088_skew_board"
down_revision: str | None = "0087_tilt_chg_close"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SNAP = ("iv60", "skew25_60", "put25_60", "call25_60")
COMPASS = ("skew25_60", "skew_rank60", "iv60", "skew_pct", "opt_vol20", "opt_oi")


def upgrade() -> None:
    with op.batch_alter_table("greeks_snapshots") as b:
        for c in SNAP:
            b.add_column(sa.Column(c, sa.Float(), nullable=True))
    with op.batch_alter_table("compass_daily") as b:
        for c in COMPASS:
            b.add_column(sa.Column(c, sa.Float(), nullable=True))
        b.add_column(sa.Column("skew_src", sa.String(8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        b.drop_column("skew_src")
        for c in reversed(COMPASS):
            b.drop_column(c)
    with op.batch_alter_table("greeks_snapshots") as b:
        for c in reversed(SNAP):
            b.drop_column(c)
