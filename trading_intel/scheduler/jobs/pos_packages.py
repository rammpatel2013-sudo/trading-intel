"""pos_packages - created 2026-11-21. SPX spread packages per session -> pos_packages (owner table).

For each session D: reads the SPX/SPXW prints of D from ``tas_prints`` (only seconds that printed >= 2 contracts -
filtered in SQL; equal-size fills and 1:2-type ratio fills are told apart in packages.py), builds package events with trading_intel.positions.packages, and classifies each one with
the OI change D -> D+1 from the nightly optionsdata.ai files (reports/optionsdata/<YYYYMMDD>/SPX.csv.gz: the file
written on day X carries OI as of the previous close, so dOI for D = OI(file of the next session) - OI(file of D)).
Until the next session's file exists the action stays "unknown"; every run redoes the last ``--days`` sessions,
so D is settled the following evening. Upsert on (symbol, trade_date, pkg_key) - re-runnable.

2026-12-19 (Mithil "yes" - fly miss, doc claude/fly-miss-root-cause-20261219.md): a second step records WHOLE structures
(flies, condors, ratios, iron flies, straddle calendars ...) from every session of the day (overnight, pre, regular,
16:00-16:15, post) as extra pos_packages rows with source = 'structure', legs (JSON) and position_key, and writes a
flow_player_sightings row per position per day for the shapes the 2-leg rows cannot hold, so a repeat trader keeps
ONE slug (fingerprint of the position's first sighting). Record only: the book reads source 'convex_tape' rows only.

Run (NAS, chained in front of the existing DSM task "TI flow bank od" 17:25 - no new task):
    bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_job.sh pos_packages
    python -m trading_intel.scheduler.jobs.pos_packages [--days 5] [--backfill] [--date YYYY-MM-DD] [--structures-only]
"""

from __future__ import annotations

import argparse
import csv
import gzip
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import structlog
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from trading_intel.config import get_settings
from trading_intel.positions import packages as P
from trading_intel.positions import structures as S
from trading_intel.timeutils import eastern_now, eastern_today

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
OD_DIR = ROOT / "reports" / "optionsdata"
csv.field_size_limit(10_000_000)

FILL_SQL = """
WITH f AS (
  SELECT date_trunc('second', ts) AS s FROM tas_prints
   WHERE trade_date = :d AND root IN ('SPX', 'SPXW') AND (session IS NULL OR session = 'rth') AND size > 0
   GROUP BY 1 HAVING count(DISTINCT (root, expiry, strike, cp)) >= 2)
SELECT p.ts, p.root, p.expiry, p.strike, p.cp, p.side, p.price, p.size, p.quote_loc
  FROM tas_prints p JOIN f ON date_trunc('second', p.ts) = f.s
 WHERE p.trade_date = :d AND p.root IN ('SPX', 'SPXW') AND (p.session IS NULL OR p.session = 'rth')
"""


STRUCT_SQL = """
SELECT ts, root, expiry, strike, cp, price, size, spot, leg_group, bid, ask FROM tas_prints
 WHERE trade_date = :d AND root IN ('SPX', 'SPXW') AND leg_group IS NOT NULL AND size > 0
 ORDER BY ts, symbol, price, size
"""
QUOTE_SQL = """
SELECT ts, root, expiry, strike, cp, bid, ask, delta, spot FROM greeks_chain
 WHERE symbol = 'SPX' AND source = 'convex_min' AND ts >= :a AND ts < :b AND root IN ('SPX', 'SPXW')
   AND bid IS NOT NULL AND ask IS NOT NULL
"""
#: shapes the 2-leg pos_packages rows already hold (their sightings come from pos_book): not sighted again here
TWO_LEG = ("vertical",)
#: a NEW structure position is sighted when it is big: >= 1,000 lots or >= $2M net premium (x2 under 15 DTE).
#: Gross leg premium is not used - deep in-the-money legs make every long-dated calendar look huge (12/19 replay:
#: gross rules gave 119 repeat slugs in 7 sessions, net / lots rules 54, the Dec 31 fly kept on one slug).
STRUCT_LOTS, STRUCT_NET = 1000, 2_000_000


def load_struct_prints(session: Session, d: date) -> list[dict]:
    """Every SPX / SPXW print of session d that the vendor tied to a package (all sessions of the day)."""
    out = []
    for r in session.execute(text(STRUCT_SQL), {"d": d}):
        m = r._mapping
        if m["expiry"] is None or m["strike"] is None or m["cp"] not in ("C", "P") or m["price"] is None:
            continue
        exp = m["expiry"] if isinstance(m["expiry"], date) else date.fromisoformat(str(m["expiry"])[:10])
        out.append({"ts": P.to_et(m["ts"], d), "root": m["root"], "expiry": exp, "strike": float(m["strike"]),
                    "cp": m["cp"], "price": float(m["price"]), "size": int(m["size"]), "spot": m["spot"],
                    "leg_group": m["leg_group"], "bid": m["bid"], "ask": m["ask"]})
    return out


