"""macro_series - FRED macro series, one row per series per observation (2026-12-10). Hand-written - never autogenerate.

Mithil 12/10: "goal is update our own data ... verify with cross data check ... use prediction to guide when it's safe
to do swing trade. risk of recession is high now." The Swing Go/No-Go card (trading_intel/market/swing_gate.py) needs
our own copy of the recession series (FRED truncated the ICE HY series to 3 years in 2024 - we keep what we fetch).

Raw owner table for FRED macro series (CLAUDE.md rule 8): series_id + date. available_date = FRED realtime_start of
the stored value (dictionary rule 7, no look-ahead). Writer: scheduler/jobs/macro_series.py.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0103_macro_series"
down_revision: str | None = "0102_vix_vxn_rvx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "macro_series",
        sa.Column("series_id", sa.String(32), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("available_date", sa.Date(), nullable=True),
        sa.Column("source", sa.String(16), nullable=False, server_default="fred"),
        sa.Column("ingested_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("series_id", "date"),
    )


def downgrade() -> None:
    op.drop_table("macro_series")
