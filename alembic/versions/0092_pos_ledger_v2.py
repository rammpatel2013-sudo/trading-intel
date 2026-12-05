"""pos_days_v2 + pos_ledger_v2 (2026-12-05): position ledger v2, built BESIDE the old pos_days / pos_ledger

Mithil 12/05 ("fix book but compare old n new after 10-20 days"): the same running SPX book three ways (rule =
convex / tape / tape_scaled) from one start day with one roll-forward, so only the buy/sell sign source differs.
Written by scripts/cvxmap/pos_ledger_v2.py; scored nightly against the morning OI (data/ledger_v2_score.json).
The old tables are not touched. Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0092_pos_ledger_v2"
down_revision: str | None = "0091_finra_class_symbols"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pos_days_v2",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("strike", sa.Float(), nullable=False),
        sa.Column("right", sa.String(1), nullable=False),
        sa.Column("tape_buy", sa.Integer(), nullable=True),     # SPXW prints at ask / in_hi (customer bought)
        sa.Column("tape_sell", sa.Integer(), nullable=True),    # at bid / in_lo (customer sold)
        sa.Column("tape_vol", sa.Integer(), nullable=True),     # every non-financing print (mid / outside included)
        sa.Column("cvx_buy", sa.Float(), nullable=True),        # pos_days.vb (Convex volm_buy)
        sa.Column("cvx_sell", sa.Float(), nullable=True),       # pos_days.vs
        sa.Column("cvx_vol", sa.Float(), nullable=True),        # pos_days.vol (full-day volume)
        sa.UniqueConstraint("symbol", "trade_date", "expiry", "strike", "right", name="uq_pos_days_v2"),
    )
    op.create_index("ix_pos_days_v2_date", "pos_days_v2", ["trade_date"])
    op.create_table(
        "pos_ledger_v2",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("rule", sa.String(16), nullable=False),       # convex / tape / tape_scaled
        sa.Column("as_of_date", sa.Date(), nullable=False),     # morning this book is valid
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("strike", sa.Float(), nullable=False),
        sa.Column("right", sa.String(1), nullable=False),
        sa.Column("dte", sa.Integer(), nullable=True),
        sa.Column("pos", sa.Float(), nullable=False),           # customer net contracts, running sum (the sign test)
        sa.Column("pos_cap", sa.Float(), nullable=True),        # same, capped every morning at that morning's OI
        sa.UniqueConstraint("symbol", "rule", "as_of_date", "expiry", "strike", "right", name="uq_pos_ledger_v2"),
    )
    op.create_index("ix_pos_ledger_v2_rule_date", "pos_ledger_v2", ["rule", "as_of_date"])


def downgrade() -> None:
    op.drop_index("ix_pos_ledger_v2_rule_date", table_name="pos_ledger_v2")
    op.drop_table("pos_ledger_v2")
    op.drop_index("ix_pos_days_v2_date", table_name="pos_days_v2")
    op.drop_table("pos_days_v2")