def load_quotes(session: Session, d: date) -> dict:
    """Convex quote snapshots of session d (full chain every 30 min, near-money 0DTE every minute)."""
    try:
        rows = session.execute(text(QUOTE_SQL), {"a": datetime.combine(d, datetime.min.time()),
                                                 "b": datetime.combine(d + timedelta(days=1), datetime.min.time())}).all()
    except Exception:
        session.rollback()
        return {}
    return S.quote_book(rows)


def structure_rows(d: date, structs: list[dict], now: datetime) -> list[dict]:
    """2026-12-19 fix: two packages with the same legs can start in the same millisecond (3-18 a day); the second
    gets '#2' on its key - one upsert batch may not touch the same key twice."""
    rows, seen = [], {}
    for st in structs:
        (r1, e1, k1, c1), (r2, e2, k2, _c2) = S.main_legs(st)
        cps = {k[3] for k in st["legs"]}
        key = S.pkg_key(st)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            key = f"{key}#{seen[key]}"
        rows.append({"symbol": "SPX", "trade_date": d, "pkg_key": key, "structure": S.SHORT[st["kind"]],
                     "cp": c1 if len(cps) == 1 else "X", "dear_root": r1, "dear_expiry": e1, "dear_strike": k1,
                     "cheap_root": r2, "cheap_expiry": e2, "cheap_strike": k2, "first_ts": st["t0"], "last_ts": st["t1"],
                     "lots": st["base"], "fills": st["prints"], "net": st["debit"], "side": st["side"],
                     "vote": st["z"] if st["z"] is not None else 0.0, "action": st["action"], "oi_score": st["oi_score"],
                     "roll_key": None, "source": "structure", "ingested_at": now, "legs": S.legs_json(st),
                     "position_key": st["position_key"]})
    return rows


def _ref(position_key: str) -> str:
    import hashlib

    return "S|" + hashlib.sha1(position_key.encode()).hexdigest()[:16]


def structure_sightings(session: Session | None, d: date, structs: list[dict], now: datetime) -> list[dict]:
    """One flow_player_sightings row per position per day (rule 8). A position seen before keeps its first slug and is
    sighted at any size (adds and closes); a new position is sighted when it is big (STRUCT_LOTS / STRUCT_NET). Named
    rules (0DTE Whale, JPM Collar ...) are not applied here: they were written for single legs and 2-leg spreads."""
    from trading_intel.positions import players as PL

    days: dict = {}
    for st in structs:
        if st["kind"] == "box" or st["kind"] in TWO_LEG:
            continue
        a = days.setdefault(st["position_key"], {"first": st, "lots": 0, "gross": 0.0, "z": 0.0, "zl": 0, "fills": 0,
                                                 "acts": set()})
        a["lots"] += st["base"]
        a["gross"] += st["gross"]
        a["fills"] += 1
        a["acts"].add(st["action"])
        if st["z"] is not None:
            a["z"] += st["z"] * st["base"]
            a["zl"] += st["base"]
    known: dict = {}
    if session is not None and days:
        refs = [_ref(k) for k in days]
        try:
            q = text("SELECT ref, player_slug, min(date) FROM flow_player_sightings WHERE ref IN :r AND date < :d "
                     "GROUP BY ref, player_slug").bindparams(bindparam("r", expanding=True))
            for ref, slug, first in session.execute(q, {"r": refs, "d": d}):
                if ref not in known or first < known[ref][1]:
                    known[ref] = (slug, first)
        except Exception:
            session.rollback()
    out = []
    for pk, a in days.items():
        st = dict(a["first"])
        zbar = a["z"] / a["zl"] if a["zl"] else None
        st["side"] = 0 if zbar is None else (1 if zbar > S.Z_CUT else (-1 if zbar < -S.Z_CUT else 0))
        st["base"], st["gross"] = a["lots"], a["gross"]
        ev = S.event(st, d)
        ref = _ref(pk)
        k = 1 if (ev["dte"] or 0) >= PL.AUTO_MIN_DTE else 2
        net = (st["debit"] or 0.0) * a["lots"] * 100
        big = a["lots"] >= STRUCT_LOTS * k or net >= STRUCT_NET * k
        slug = known.get(ref, (None,))[0] or ("auto-" + PL.fingerprint(ev) if big else None)
        if not slug:
            continue
        acts = a["acts"] - {"unknown"}
        out.append({"date": d, "player_slug": slug, "ref": ref, "structure": ev["structure"], "cp": ev["cp"],
                    "expiry": ev["expiry"], "strike": ev["strike"], "strike2": ev["strike2"], "dte": ev["dte"],
                    "otm_pct": ev["otm"], "lots": float(a["lots"]), "side": st["side"],
                    "action": acts.pop() if len(acts) == 1 else "unknown", "premium_usd": round(a["gross"], 2),
                    "clips": a["fills"], "fingerprint": PL.fingerprint(ev), "ingested_at": now})
    return out


