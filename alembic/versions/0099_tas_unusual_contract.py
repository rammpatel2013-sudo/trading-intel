"""tas_unusual_contract (2026-12-05): MOD-like unusual single-stock contracts caught from EVERY tape print (rule v1:
>= 100 lots, >= 3x open interest before today, >= 5% of the name's normal day). One row per day per contract; written
by tas_capture_job via trading_intel/flow/unusual_contracts.py. Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0099_tas_unusual_contract"
down_revision: str | None = "0098_bars_15m"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tas_unusual_contract",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("root", sa.String(8), nullable=False),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("strike", sa.Float(), nullable=False),
        sa.Column("cp", sa.String(1), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("lots", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("buy_lots", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sell_lots", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("n_prints", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("premium_usd", sa.Float(), nullable=True),
        sa.Column("avg_price", sa.Float(), nullable=True),
        sa.Column("spot", sa.Float(), nullable=True),
        sa.Column("oi_prev", sa.Integer(), nullable=True),
        sa.Column("x_oi", sa.Float(), nullable=True),
        sa.Column("name_vol20", sa.Float(), nullable=True),
        sa.Column("pct_name", sa.Float(), nullable=True),
        sa.Column("otm_pct", sa.Float(), nullable=True),
        sa.Column("dte", sa.Integer(), nullable=True),
        sa.Column("first_ts", sa.DateTime(), nullable=True),
        sa.Column("last_ts", sa.DateTime(), nullable=True),
        sa.Column("flagged_ts", sa.DateTime(), nullable=True),
        sa.Column("peak_min_lots", sa.Integer(), nullable=True),
        sa.Column("peak_min_prints", sa.Integer(), nullable=True),
        sa.Column("peak_min_ts", sa.DateTime(), nullable=True),
        sa.Column("spread_lots", sa.Integer(), nullable=True),
        sa.Column("bid", sa.Float(), nullable=True),
        sa.Column("ask", sa.Float(), nullable=True),
        sa.Column("iv", sa.Float(), nullable=True),
        sa.Column("accum_days", sa.Integer(), nullable=True),
        sa.Column("prem_x_name", sa.Float(), nullable=True),
        sa.Column("trend", sa.String(80), nullable=True),
        sa.Column("trend_ok", sa.Boolean(), nullable=True),
        sa.Column("ext_atr", sa.Float(), nullable=True),
        sa.Column("market", sa.String(8), nullable=True),
        sa.Column("gamma_level", sa.Float(), nullable=True),
        sa.Column("vanna_level", sa.Float(), nullable=True),
        sa.Column("invalid_px", sa.Float(), nullable=True),
        sa.Column("next_earn", sa.Date(), nullable=True),
        sa.Column("earn_est", sa.Boolean(), nullable=True),
        sa.Column("confluence", sa.Integer(), nullable=True),
        sa.Column("informed", sa.Integer(), nullable=True),
        sa.Column("informed_tags", sa.String(160), nullable=True),
        sa.Column("close_day", sa.Float(), nullable=True),
        sa.Column("move_1d", sa.Float(), nullable=True),
        sa.Column("move_5d", sa.Float(), nullable=True),
        sa.Column("ctx_at", sa.DateTime(), nullable=True),
        sa.Column("build", sa.Boolean(), nullable=True),
        sa.Column("rule", sa.String(8), nullable=True),
        sa.Column("oi_next", sa.Integer(), nullable=True),
        sa.Column("oi_read", sa.String(8), nullable=True),
        sa.Column("source", sa.String(16), nullable=False, server_default="convex_tape"),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),  # eastern_now()
        sa.UniqueConstraint("trade_date", "root", "expiry", "strike", "cp", name="uq_tas_unusual_contract"),
    )
    op.create_index("ix_tas_unusual_contract_trade_date", "tas_unusual_contract", ["trade_date"])


def downgrade() -> None:
    op.drop_index("ix_tas_unusual_contract_trade_date", table_name="tas_unusual_contract")
    op.drop_table("tas_unusual_contract")
