"""tas_prints.ts to New York time for the old sessions + flag the partial tape days (2026-12-05) - DATA ONLY

Up to the 2026-11-19 clock fix, tas_capture stored ``ts`` as naive UTC; from 11/20 on it is naive Eastern. Readers
had to know the cut-over (positions.packages.to_et, decay_line_score.TAS_UTC_UNTIL, volpace's ts > captured_at test,
the sides / bets feeds' clock guess), and any new backtest that forgot it read the old days 4-5 hours off.

upgrade():
  1. every row with trade_date <= 2026-11-19 -> ts = (ts AT TIME ZONE 'UTC') AT TIME ZONE 'America/New_York'
     (DST-correct: 09-22 .. 10-31 shift -4 h, 11-02 .. 11-19 shift -5 h). captured_at is left as it was.
     The uq_tas_prints key (ts, symbol, price, size, source) cannot collide: the shifted rows land on their own
     session's daytime, the first ET-stamped rows (11/20) start at 11/19 20:15 (overnight session).
  2. tape_coverage_daily gets the SPX* rows the tape_health job never wrote (it started 11/22) for the sessions of
     the full-capture era before 11/18: 11/05, 11/12, 11/13 = 'hole' (partial capture, window in empty_rth_slots),
     11/16, 11/17 = 'ok'. Existing rows are never touched (ON CONFLICT DO NOTHING). Marked 'alembic 0095:' so the
     downgrade removes exactly these.
The readers' own conversions are switched off in the same change (packages.to_et / decay_line_score), so nothing is
shifted twice. downgrade() reverses both steps exactly (no trading print sits in the DST-ambiguous 01:00 hour).
Hand-written - never autogenerate.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0095_tas_prints_et"
down_revision: str | None = "0094_blank_settled_greeks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CUT = "2026-11-19"   # last session stored in UTC
_PARTIAL = ("2026-11-05", "2026-11-12", "2026-11-13")
_FULL = ("2026-11-16", "2026-11-17")
_TAG = "alembic 0095:"


def upgrade() -> None:
    op.execute(f"UPDATE tas_prints SET ts = (ts AT TIME ZONE 'UTC') AT TIME ZONE 'America/New_York' "
               f"WHERE trade_date <= DATE '{CUT}'")
    days = ", ".join(f"DATE '{d}'" for d in (*_PARTIAL, *_FULL))
    partial = ", ".join(f"DATE '{d}'" for d in _PARTIAL)
    op.execute(f"""
        INSERT INTO tape_coverage_daily (date, root, prints, contracts, first_et, last_et, empty_rth_slots, status,
                                         ingested_at)
        SELECT trade_date, 'SPX*', count(*), sum(size)::float,
               to_char(min(ts), 'HH24:MI'), to_char(max(ts), 'HH24:MI'),
               CASE WHEN trade_date IN ({partial})
                    THEN '{_TAG} partial capture, prints only ' || to_char(min(ts), 'HH24:MI') || '-'
                         || to_char(max(ts), 'HH24:MI') || ' ET'
                    ELSE '{_TAG} backfilled' END,
               CASE WHEN trade_date IN ({partial}) THEN 'hole' ELSE 'ok' END,
               now()
          FROM tas_prints
         WHERE trade_date IN ({days}) AND root IN ('SPX', 'SPXW')
         GROUP BY trade_date
        ON CONFLICT (date, root) DO NOTHING
    """)


def downgrade() -> None:
    op.execute(f"DELETE FROM tape_coverage_daily WHERE empty_rth_slots LIKE '{_TAG}%'")
    op.execute(f"UPDATE tas_prints SET ts = (ts AT TIME ZONE 'America/New_York') AT TIME ZONE 'UTC' "
               f"WHERE trade_date <= DATE '{CUT}'")