def save_sightings(session: Session, rows: list[dict]) -> int:
    from trading_intel.memory.models_positions import FlowPlayerSighting

    if not rows:
        return 0
    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    keep = ("structure", "cp", "expiry", "strike", "strike2", "dte", "otm_pct", "lots", "side", "action", "premium_usd",
            "clips", "fingerprint", "ingested_at")
    stmt = insert(FlowPlayerSighting).values(rows)
    stmt = stmt.on_conflict_do_update(index_elements=["date", "player_slug", "ref"],
                                      set_={k: getattr(stmt.excluded, k) for k in keep})
    session.execute(stmt)
    session.commit()
    return len(rows)


def run_structures(session: Session, d: date, doi: dict, now: datetime) -> dict:
    structs = S.build(load_struct_prints(session, d), load_quotes(session, d), doi)
    n = save(session, structure_rows(d, structs, now))
    sight = structure_sightings(session, d, structs, now)
    ns = save_sightings(session, sight)
    kinds: dict = {}
    for st in structs:
        kinds[st["kind"]] = kinds.get(st["kind"], 0) + 1
    log.info("pos_packages.structures", day=str(d), rows=n, sightings=ns, **kinds)
    return {"structures": n, "sightings": ns}


def load_prints(session: Session, d: date) -> list[dict]:
    out = []
    for r in session.execute(text(FILL_SQL), {"d": d}):
        m = r._mapping
        if m["expiry"] is None or m["strike"] is None or m["cp"] not in ("C", "P"):
            continue
        out.append({"ts": P.to_et(m["ts"], d), "root": m["root"], "expiry": m["expiry"], "strike": float(m["strike"]),
                    "cp": m["cp"], "side": m["side"], "price": m["price"], "size": m["size"], "quote_loc": m["quote_loc"]})
    return out


def od_oi(path: Path) -> dict | None:
    """{(root, expiry, strike, cp): open_interest} from one optionsdata SPX file; None when the file is missing.
    Kept only for the tests of the file format - since 2026-12-12 the job reads the database (``oi_change``)."""
    if not path.is_file():
        return None
    ct, oi = {}, {}
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            rec = r.get("record")
            if rec == "contract":
                try:
                    ct[r["iid"]] = (r["root"], date.fromisoformat(r["expiration"]), float(r["strike"]), r["right"][:1].upper())
                except (KeyError, ValueError):
                    continue
            elif rec == "oi" and r.get("open_interest"):
                oi[r["iid"]] = float(r["open_interest"])
    return {ct[i]: v for i, v in oi.items() if i in ct}


def oi_change(d: date, nxt: date | None, base: Path = OD_DIR, session: Session | None = None) -> dict:
    """dOI for trading on d; empty when either day is missing (actions then stay unknown).
    2026-12-12 (decision 4, one loader per vendor): read from oi_chain_eod 'od_full%' rows written by
    od_chain_load; the vendor files are read only when no session is given (old callers / tests)."""
    if nxt is None:
        return {}
    if session is not None:
        from trading_intel.scheduler.jobs.od_chain_load import od_oi as db_oi

        a, b = db_oi(session, d), db_oi(session, nxt)
    else:
        a, b = od_oi(base / f"{d:%Y%m%d}" / "SPX.csv.gz"), od_oi(base / f"{nxt:%Y%m%d}" / "SPX.csv.gz")
    if a is None or b is None:
        return {}
    return {k: b.get(k, 0.0) - a.get(k, 0.0) for k in set(a) | set(b)}


