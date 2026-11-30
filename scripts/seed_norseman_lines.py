"""seed_norseman_lines.py - created 2026-11-22 (monday1 #5, Norseman peaks + gaps). One-off, safe to re-run.

1. Price history for the new Norseman lines (QQQ, QQEW = average Nasdaq 100 stock, IXIC = all-Nasdaq index):
   quotes_daily for the regime reference symbols, ~5 years (settled bars are never overwritten).
2. Nasdaq 100 members (equity_members index_code NDX100 = today's QQQ holdings) via the normal universe refresh,
   then daily bars for any member we hold no bars for yet (most are already S&P 500 members).
After this the daily jobs keep both current: quotes_daily (regime symbols) and equity_daily (bars for all members);
equity_weekly refreshes the member list.

Run: python scripts/seed_norseman_lines.py      (NAS: run_script.sh seed_norseman_lines)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    from trading_intel.clients.equity_data import default_source
    from trading_intel.clients.fmp_prices import fmp_price_source
    from trading_intel.config import get_settings
    from trading_intel.equity import pipeline as pl
    from trading_intel.equity import store
    from trading_intel.memory.db import make_session_factory
    from trading_intel.scheduler.jobs import quotes_daily
    from trading_intel.timeutils import eastern_today

    st = get_settings()
    need = {"QQQ", "QQEW", "IXIC"}
    missing = need - set(st.regime_ref_symbols)
    if missing:
        print(f"[WARN] REGIME_REF_SYMBOLS is overridden in .env and lacks {sorted(missing)} - add them there.")
    today = eastern_today()
    with make_session_factory(st)() as s:
        quotes_daily.run(s, fmp_price_source(), settings=st, period=st.QUOTES_BACKFILL_PERIOD,
                         symbols=sorted(set(st.regime_ref_symbols) | need))
        print("quotes_daily: regime symbols back-filled")
        src = default_source(st)
        ivs = pl.refresh_universe(s, src, today)
        ndx = sorted({iv.symbol for iv in ivs if iv.index_code == "NDX100"})
        have = store.last_bar_dates(s)
        new = [x for x in ndx if x not in have]
        print(f"NDX100 members: {len(ndx)}; without bars: {len(new)} {new}")
        if new:
            pl.refresh_bars(s, src, new, today)
        if len(ndx) < 90:
            print("[WARN] fewer than 90 Nasdaq 100 members - QQQ holdings call may have failed")
            return 1
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
