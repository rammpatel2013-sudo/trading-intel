"""Upsert Jaguar trades from research/email_read/jaguar_trades/*.json into jaguar_trades.

Written by the daily email read (facts only, see trading_intel/jaguar/trades.py). Re-runnable: ON CONFLICT on
(trade_date, symbol, structure). Never overwrites a stated price with na.

    python scripts/jaguar_trades_load.py [--dry-run] [--dir research/email_read/jaguar_trades]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert as pg_insert

from trading_intel.config import get_settings
from trading_intel.jaguar.trades import clean_trade
from trading_intel.memory.db import make_session_factory
from trading_intel.memory.models import JaguarTrade
from trading_intel.timeutils import eastern_now


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", default="research/email_read/jaguar_trades")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    rows = []
    for f in sorted(Path(a.dir).glob("*.json")):
        for raw in json.loads(f.read_text(encoding="utf-8")):
            rows.append(clean_trade(raw))
    print(f"{len(rows)} trades from {a.dir}")
    for r in rows:
        print(f"  {r['trade_date']} {r['symbol']:6} {r['structure']:34} {r['entry_price']} ({r['entry_price_source']})")
    if a.dry_run or not rows:
        return
    sf = make_session_factory(get_settings())
    with sf() as s:
        for r in rows:
            r["ingested_at"] = eastern_now()
            ins = pg_insert(JaguarTrade).values(**r)
            upd = {k: v for k, v in r.items() if k not in ("trade_date", "symbol", "structure") and v is not None}
            s.execute(ins.on_conflict_do_update(constraint="uq_jaguar_trade", set_=upd))
        s.commit()
    print("upserted")


if __name__ == "__main__":
    main()
