"""Whole structures on pos_packages (2026-12-19). Hand-written - never autogenerate.

Mithil 12/19 ("yes" - the Dec 31 7200/7250/7300 call fly miss, doc claude/fly-miss-root-cause-20261219.md): flies,
condors, ratios, iron flies and straddle calendars are kept as ONE package. They live in pos_packages (one table:
add columns, never a parallel table) as rows with source = 'structure': ``legs`` = JSON of every leg, ``position_key``
links every add and close of the same structure across sessions. Additive and nullable; the 2-leg rows
(source 'convex_tape') leave them empty and the position book reads only those.

Also tas_prints.bid / ask (Mithil 12/19 "yes"): the tape already carries each print's own quote at trade time
(vendor bid_price / ask_price, used only to set quote_loc, then dropped). Kept from now on, every package leg gets its
exact mid at the print - far strikes included - with no chain-wide store and no extra vendor calls. ADD COLUMN with no
default is a catalog-only change in Postgres (no table rewrite).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0113_pos_structures"
down_revision: str | None = "0112_day_plan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tas_prints", sa.Column("bid", sa.Float(), nullable=True))
    op.add_column("tas_prints", sa.Column("ask", sa.Float(), nullable=True))
    op.add_column("pos_packages", sa.Column("legs", sa.Text(), nullable=True))
    op.add_column("pos_packages", sa.Column("position_key", sa.String(200), nullable=True))
    op.create_index("ix_pos_packages_position_key", "pos_packages", ["position_key"])


def downgrade() -> None:
    op.drop_index("ix_pos_packages_position_key", table_name="pos_packages")
    op.drop_column("pos_packages", "position_key")
    op.drop_column("pos_packages", "legs")
    op.drop_column("tas_prints", "ask")
    op.drop_column("tas_prints", "bid")
