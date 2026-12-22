"""repeat_patterns - created 2026-12-22. Nightly search of the whole SPX option tape for repeat traders.

Mithil 12/22: "how are u going to find repeated trader like this ... its about pattern recognition ... when u look for
all trade data we have so far, u can find pattern". No rule per trader: positions that come back on many days are found
and checked against shuffled tapes (trading_intel/positions/repeat_patterns.py). Test + numbers: project doc
claude/repeat-pattern-search-20261222.md. Record and tell only: the position book, the MAP and signals do not read it.

Each run
  1. redoes the last --days sessions: tape -> one row per exact position a day (pos_packages, source 'repeat'), kept for
     good so monthly and quarterly habits can show up later;
  2. compares the last LOOK sessions; a pattern keeps its slug ('habit-...') from the first night on;
  3. writes flow_player_sightings (one row per position per day; action 'roll' = short strike moved) + flow_players;
  4. posts one card (post "repeat_traders") only when something happened: a new pattern, a big roll, a day 3x its usual
     size, or a daily trader who stopped. Quiet nights send nothing.

Runs at the end of pos_packages in the existing task "TI flow bank od" 17:25 - no new task. By hand:
    python -m trading_intel.scheduler.jobs.repeat_patterns [--days 3] [--backfill] [--no-post] [--post-all]
    python -m trading_intel.scheduler.jobs.repeat_patterns --name habit-vertical-p-1d-w100-c35d9 "100-Wide Next-Day Seller"
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import structlog
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from trading_intel.positions import repeat_events as RE
from trading_intel.positions import repeat_patterns as RP
from trading_intel.timeutils import eastern_now, same_day_settled

log = structlog.get_logger(__name__)
OUT = Path(__file__).resolve().parents[3] / "reports" / "repeat_patterns"
FIRST = date(2026, 11, 16)       # full SPX tape from here on (before it: gaps and a ~1% sample)
LOOK, SLOW_LOOK = 130, 520       # sessions compared: usual habits / monthly and quarterly ones
ROLL_ALERT, SIZE_X, STOPPED = 1000, 3.0, 3

TAPE_SQL = """
SELECT ts, root, expiry, strike, cp, price, size, spot, delta, iv FROM tas_prints
 WHERE trade_date = :d AND root IN ('SPX', 'SPXW') AND size >= :m AND expiry IS NOT NULL AND strike IS NOT NULL
"""


def _day(v: Any) -> date:  # noqa: ANN401
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _insert(session: Session, model: Any) -> Any:  # noqa: ANN401
    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    return insert(model)


# ---------------------------------------------------------------- 1. tape -> one row per position a day
def load_tape(session: Session, d: date) -> pd.DataFrame:
    rows = session.execute(text(TAPE_SQL), {"d": d, "m": RE.MIN_PRINT}).all()
    df = pd.DataFrame(rows, columns=list(RE.COLS))
    if df.empty:
        return df
    df["ts"] = [t if isinstance(t, datetime) else datetime.fromisoformat(str(t)) for t in df["ts"]]
    df["expiry"] = [_day(x) for x in df["expiry"]]
    for c in ("price", "size", "spot", "delta", "iv", "strike"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def tape_days(session: Session) -> list[date]:
    q = text("SELECT DISTINCT trade_date FROM tas_prints WHERE root = 'SPXW' AND trade_date >= :s ORDER BY 1")
    now = eastern_now()                 # overnight prints already carry the next session's date: wait for its close
    return [x for x in (_day(r[0]) for r in session.execute(q, {"s": FIRST})) if same_day_settled(x, now)]


def save_events(session: Session, d: date, events: list[dict[str, Any]], now: datetime) -> int:
    """Replace the day's rows (a re-run after late prints must not leave old ones behind)."""
    from trading_intel.memory.models_positions import PosPackage

    rows = list({r["pkg_key"]: r for r in (RE.to_row(e, now) for e in events)}.values())
    if not rows:
        return 0
    session.execute(text("DELETE FROM pos_packages WHERE symbol = 'SPX' AND source = :s AND trade_date = :d"),
                    {"s": RE.SOURCE, "d": d})
    session.execute(_insert(session, PosPackage), rows)
    session.commit()
    return len(rows)


def load_events(session: Session) -> list[dict[str, Any]]:
    q = text("SELECT trade_date, pkg_key, structure, cp, lots, fills, legs FROM pos_packages "
             "WHERE symbol = 'SPX' AND source = :s ORDER BY trade_date, pkg_key")
    return [RE.from_row(dict(r._mapping)) for r in session.execute(q, {"s": RE.SOURCE})]


