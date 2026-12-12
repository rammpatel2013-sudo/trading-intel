"""pull_coverage - what each vendor pull holds (2026-12-12). Hand-written - never autogenerate.

Single Definition Plan stage 5 (Mithil 12/12: optionsdata.ai single source; "where the truth lives"). The ONE
loader per vendor (od_chain_load for optionsdata.ai) records, per symbol and pull, the expiries loaded vs listed
and the strike span vs spot, so the nightly coverage check can say when a book is missing strikes or expiries
(the 12/09 QQQ 605/610 puts that the +-4.2% minute pull never saw). Derived, upsert on the key.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0108_pull_coverage"
down_revision: str | None = "0107_wall_levels_views"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pull_coverage",
        sa.Column("source", sa.String(24), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("n_expiries", sa.Integer(), nullable=True),
        sa.Column("n_listed", sa.Integer(), nullable=True),
        sa.Column("first_expiry", sa.Date(), nullable=True),
        sa.Column("last_expiry", sa.Date(), nullable=True),
        sa.Column("strike_lo", sa.Float(), nullable=True),
        sa.Column("strike_hi", sa.Float(), nullable=True),
        sa.Column("spot", sa.Float(), nullable=True),
        sa.Column("lo_pct", sa.Float(), nullable=True),
        sa.Column("hi_pct", sa.Float(), nullable=True),
        sa.Column("rows", sa.Integer(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("source", "symbol", "ts"),
    )


def downgrade() -> None:
    op.drop_table("pull_coverage")
