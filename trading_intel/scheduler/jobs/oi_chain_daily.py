"""Scheduled job (EOD, after oi_chain_eod): roll the per-strike chain into ``oi_chain_daily``.

``oi_chain_eod`` is huge (~6M rows) and pruned at ``OI_CHAIN_RETENTION_DAYS``;
``oi_chain_daily`` keeps one row per (symbol, day) FOREVER so the reports can trend
OI / volume / net GEX / walls / ATM IV over years, not months.

One set-based Postgres statement per run: every (symbol, day) present in
``oi_chain_eod`` since ``since`` is aggregated and upserted (rule 5 — re-runs
refresh, never duplicate). The first run backfills the whole surviving window.

Conventions: ``gxoi`` is stored unsigned per side, so ``net_gxoi`` = calls − puts
(dealer-long-calls / short-puts convention, same as the reports). Walls = strike
with the largest same-side gxoi over 0–60 DTE (matches ``get_walls``). Spot =
that day's ``quotes_daily`` close. Descriptor only (rule 4).

2026-11-21: reads only ``convex*`` rows (the SPX full-chain bank ``cvx_full*`` doubled SPX) and only the
newest book of each day (SPX now has an 08:35 book at 00:00 and a closing book at 16:00).

2026-12-23: for stocks this is only the first draft of the day's row. jobs/wall_levels.py, next in the same task, replaces
open interest, volume, gamma and walls with the full closing chain's (source ``cvforge_bank``).

Manual run:
    python -m trading_intel.scheduler.jobs.oi_chain_daily            # last 10 days
    python -m trading_intel.scheduler.jobs.oi_chain_daily --all      # full backfill
"""

from __future__ import annotations

import sys
import uuid
from datetime import date, timedelta

import structlog
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.config import get_settings
from trading_intel.memory.db import make_session_factory
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

DEFAULT_LOOKBACK_DAYS = 10