# ---------------------------------------------------------------- 2-3. patterns
def load_known(session: Session) -> dict[str, set[tuple[date, str]]]:
    q = text("SELECT player_slug, date, ref FROM flow_player_sightings WHERE player_slug LIKE :p AND action = 'seen'")
    out: dict[str, set[tuple[date, str]]] = {}
    for slug, d, ref in session.execute(q, {"p": RP.SLUG + "%"}):
        out.setdefault(slug, set()).add((_day(d), ref))
    return out


def load_names(session: Session) -> dict[str, str]:
    q = text("SELECT slug, name FROM flow_players WHERE slug LIKE :p AND name IS NOT NULL")
    return {s: n for s, n in session.execute(q, {"p": RP.SLUG + "%"})}


def search(events: list[dict[str, Any]], known: dict[str, set[tuple[date, str]]]) -> dict[str, Any]:
    """Everything the card, the tables and the MCP tool show. Pure."""
    sessions = sorted({e["date"] for e in events})
    recent = [e for e in events if e["date"] in set(sessions[-LOOK:])]
    check = RP.bars(recent)
    pat = RP.assign(events if known else recent, known, {f: x["need"] for f, x in check.items()})
    mine = {(e["date"], e["key"]) for x in pat.values() for e in x}
    for x in RP.slow([e for e in events if e["date"] in set(sessions[-SLOW_LOOK:])
                      and (e["date"], e["key"]) not in mine], sessions):
        pat[RP.new_slug(x, set(pat))] = x
    return {"sessions": sessions, "check": check, "patterns": pat, "new": sorted(set(pat) - set(known)),
            "pairs": RP.pairs({s: [e for e in x if e["date"] in set(sessions[-LOOK:])] for s, x in pat.items()}),
            "rolls": RP.rolls(pat, events)}


