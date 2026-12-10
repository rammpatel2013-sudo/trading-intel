"""seed_heal_20261210.py - created 2026-12-10. One-off, safe to re-run. Delete after the first good run.

History for the safety page market repair checklist (trading_intel/market/heal_check.py):
1. Daily bars for the new reference symbols NYA (NYSE Composite) and SMH (quotes_daily, ~5 years; settled bars never
   overwritten). After this the daily quotes_daily job keeps them current (REGIME_REF_SYMBOLS).
2. vix_data.vxn / vix_data.rvx (alembic 0102) for every stored day from Cboe's VXN / RVX history files (update only
   where empty). After this the daily vix_snapshot job files them.

Run: python scripts/seed_heal_20261210.py      (NAS: run_script.sh seed_heal_20261210)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    from sqlalchemy import select

    from trading_intel.clients.cboe import CboeClient
    from trading_intel.clients.fmp_prices import fmp_price_source
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.memory.models import VixData
    from trading_intel.scheduler.jobs import quotes_daily

    st = get_settings()
    need = {"NYA", "SMH"}
    missing = need - set(st.regime_ref_symbols)
    if missing:
        print(f"[WARN] REGIME_REF_SYMBOLS is overridden in .env and lacks {sorted(missing)} - add them there,"
              " or the daily job will not keep them current.")
    with make_session_factory(st)() as s:
        quotes_daily.run(s, fmp_price_source(), settings=st, period=st.QUOTES_BACKFILL_PERIOD, symbols=sorted(need))
        print("quotes_daily: NYA + SMH back-filled")
        cboe = CboeClient()
        hist = {col: dict(cboe.index_history(name) or []) for col, name in (("vxn", "VXN"), ("rvx", "RVX"))}
        print("cboe history rows:", {k: len(v) for k, v in hist.items()})
        n = 0
        for r in s.execute(select(VixData)).scalars():
            for col, h in hist.items():
                if getattr(r, col) is None and r.date in h:
                    setattr(r, col, float(h[r.date]))
                    n += 1
        s.commit()
        print("vix_data vxn/rvx cells filled:", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
