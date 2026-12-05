"""pos_tape_ledger + pos_tape_health (2026-12-05): the full-chain SPX ledger signed from the tape, two rules

Mithil 12/05: "26 expiries not enough for our ledger"; "what matter is buy or sell split and appropriate assignment".
The Convex full-chain ledger (pos_full_ledger, 0093) signs every contract by the vendor's per-leg split. 73-87% of
far-dated SPX volume is spread legs, so this ledger re-signs the same contracts from our own tape two ways - leg
(lad-v2) and pkg (lad-v1, one side per package) - and scores both against each next morning's OI. Written by
trading_intel/scheduler/jobs/pos_ledger_tape.py. Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0096_pos_tape_ledger"
down_revision: str | None = "0095_tas_prints_et"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pos_tape_ledger",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("rule", sa.String(4), nullable=False),  # leg / pkg
        sa.Column("settle", sa.String(2), nullable=False),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("strike", sa.Float(), nullable=False),
        sa.Column("cp", sa.String(1), nullable=False),
        sa.Column("dte", sa.Integer(), nullable=True),
        sa.Column("net", sa.Float(), nullable=True),
        sa.Column("cvx_net", sa.Float(), nullable=True),
        sa.Column("oi_am", sa.Float(), nullable=True),
        sa.Column("pos", sa.Float(), nullable=False),
        sa.Column("pos_cap", sa.Float(), nullable=False),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),  # eastern_now()
        sa.UniqueConstraint("trade_date", "rule", "settle", "expiry", "strike", "cp", name="uq_pos_tape_ledger"),
    )
    op.create_index("ix_pos_tape_ledger_trade_date", "pos_tape_ledger", ["trade_date"])
    op.create_table(
        "pos_tape_health",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("rule", sa.String(4), nullable=False),
        sa.Column("grp", sa.String(12), nullable=False),
        sa.Column("book", sa.String(8), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("size", sa.Float(), nullable=True),
        sa.Column("impossible_n", sa.Integer(), nullable=True),
        sa.Column("impossible_size_pct", sa.Float(), nullable=True),
        sa.Column("excess_pct", sa.Float(), nullable=True),
        sa.Column("oi_cov_pct", sa.Float(), nullable=True),
        sa.Column("agree_cvx_pct", sa.Float(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),  # eastern_now()
        sa.UniqueConstraint("as_of_date", "rule", "grp", "book", name="uq_pos_tape_health"),
    )
    op.create_index("ix_pos_tape_health_as_of_date", "pos_tape_health", ["as_of_date"])


def downgrade() -> None:
    op.drop_index("ix_pos_tape_health_as_of_date", table_name="pos_tape_health")
    op.drop_table("pos_tape_health")
    op.drop_index("ix_pos_tape_ledger_trade_date", table_name="pos_tape_ledger")
    op.drop_table("pos_tape_ledger")
