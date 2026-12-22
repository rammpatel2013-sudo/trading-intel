"""Where live option / futures volume can be pulled from, in order (2026-12-21).

Mithil 12/21: "Current plan if it failed then back up plan u already did and then back up optionsdata. Our foundation
data table should list what all area where we can pull live volm". This list is the ONE registry; the table
``data_sources`` holds the same rows plus what was seen live (``share_pct`` = share of SPX 0DTE volume that came from
the source at ``last_ok``), written every 5 minutes by sd_live.py. ``get_data_sources`` (MCP) reads the table.

Order used by the code (role "in use" / "backup"): Convex volm -> Convex day_volume (cvx_live.fill_volume) ->
optionsdata (cvx_live.od_fill, sd_live.backup_legs). Everything else is listed so nobody hunts for it again; "not wired"
means no live reader uses it as volume for the map."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

LIVE_VOLUME = "live_volume"

# concept, rank, source, field, covers, refresh, side known?, stored in, role, note
_ROWS: tuple[tuple[str, int, str, str, str, str, bool, str, str, str], ...] = (
    (LIVE_VOLUME, 1, "convex", "chain volm / volm_buy / volm_sell", "SPX, SPY, QQQ (31 days, +-4.2%), VIX", "1 min", True,
     "greeks_chain (convex_min); live.json, book30_live.json", "in use",
     "0 all day on some SPX contracts that trade (16-18% of 0DTE volume on 12/21)"),
    (LIVE_VOLUME, 2, "convex day_volume", "chain day_volume", "same pull as rank 1", "1 min", False,
     "same as rank 1 (fills volm)", "backup",
     "equals volm on good contracts; before the open SPY / QQQ still hold yesterday's, so it is checked first"),
    (LIVE_VOLUME, 3, "optionsdata", "chain vendor_day_volume", "SPX, SPY, QQQ: today + next expiry, +-4%", "1 min", False,
     "od_chain_snap (every 15 min); od_vol.json", "backup",
     "had every contract Convex showed as 0 on 12/21; also carries today's book when the Convex file stops"),
    (LIVE_VOLUME, 4, "convex tape", "time and sales size", "SPX, SPY, QQQ and stocks, by trade", "live", True,
     "tas_prints", "cross-check", "large prints only (dollar floor), so never the full volume"),
    (LIVE_VOLUME, 5, "optionsdata NDX", "chain vendor_day_volume", "NDX to 7 days, +-6%", "minutes", False,
     "greeks_chain (od_min)", "in use", "Auction tab NDX book"),
    (LIVE_VOLUME, 6, "cvforge", "chain day_volume", "about 1,550 stocks and ETFs", "hourly", False,
     "greeks_chain (cvforge_bank)", "in use", "stock pages; too slow for the index map"),
    (LIVE_VOLUME, 7, "schwab chain", "totalVolume", "SPY, QQQ full chain; SPX too large for one call", "on request", False,
     "not stored", "not wired", "probe 12/13 only"),
    (LIVE_VOLUME, 8, "schwab stream", "ES / NQ futures total volume", "ES, NQ", "1 sec", True,
     "futures_l1_1s, bars_1m (schwab)", "in use", "futures volume, not options; side is a rough last-vs-quote split"),
)
FIELDS = ("concept", "rank", "source", "field", "covers", "refresh", "side_known", "stored_in", "role", "note")
_LIVE_KEYS = {"convex": "convex", "convex day_volume": "convex day_volume", "optionsdata": "optionsdata"}


def registry(concept: str | None = None) -> list[dict[str, Any]]:
    return [dict(zip(FIELDS, r, strict=True)) for r in _ROWS if concept in (None, r[0])]


def sync(session: Session, now: datetime) -> int:
    """Registry -> table: descriptions follow the code, live marks (share_pct, last_ok) are kept. A source dropped from
    the registry leaves the table."""
    from trading_intel.memory.models import DataSource

    have = {(r.concept, r.source): r for r in session.execute(select(DataSource)).scalars()}
    want = registry()
    for w in want:
        row = have.pop((w["concept"], w["source"]), None)
        if row is None:
            session.add(DataSource(**w, ingested_at=now))
        else:
            for k, v in w.items():
                if getattr(row, k) != v:
                    setattr(row, k, v)
                    row.ingested_at = now
    for old in have.values():
        session.delete(old)
    session.commit()
    return len(want)


def mark_live_volume(session: Session, live: dict, od_vol: dict, now: datetime) -> int:
    """Stamp what the live feed is using right now. The backup counts as healthy when its file is fresh, used or not."""
    from trading_intel.memory.models import DataSource

    def fresh(x: Any) -> bool:
        try:
            return abs((now - datetime.fromisoformat(str(x)[:19])).total_seconds()) <= 300
        except ValueError:
            return False

    sync(session, now)
    share = (live.get("SPX") or {}).get("vol_src") or {}
    ok_live, ok_od = bool(share) and fresh(live.get("ts")), fresh(od_vol.get("generated")) and any(
        (od_vol.get(s) or {}).get("rows") for s in ("SPX", "SPY", "QQQ"))
    n = 0
    for r in session.execute(select(DataSource).where(DataSource.concept == LIVE_VOLUME)).scalars():
        key = _LIVE_KEYS.get(r.source)
        if key is None:
            continue
        if ok_live:
            r.share_pct = share.get(key)
        if (ok_live and (share.get(key) or 0) > 0) or (key == "optionsdata" and ok_od):
            r.last_ok = now
            n += 1
    session.commit()
    return n


def get_data_sources(session: Session, concept: str = LIVE_VOLUME) -> dict[str, Any]:
    from trading_intel.memory.models import DataSource

    rows = session.execute(select(DataSource).where(DataSource.concept == concept).order_by(DataSource.rank)).scalars().all()
    if not rows:
        return {"concept": concept, "found": bool(registry(concept)), "from": "code list (table not filled yet)",
                "sources": registry(concept)}
    return {"concept": concept, "found": True, "from": "data_sources table",
            "sources": [{**{k: getattr(r, k) for k in FIELDS[1:]}, "share_of_spx_0dte_volume_pct": r.share_pct,
                         "last_ok": r.last_ok.isoformat(timespec="minutes") if r.last_ok else None} for r in rows]}
