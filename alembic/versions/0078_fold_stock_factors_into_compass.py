"""compass_daily absorbs equity_stock_factors (2026-11-23, CLAUDE.md hard rule 8: ONE derived row per symbol per session)

equity_stock_factors (0057) was a second per-name daily table: the factor model's style exposures and the stock's
own move (residual). They move onto compass_daily as fx_momentum ... fx_growth + fx_resid, written only by the
equity_daily job (disjoint columns, same row). Two copies are dropped: ``sector`` (owner: equity_profiles) and
``ret`` (the day's return, owner: equity_bars). Downgrade recreates equity_stock_factors from the columns (sector
and ret come back empty). Hand-written (never autogenerate).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0078_fold_stock_factors"
down_revision: str | None = "0077_fold_etf_board"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# equity_stock_factors column -> compass_daily column
COLS = {c: f"fx_{c}" for c in ("momentum", "size", "value", "beta", "volatility", "quality", "growth", "resid")}


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for c in COLS.values():
            b.add_column(sa.Column(c, sa.Float(), nullable=True))
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in COLS.values())
    op.execute(f"INSERT INTO compass_daily (symbol, date, {', '.join(COLS.values())}) "
               f"SELECT symbol, date, {', '.join(COLS)} FROM equity_stock_factors "
               f"ON CONFLICT (symbol, date) DO UPDATE SET {sets}")
    op.drop_table("equity_stock_factors")


def downgrade() -> None:
    op.create_table(
        "equity_stock_factors",
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("sector", sa.String(48)),
        *[sa.Column(c, sa.Float()) for c in (*list(COLS)[:-1], "ret", "resid")],
    )
    op.create_index("ix_equity_stock_factors_symbol", "equity_stock_factors", ["symbol"])
    op.execute(f"INSERT INTO equity_stock_factors (symbol, date, {', '.join(COLS)}) "
               f"SELECT symbol, date, {', '.join(COLS.values())} FROM compass_daily WHERE fx_resid IS NOT NULL")
    with op.batch_alter_table("compass_daily") as b:
        for c in reversed(list(COLS.values())):
            b.drop_column(c)