def sighting_rows(res: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    by_key = {(e["date"], e["key"]): e for x in res["patterns"].values() for e in x}
    out: dict[tuple, dict[str, Any]] = {}

    def add(slug: str, e: dict[str, Any], action: str) -> None:
        a, b = e["legs"][e["near"]], max(e["legs"], key=lambda x: abs(x[2] - e["legs"][e["near"]][2]))
        out[(e["date"], slug, e["key"])] = {
            "date": e["date"], "player_slug": slug, "ref": e["key"], "structure": e["kind"], "cp": e["cp"],
            "expiry": a[1], "strike": a[2], "strike2": b[2] if len(e["legs"]) > 1 else None,
            "dte": (a[1] - e["date"]).days, "otm_pct": round(e["otm"], 2), "lots": float(e["lots"]), "side": 0,
            "action": action, "premium_usd": None if e["price"] is None else round(e["price"] * e["lots"] * 100, 0),
            "clips": e["clips"], "fingerprint": f"{e['at']:%H:%M}|td{e['td']}|w{e['width']:.0f}", "ingested_at": now}

    for slug, ev in res["patterns"].items():
        for e in ev:
            add(slug, e, "seen")
    for r in res["rolls"]:
        e = res.get("events", {}).get((r["date"], r["key"]))
        if e is not None and (r["date"], r["key"]) not in by_key:
            add(r["slug"], e, "roll")
    return list(out.values())


def save_patterns(session: Session, res: dict[str, Any], names: dict[str, str], now: datetime) -> int:
    from trading_intel.memory.models_positions import FlowPlayer, FlowPlayerSighting
    from trading_intel.report_pages.repeat_card import describe

    rows = sighting_rows(res, now)
    skip = ("date", "player_slug", "ref")
    for i in range(0, len(rows), 500):
        st = _insert(session, FlowPlayerSighting).values(rows[i:i + 500])
        session.execute(st.on_conflict_do_update(index_elements=list(skip), set_={
            c: getattr(st.excluded, c) for c in rows[0] if c not in skip}))
    for slug, ev in res["patterns"].items():
        days = sorted({e["date"] for e in ev})
        st = _insert(session, FlowPlayer).values(
            slug=slug, name=names.get(slug), description=describe(slug, res)[:400],
            status="named" if slug in names else "repeat", first_seen=days[0], last_seen=days[-1],
            n_sightings=len(days), ingested_at=now)
        session.execute(st.on_conflict_do_update(index_elements=["slug"], set_={
            c: getattr(st.excluded, c) for c in ("description", "status", "first_seen", "last_seen", "n_sightings",
                                                 "ingested_at")}))
    session.commit()
    return len(rows)


# ---------------------------------------------------------------- 4. what is worth a message
def alerts(res: dict[str, Any], first_time: bool = True) -> list[dict[str, Any]]:
    """Specific and rare: new pattern / big roll / day 3x the usual / daily trader stopped. Newest session only, and
    only on its first run (a re-run must not send the same news twice)."""
    today, sessions = res["sessions"][-1], res["sessions"]
    out: list[dict[str, Any]] = [{"kind": "new", "slug": s} for s in res["new"]]
    if not first_time:
        return out
    out += [{"kind": "roll", **r} for r in res["rolls"] if r["date"] == today and r["lots"] >= ROLL_ALERT]
    for slug, ev in res["patterns"].items():
        if slug in res["new"]:
            continue
        lots: dict[date, int] = {}
        for e in ev:
            lots[e["date"]] = lots.get(e["date"], 0) + e["lots"]
        before = sorted(v for d, v in lots.items() if d < today)
        if len(before) >= RP.MIN_DAYS and lots.get(today, 0) >= SIZE_X * before[len(before) // 2]:
            out.append({"kind": "size", "slug": slug, "lots": lots[today], "usual": before[len(before) // 2]})
        last = max(lots)
        gone = len([s for s in sessions if s > last])
        upto = [s for s in sessions if s <= last]
        if gone == STOPPED and RP.cadence(sorted(lots), upto) == "daily":
            out.append({"kind": "stopped", "slug": slug, "last": last, "days": len(lots)})
    return out


def run(session: Session, days: int = 3, backfill: bool = False, post: bool = True, post_all: bool = False,
        out_dir: Path = OUT) -> dict[str, Any]:
    now, all_days = eastern_now(), tape_days(session)
    have = {_day(r[0]) for r in session.execute(text(
        "SELECT DISTINCT trade_date FROM pos_packages WHERE symbol = 'SPX' AND source = :s"), {"s": RE.SOURCE})}
    first_time = bool(all_days) and all_days[-1] not in have
    todo = [d for d in all_days if backfill or d not in have or d in set(all_days[-days:])]
    written = 0
    for d in todo:
        n = save_events(session, d, RE.day_events(load_tape(session, d), d), now)
        written += n
        log.info("repeat_patterns.day", day=str(d), rows=n)
    events = load_events(session)
    if len({e["date"] for e in events}) < RP.MIN_DAYS:
        log.info("repeat_patterns.too_few_days")
        return {"rows": written, "patterns": {}, "alerts": []}
    res = search(events, load_known(session))
    res["events"] = {(e["date"], e["key"]): e for e in events}
    res["names"] = load_names(session)
    sight = save_patterns(session, res, res["names"], now)
    res["alerts"] = alerts(res, first_time or post_all)
    c = res["check"]
    log.info("repeat_patterns.done", rows=written, sightings=sight, patterns=len(res["patterns"]), new=len(res["new"]),
             alerts=len(res["alerts"]), spread_real=c["spread"]["real"], spread_by_chance=c["spread"]["chance"],
             single_real=c["single"]["real"], single_by_chance=c["single"]["chance"])
    fresh = res["sessions"][-1] == max(all_days)
    if post_all or (post and res["alerts"] and fresh):
        from trading_intel.posts.deliver import send
        from trading_intel.report_pages.repeat_card import message, write_card

        res["sent"] = send("repeat_traders", message(res), write_card(res, out_dir))
    try:
        from trading_intel.scheduler import track

        track.report(rows_attempted=written + sight, rows_written=written + sight)
    except Exception:  # noqa: S110 - bookkeeping only
        pass
    res["rows"] = written
    return res


def rename(session: Session, slug: str, name: str) -> bool:
    n = session.execute(text("UPDATE flow_players SET name = :n, status = 'named' WHERE slug IN :s").bindparams(
        bindparam("s", expanding=True)), {"n": name[:80], "s": [slug]}).rowcount
    session.commit()
    return bool(n)


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="repeat_patterns")
    ap.add_argument("--days", type=int, default=3, help="sessions to read again (late prints)")
    ap.add_argument("--backfill", action="store_true", help=f"every session since {FIRST}")
    ap.add_argument("--no-post", action="store_true")
    ap.add_argument("--post-all", action="store_true", help="send the card even when nothing is new")
    ap.add_argument("--name", nargs=2, metavar=("SLUG", "NAME"), help="give a repeat trader a name")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        if a.name:
            ok = rename(s, *a.name)
            print("named" if ok else "FAILED: no such pattern", a.name[0], "->", a.name[1])
            return 0 if ok else 1
        res = run(s, a.days, a.backfill, not a.no_post, a.post_all)
    print(f"repeat_patterns: {res['rows']} rows, {len(res['patterns'])} patterns, {len(res['alerts'])} alerts, "
          f"card {'sent' if res.get('sent') else 'FAILED to send' if 'sent' in res else 'not needed'}")
    return 1 if res.get("sent") is False else 0


if __name__ == "__main__":
    sys.exit(main())