def rows_for_day(d: date, prints: list[dict], doi: dict, now: datetime) -> list[dict]:
    rows = []
    for r in P.classify(P.events_for_day(prints), doi):
        e = r["ev"]
        (r1, e1, k1, c1), (r2, e2, k2, _c2) = e.legs
        rows.append({"symbol": "SPX", "trade_date": d, "pkg_key": e.key, "structure": e.structure, "cp": c1,
                     "dear_root": r1, "dear_expiry": e1, "dear_strike": k1, "cheap_root": r2, "cheap_expiry": e2,
                     "cheap_strike": k2, "first_ts": e.first_ts, "last_ts": e.last_ts, "lots": e.size, "fills": e.fills,
                     "net": e.net, "side": e.side, "vote": round(e.vote, 1), "action": r["action"],
                     "oi_score": r["oi_score"], "roll_key": r["roll_key"], "source": "convex_tape", "ingested_at": now})
    return rows


def save(session: Session, rows: list[dict], chunk: int = 1000) -> int:
    from trading_intel.memory.models_positions import PosPackage

    if not rows:
        return 0
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    keep = ["action", "oi_score", "roll_key", "last_ts", "lots", "fills", "net", "side", "vote", "ingested_at"]
    if "legs" in rows[0]:
        keep += ["legs", "position_key", "structure"]
    for i in range(0, len(rows), chunk):
        stmt = insert(PosPackage).values(rows[i:i + chunk])
        stmt = stmt.on_conflict_do_update(index_elements=["symbol", "trade_date", "pkg_key"],
                                          set_={k: getattr(stmt.excluded, k) for k in keep})
        session.execute(stmt)
    session.commit()
    return len(rows)


def sessions(session: Session, since: date) -> list[date]:
    q = text("SELECT DISTINCT trade_date FROM tas_prints WHERE root = 'SPXW' AND trade_date >= :s ORDER BY 1")
    return [r[0] for r in session.execute(q, {"s": since})]


def run(session: Session, days: int = 5, backfill: bool = False, only: date | None = None, base: Path = OD_DIR,
        structures: bool = True, structures_only: bool = False) -> dict:
    today = eastern_today()
    all_days = sessions(session, date(2026, 11, 5) if backfill else today - timedelta(days=days * 2 + 7))
    todo = [only] if only else (all_days if backfill else all_days[-days:])
    now = eastern_now()
    out = {}
    for d in todo:
        later = [x for x in all_days if x > d]
        doi = oi_change(d, later[0] if later else None, base, session=session if base == OD_DIR else None)
        n = known = 0
        if not structures_only:
            rows = rows_for_day(d, load_prints(session, d), doi, now)
            n = save(session, rows)
            known = sum(1 for r in rows if r["action"] != "unknown")
        out[str(d)] = {"packages": n, "classified": known, "oi": bool(doi)}
        log.info("pos_packages.day", day=str(d), packages=n, classified=known, oi=bool(doi))
        if structures or structures_only:
            try:
                out[str(d)].update(run_structures(session, d, doi, now))
            except Exception as exc:  # the 2-leg rows above are already saved; never lose them to this step
                session.rollback()
                log.warning("pos_packages.structures_failed", day=str(d), error=str(exc)[:300])
    if (structures or structures_only) and out:
        try:
            from trading_intel.scheduler.jobs.pos_book import refresh_players

            refresh_players(session)
        except Exception as exc:  # noqa: BLE001 - counts refresh again at the next pos_book run
            session.rollback()
            log.warning("pos_packages.refresh_players_failed", error=str(exc)[:300])
    try:
        from trading_intel.scheduler import track

        n_all = sum(v["packages"] + v.get("structures", 0) for v in out.values())
        track.report(rows_attempted=n_all, rows_written=n_all)
    except Exception:  # noqa: S110 - bookkeeping only
        pass
    return out


def main(argv: list[str] | None = None) -> int:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="pos_packages")
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--backfill", action="store_true", help="every SPX session in tas_prints since 2026-11-05")
    ap.add_argument("--date")
    ap.add_argument("--dir", default=str(OD_DIR))
    ap.add_argument("--structures-only", action="store_true", help="only the whole-structure step (backfill it)")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        res = run(s, a.days, a.backfill, date.fromisoformat(a.date) if a.date else None, Path(a.dir),
                  structures_only=a.structures_only)
    for k, v in res.items():
        print(k, v)
    if not (a.date or a.backfill or a.structures_only):       # the nightly run only
        try:                                                  # 2026-12-22: repeat traders, same tape, same task
            from trading_intel.scheduler.jobs import repeat_patterns

            with make_session_factory(get_settings())() as s:
                repeat_patterns.run(s)
        except Exception as exc:  # noqa: BLE001 - the packages above are saved; data_watch reports the gap
            log.warning("pos_packages.repeat_patterns_failed", error=str(exc)[:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())
