"""Where option chains may be stored (2026-12-23). One home per chain; everything else needs a reason on this list.

Mithil 12/23 "find a way to make sure we are not story option chain data at multiple places". ``tests/test_chain_homes.py``
fails when a new table holds contracts, a new file writes one, or an ``extra`` is added. ``check`` runs every night inside
data_watch and names any copy the list does not allow. Read a finished day through chain_bank/closing.py. Kinds:
  home     the one place a chain is read from
  backup   the second vendor, read only when the home is missing
  morning  the 08:35 index book: the day's open interest before the open
  minute   the live map's chain through the day (history, not a copy of the close)
  extra    a second copy of a close that some files still read. TO REMOVE: this group may only get shorter
  retired  no longer written; old days stay"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

INDEX3 = ("SPX", "SPY", "QQQ")


@dataclass(frozen=True)
class Place:
    table: str
    source: str             # regular expression, whole string
    names: str              # index = SPX SPY QQQ, stock = the rest, any
    kind: str
    what: str
    pulls: int | None = 1   # stored pulls a day; None = many


PLACES: tuple[Place, ...] = (
    Place("oi_chain_eod", r"cvx_full(_set)?", "index", "home", "Convex, every strike, after the close"),
    Place("greeks_chain", r"cvforge_bank", "stock", "home", "CVForge, every strike, the closing pull"),
    Place("oi_chain_eod", r"od_full:.+", "any", "backup", "optionsdata.ai: SPX SPY QQQ VIX and the big seven"),
    Place("oi_chain_eod", r"convex_am(_set)?", "index", "morning", "Convex 08:35"),
    Place("greeks_chain", r"convex_min", "index", "minute", "Convex, the live map's pull", None),
    Place("greeks_chain", r"od_min", "any", "minute", "optionsdata.ai, NDX", None),
    Place("greeks_chain", r"convex_focus", "stock", "minute", "Convex, the day's focus picks", None),
    Place("oi_chain_eod", r"(adj_)?convex_eod(_set)?", "any", "extra", "Convex evening pull of the watchlist, about 40 readers"),
    Place("oi_chain_eod", r"adj_(cvx_full|convex_am)(_set)?", "index", "extra", "adjusted contracts of the two index pulls"),
    Place("greeks_chain", r"cvforge_bank", "index", "extra", "the bank's own SPX SPY QQQ rows: auction levels, compass"),
    Place("greeks_chain", r"(adj_)?convex", "any", "retired", "the 19:10 second copy (chain_snapshot), stopped 2026-12-23"),
)

# every table with a strike column: what one row is. Only "chain" tables may hold a pulled chain.
CONTRACT_TABLES: dict[str, str] = {
    "greeks_chain": "chain", "oi_chain_eod": "chain", "vix_options_chain": "chain",
    "od_chain_snap": "samples", "od_minute": "samples", "surface_snapshots": "samples", "wall_reads": "samples",
    "live_gex": "retired", "intraday_flow": "retired",
    "contracts": "names", "tas_prints": "trades", "tas_crowd_minute": "trades", "tas_daily_contract": "trades",
    "tas_unusual_contract": "trades", "flow_alert": "trades",
    "pos_book_daily": "positions", "pos_ledger": "positions", "pos_days": "positions", "pos_full_ledger": "positions",
    "pos_tape_ledger": "positions", "od_positions": "positions", "flow_player_sightings": "positions",
}

# the only files that may write a chain table
WRITERS: dict[str, str] = {
    "trading_intel/scheduler/jobs/chain_bank.py": "greeks_chain", "trading_intel/focus/feed.py": "greeks_chain",
    "scripts/cvxmap/chain_bank_min.py": "greeks_chain", "scripts/cvxmap/es_stream.py": "greeks_chain",
    "trading_intel/scheduler/jobs/oi_chain_eod.py": "oi_chain_eod",
    "trading_intel/scheduler/jobs/index_walls_am.py": "oi_chain_eod",
    "trading_intel/scheduler/jobs/od_chain_load.py": "oi_chain_eod",
}
SAMPLE = (*INDEX3, "NVDA", "AAPL", "LEN")


def place_of(table: str, source: str, symbol: str) -> Place | None:
    group = "index" if symbol in INDEX3 else "stock"
    return next((p for p in PLACES if p.table == table and p.names in (group, "any") and re.fullmatch(p.source, source)), None)


def judge(symbol: str, found: dict[tuple[str, str], int]) -> list[str]:
    """``found`` = {(table, source): pulls stored that day} of one name -> what is wrong with it, in plain words."""
    out, kinds = [], set()
    for (table, source), n in sorted(found.items()):
        p = place_of(table, source, symbol)
        if p is None:
            out.append(f"{symbol}: chain stored in a place nobody listed ({table}, {source})")
            continue
        kinds.add(p.kind)
        if p.kind == "retired":
            out.append(f"{symbol}: the retired copy is being written again ({table}, {source})")
        elif p.pulls is not None and n > p.pulls:
            out.append(f"{symbol}: the same chain saved {n} times ({table}, {source})")
    if "home" not in kinds:
        out.append(f"{symbol}: no closing chain in its home" + (", the backup is used" if "backup" in kinds else ""))
    return out


def check(session: Any, day: date, symbols: tuple[str, ...] = SAMPLE) -> list[str]:  # noqa: ANN401
    """The nightly look at six names."""
    from sqlalchemy import func, select

    from trading_intel.memory.models import GreeksChain, OiChainEod

    out = []
    a, b = datetime.combine(day, time.min), datetime.combine(day + timedelta(days=1), time.min)
    for sym in symbols:
        found: dict[tuple[str, str], int] = {}
        for t in (GreeksChain, OiChainEod):
            for src, n in session.execute(select(t.source, func.count(func.distinct(t.ts))).where(
                    t.symbol == sym, t.ts >= a, t.ts < b).group_by(t.source)):
                found[(t.__tablename__, src)] = int(n)
        out += judge(sym, found)
    return out


def extras() -> list[Place]:
    return [p for p in PLACES if p.kind == "extra"]
