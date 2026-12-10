"""world_check_20261210 - one-off check after the 2026-12-10 world-tape fix. Read-only: writes nothing.

Runs trading_intel.auction.context.world() as the 08:10 auction read does and prints every row, so the fix is proven on
live data the same afternoon (oil, metals, crops, FX, crypto, ES / NQ futures filled; Asia / Europe on today's session).

    bash scripts/nas/run_script.sh world_check_20261210
"""

from __future__ import annotations

import sys

from trading_intel.auction import context as cx
from trading_intel.clients.cvforge import CVForgeClient
from trading_intel.config import get_settings
from trading_intel.timeutils import eastern_now


def main() -> int:
    now = eastern_now()
    gaps: list[str] = []
    w = cx.world(CVForgeClient(get_settings(), timeout=60.0), now, gaps)
    n_all = sum(len(items) for items in cx.WORLD.values())
    n_got = sum(len(rows) for rows in w.values())
    print(f"world tape at {now:%Y-%m-%d %H:%M} ET: {n_got} of {n_all} rows")
    for grp, items in cx.WORLD.items():
        rows = {r["label"]: r for r in w.get(grp, [])}
        print(f"-- {grp}: {len(rows)} of {len(items)}")
        for label, _, _ in items:
            r = rows.get(label)
            if r is None:
                print(f"   {label:<20} MISSING")
                continue
            mv = "n/a" if r["move"] is None else f"{r['move']:+.2f}"
            print(f"   {label:<20} {r['symbol']:<10} last {r['last']:<12} move {mv:<8} "
                  f"{'open' if r['open'] else 'not open'}  spark {len(r['spark'])}")
    print("gaps:", "; ".join(gaps) or "none")
    return 0 if n_got >= n_all - 3 else 1


if __name__ == "__main__":
    sys.exit(main())
