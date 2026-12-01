"""compass_daily tc_* (all-stock technical study) + dt_events + wall_reads + od_minute (batch5, 2026-12-01)

Mithil 12/01: day trade stocks + swing 1-6 weeks - technical study of all stocks (Ripster clouds, MA slope, Fib),
high / low of day breaks working or not, option volume / IV at the wall vs ATM (Lakha wall-hold) from
optionsdata.ai, and our own copy of the minute series the wall read used. Columns documented in
trading_intel/memory/models_daytrade.py and models_compass.py (TECH_*; rule 8: per-name daily -> compass_daily). Hand-written - never autogenerate.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0086_daytrade_tech"
down_revision: str | None = "0085_beta_reset_credit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

F, I, B = sa.Float(), sa.Integer(), sa.Boolean()
TECH_INTS = "c512_d c3450_d c3450_days c512_w c3450_w"
TECH_FLOATS = "cloud_dist slope20 slope50 slope200 swing_hi swing_lo fib_pos fib_near fib_near_px hi20 lo20 atr14 relvol dv20"
TECH_BOOLS = "above200 swing_up bo20 bd20"


def _cols(names, typ):  # noqa: ANN001, ANN202
    return [sa.Column(n, typ, nullable=True) for n in names.split()]


def upgrade() -> None:
    with op.batch_alter_table("compass_daily") as b:
        for c in TECH_INTS.split():
            b.add_column(sa.Column(f"tc_{c}", sa.Integer(), nullable=True))
        for c in TECH_FLOATS.split():
            b.add_column(sa.Column(f"tc_{c}", sa.Float(), nullable=True))
        for c in TECH_BOOLS.split():
            b.add_column(sa.Column(f"tc_{c}", sa.Boolean(), nullable=True))
        b.add_column(sa.Column("tc_setup", sa.String(24), nullable=True))
    op.create_index("ix_compass_daily_date_tc_setup", "compass_daily", ["date", "tc_setup"])
    op.create_table(
        "dt_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("side", sa.Integer(), nullable=True),
        *_cols("price level relvol", F),
        sa.Column("detail", sa.String(200), nullable=True),
        *_cols("ret_30 ret_60 ret_close mfe mae", F),
        sa.Column("scored_at", sa.DateTime(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("day", "symbol", "kind", "ts", name="uq_dt_events"),
    )
    op.create_table(
        "wall_reads",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("expiry", sa.Date(), nullable=False),
        *_cols("spot atm_k atm_iv cw_k cw_gex cw_iv cw_mid cw_bid cw_ask cw_vol", F),
        sa.Column("cw_iid", sa.BigInteger(), nullable=True),
        *_cols("pw_k pw_gex pw_iv pw_mid pw_bid pw_ask pw_vol", F),
        *_cols("pw_iid atm_iid_c atm_iid_p", sa.BigInteger()),
        sa.Column("cw_read", sa.String(12), nullable=True),
        sa.Column("pw_read", sa.String(12), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("symbol", "ts", "expiry", name="uq_wall_reads"),
    )
    op.create_index("ix_wall_reads_day", "wall_reads", ["day"])
    op.create_table(
        "od_minute",
        sa.Column("iid", sa.BigInteger(), primary_key=True),
        sa.Column("ts", sa.DateTime(), primary_key=True),
        sa.Column("symbol", sa.String(16), nullable=True),
        *_cols("iv mid delta bid ask", F),
        sa.Column("ingested_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("od_minute")
    op.drop_index("ix_wall_reads_day", table_name="wall_reads")
    op.drop_table("wall_reads")
    op.drop_table("dt_events")
    op.drop_index("ix_compass_daily_date_tc_setup", table_name="compass_daily")
    with op.batch_alter_table("compass_daily") as b:
        for c in ["setup", *TECH_BOOLS.split()[::-1], *TECH_FLOATS.split()[::-1], *TECH_INTS.split()[::-1]]:
            b.drop_column(f"tc_{c}")
