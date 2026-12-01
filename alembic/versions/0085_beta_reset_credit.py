"""beta_reset_daily credit leg - hyg_iei / credit_vs_ma / credit_chg20 / credit_state / credit_turning / verdict (2026-12-01)

Mithil 12/01: is credit confirming the beta reset? HYG/IEI (junk bonds vs 3-7y Treasuries) from the same FMP
bars; maths in market/beta_reset.py. Written only by the beta_reset job (rule 8; market-level table, no copy -
the HYG/IEI ratio is not stored anywhere else). Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0085_beta_reset_credit"
down_revision: str | None = "0084_map_daily_v2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("beta_reset_daily") as b:
        b.add_column(sa.Column("hyg_iei", sa.Float(), nullable=True))
        b.add_column(sa.Column("credit_vs_ma", sa.Float(), nullable=True))
        b.add_column(sa.Column("credit_chg20", sa.Float(), nullable=True))
        b.add_column(sa.Column("credit_state", sa.String(length=12), nullable=True))
        b.add_column(sa.Column("credit_turning", sa.Boolean(), nullable=True))
        b.add_column(sa.Column("verdict", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("beta_reset_daily") as b:
        b.drop_column("verdict")
        b.drop_column("credit_turning")
        b.drop_column("credit_state")
        b.drop_column("credit_chg20")
        b.drop_column("credit_vs_ma")
        b.drop_column("hyg_iei")
