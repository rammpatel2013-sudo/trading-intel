"""pos_full_ledger + pos_full_health (2026-12-05): full-chain SPX position ledger, every expiry, AM + PM

Mithil 12/05 ("Build all"): the live ledger only saw PM-settled SPXW 0-30 DTE (~18% of SPX OI). This ledger rolls
every SPX contract from the nightly full-chain pull (oi_chain_eod cvx_full / cvx_full_set, since 11/23) and scores
each morning's book against that morning's OI by DTE and settlement. Written by
trading_intel/scheduler/jobs/pos_ledger_full.py. Nothing existing is touched. Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0093_pos_full_ledger"
down_revision: str | None = "0092_pos_ledger_v2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pos_full_ledger",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trade_date", sa.Date(), nullable=False),  # book after this day's flow
        sa.Column("settle", sa.String(2), nullable=False),  # PM / AM
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("strike", sa.Float(), nullable=False),
        sa.Column("cp", sa.String(1), nullable=False),
        sa.Column("dte", sa.Integer(), nullable=True),
        sa.Column("net", sa.Float(), nullable=True),  # the day's vol_buy - vol_sell
        sa.Column("oi_am", sa.Float(), nullable=True),  # that morning's OI
        sa.Column("pos", sa.Float(), nullable=False),  # running customer net, never capped
        sa.Column("pos_cap", sa.Float(), nullable=False),  # capped at each morning's OI, then + net
        sa.Column("ingested_at", sa.DateTime(), nullable=True),  # eastern_now()
        sa.UniqueConstraint(
            "trade_date", "settle", "expiry", "strike", "cp", name="uq_pos_full_ledger"
        ),
    )
    op.create_index("ix_pos_full_ledger_trade_date", "pos_full_ledger", ["trade_date"])
    op.create_table(
        "pos_full_health",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("as_of_date", sa.Date(), nullable=False),  # the morning scored
        sa.Column("grp", sa.String(12), nullable=False),
        sa.Column("book", sa.String(8), nullable=False),  # pos / pos_cap
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("size", sa.Float(), nullable=True),
        sa.Column("impossible_n", sa.Integer(), nullable=True),
        sa.Column("impossible_size_pct", sa.Float(), nullable=True),
        sa.Column("excess_pct", sa.Float(), nullable=True),
        sa.Column("oi_cov_pct", sa.Float(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),  # eastern_now()
        sa.UniqueConstraint("as_of_date", "grp", "book", name="uq_pos_full_health"),
    )
    op.create_index("ix_pos_full_health_as_of_date", "pos_full_health", ["as_of_date"])


def downgrade() -> None:
    op.drop_index("ix_pos_full_health_as_of_date", table_name="pos_full_health")
    op.drop_table("pos_full_health")
    op.drop_index("ix_pos_full_ledger_trade_date", table_name="pos_full_ledger")
    op.drop_table("pos_full_ledger")