_SQL = text("""
WITH book AS (
    -- one book per (symbol, day): the newest stamp (SPX: the 16:00 closing book beats the 08:35 one).
    -- Only reader books (convex*): the SPX full-chain bank (cvx_full*) would double every SPX total.
    SELECT symbol, max(ts) AS ts
    FROM oi_chain_eod
    WHERE ts >= :since AND source LIKE 'convex%'
    GROUP BY symbol, ts::date
),
base AS (
    SELECT e.symbol, e.ts::date AS d, e.source, e.expiry, e.strike, e.cp, e.dte,
           e.oi, e.oi_change, e.volume, e.gxoi, e.dxoi, e.vxoi, e.iv, e.gamma
    FROM oi_chain_eod e
    JOIN book b ON b.symbol = e.symbol AND b.ts = e.ts
    WHERE e.source LIKE 'convex%'
),
spot AS (
    SELECT symbol, date AS d, close FROM quotes_daily WHERE date >= :since_d
    UNION ALL
    -- 2026-12-21: the SPX daily quote lands after this job (12/21: no price, so no side rule) -> the minute engine's
    -- price just after 16:00, only while that day has no daily quote
    (SELECT DISTINCT ON (l.symbol, l.ts::date) l.symbol, l.ts::date, l.spot
     FROM sd_levels l
     WHERE l.symbol IN ('SPX', 'SPY', 'QQQ') AND l.book = 'all' AND l.spot IS NOT NULL AND l.ts >= :since_d
       AND l.ts::time BETWEEN '16:00' AND '16:05'
       AND NOT EXISTS (SELECT 1 FROM quotes_daily q WHERE q.symbol = l.symbol AND q.date = l.ts::date)
     ORDER BY l.symbol, l.ts::date, l.ts DESC)
),
agg AS (
    SELECT symbol, d, max(source) AS source,
           sum(oi) FILTER (WHERE cp = 'C') AS call_oi,
           sum(oi) FILTER (WHERE cp = 'P') AS put_oi,
           sum(volume) FILTER (WHERE cp = 'C') AS call_volume,
           sum(volume) FILTER (WHERE cp = 'P') AS put_volume,
           sum(oi_change) FILTER (WHERE cp = 'C') AS call_oi_change,
           sum(oi_change) FILTER (WHERE cp = 'P') AS put_oi_change,
           sum(gxoi) FILTER (WHERE cp = 'C') AS call_gxoi,
           sum(gxoi) FILTER (WHERE cp = 'P') AS put_gxoi,
           sum(dxoi) AS net_dxoi,
           sum(vxoi) AS net_vxoi,
           count(*) AS n_contracts
    FROM base GROUP BY symbol, d
),
-- 2026-12-11 ONE wall definition (greeks/wall_def.py), SQL form. 2026-12-12 (Mithil, plan v4 D7): the official
-- wall weighed each contract by raw OI + today's volume; 2026-12-21 (Mithil: "should not shift based on volume but
-- OI"): raw OI only. The matched same-strike call/put OI is NOT taken off any more (a box spans two strikes - that
-- view lives beside it in wall_levels). The call wall must sit at or above spot and the put wall at or below it
-- (spot = that day's close; no close yet = no side rule). tests/test_wall_def.py keeps this equal to wall_def.
-- (Own-IV rescale of the 08:35 book is Python-only; the stored 16:00 books are unaffected.)
leg AS (
    SELECT symbol, d, expiry, strike, cp, sum(oi) AS oi, sum(gxoi) AS g, sum(volume) AS v, avg(gamma) AS gm
    FROM base WHERE dte BETWEEN 0 AND 60 AND (gxoi IS NOT NULL OR gamma IS NOT NULL)
    GROUP BY symbol, d, expiry, strike, cp
),
by_strike AS (
    SELECT l.symbol, l.d, l.cp, l.strike,
           sum(coalesce(l.g, 0)) AS g
    FROM leg l
    LEFT JOIN spot sp ON sp.symbol = l.symbol AND sp.d = l.d
    WHERE sp.close IS NULL
       OR (l.cp = 'C' AND l.strike >= sp.close)
       OR (l.cp = 'P' AND l.strike <= sp.close)
    GROUP BY l.symbol, l.d, l.cp, l.strike
),
walls AS (
    SELECT DISTINCT ON (symbol, d, cp) symbol, d, cp, strike, g
    FROM by_strike ORDER BY symbol, d, cp, g DESC, CASE WHEN cp = 'P' THEN -strike ELSE strike END   -- ties: the nearer strike
),
atm AS (
    SELECT DISTINCT ON (b.symbol, b.d) b.symbol, b.d,
           avg(b.iv) OVER (PARTITION BY b.symbol, b.d, b.expiry, b.strike) AS iv
    FROM base b JOIN spot s ON s.symbol = b.symbol AND s.d = b.d
    WHERE b.dte BETWEEN 20 AND 45 AND b.iv IS NOT NULL AND b.iv > 0
    ORDER BY b.symbol, b.d, abs(b.strike - s.close), abs(b.dte - 30)
)
INSERT INTO oi_chain_daily (
    symbol, ts, source, spot, call_oi, put_oi, call_volume, put_volume,
    call_oi_change, put_oi_change, net_gxoi, call_gxoi, put_gxoi, net_dxoi, net_vxoi,
    call_wall, call_wall_gxoi, put_wall, put_wall_gxoi, atm_iv_30d, n_contracts)
SELECT a.symbol, a.d, a.source, s.close, a.call_oi, a.put_oi, a.call_volume,
       a.put_volume, a.call_oi_change, a.put_oi_change,
       coalesce(a.call_gxoi, 0) - coalesce(a.put_gxoi, 0), a.call_gxoi, a.put_gxoi,
       a.net_dxoi, a.net_vxoi, wc.strike, wc.g, wp.strike, wp.g, coalesce(own.iv30, atm.iv), a.n_contracts
FROM agg a
LEFT JOIN spot s ON s.symbol = a.symbol AND s.d = a.d
LEFT JOIN walls wc ON wc.symbol = a.symbol AND wc.d = a.d AND wc.cp = 'C'
LEFT JOIN walls wp ON wp.symbol = a.symbol AND wp.d = a.d AND wp.cp = 'P'
LEFT JOIN atm ON atm.symbol = a.symbol AND atm.d = a.d
-- 2026-12-22: the 30-day IV is the owner's; this job's own read of one vendor contract (SPY 12/22: 58.9%, real 13.7%)
-- only fills names the owner does not have
LEFT JOIN compass_daily own ON own.symbol = a.symbol AND own.date = a.d AND own.iv_src IN ('own_od', 'own_cvx', 'cvforge_bank')
ON CONFLICT ON CONSTRAINT uq_oi_chain_daily DO UPDATE SET
    spot = EXCLUDED.spot, atm_iv_30d = EXCLUDED.atm_iv_30d,
    -- 2026-12-23: a stock's row holds its full chain once jobs/wall_levels.py has written it; this near-the-price
    -- pull never overwrites that
    source = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.source ELSE EXCLUDED.source END,
    call_oi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.call_oi ELSE EXCLUDED.call_oi END,
    put_oi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.put_oi ELSE EXCLUDED.put_oi END,
    call_volume = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.call_volume ELSE EXCLUDED.call_volume END,
    put_volume = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.put_volume ELSE EXCLUDED.put_volume END,
    call_oi_change = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.call_oi_change ELSE EXCLUDED.call_oi_change END,
    put_oi_change = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.put_oi_change ELSE EXCLUDED.put_oi_change END,
    net_gxoi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.net_gxoi ELSE EXCLUDED.net_gxoi END,
    call_gxoi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.call_gxoi ELSE EXCLUDED.call_gxoi END,
    put_gxoi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.put_gxoi ELSE EXCLUDED.put_gxoi END,
    net_dxoi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.net_dxoi ELSE EXCLUDED.net_dxoi END,
    net_vxoi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.net_vxoi ELSE EXCLUDED.net_vxoi END,
    call_wall = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.call_wall ELSE EXCLUDED.call_wall END,
    call_wall_gxoi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.call_wall_gxoi ELSE EXCLUDED.call_wall_gxoi END,
    put_wall = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.put_wall ELSE EXCLUDED.put_wall END,
    put_wall_gxoi = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.put_wall_gxoi ELSE EXCLUDED.put_wall_gxoi END,
    n_contracts = CASE WHEN oi_chain_daily.source = 'cvforge_bank' THEN oi_chain_daily.n_contracts ELSE EXCLUDED.n_contracts END
""")


def run(session: Session, *, since: date | None = None) -> int:
    """Aggregate every (symbol, day) in ``oi_chain_eod`` on/after ``since``. Returns rows."""
    since = since or (eastern_now().date() - timedelta(days=DEFAULT_LOOKBACK_DAYS))
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="oi_chain_daily")
    bound.info("oi_chain_daily.start", since=since.isoformat())
    res = session.execute(_SQL, {"since": since, "since_d": since})
    session.commit()
    n = res.rowcount or 0
    bound.info("oi_chain_daily.done", rows=n)
    return n


if __name__ == "__main__":  # pragma: no cover
    s = get_settings()
    with make_session_factory(s)() as sess:
        given = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--since=")]
        run(sess, since=date.fromisoformat(given[0]) if given else date(2000, 1, 1) if "--all" in sys.argv else None)
