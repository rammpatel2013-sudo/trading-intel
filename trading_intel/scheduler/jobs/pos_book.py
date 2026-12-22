"""pos_book - created 2026-11-22. OI-anchored SPX customer position book + named repeat traders.

For each session T whose next-session 08:35 book exists: size = OI change (book of next session - book of T),
side = tape of T (single legs, quote-weighted) + pos_packages legs, IV fallback; position re-anchored to OI
(trading_intel/positions/book.py). Writes pos_book_daily (one row per contract), then finds the session's big
events (packages, single-leg builds, big 0DTE prints), names them with trading_intel/positions/players.py and
writes flow_player_sightings + flow_players. Sends one plain Telegram card for the newest session: the lines
dealers are shortest gamma on, their share, who holds them, and how sure we are.

Runs in the MORNING (the OI made by yesterday's session lands in the 08:35 book): chained after index_walls_am in
its existing 08:xx DSM task - no new task. Upsert on natural keys, re-runnable.
    python -m trading_intel.scheduler.jobs.pos_book [--days 3] [--backfill] [--no-telegram]
    python -m trading_intel.scheduler.jobs.pos_book --name auto-P-sing-b-d60-o-7-wna "Name I give it"
"""

from __future__ import annotations

import argparse
import itertools
import sys
from datetime import date, timedelta

import structlog
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.config import get_settings
from trading_intel.positions import book as B
from trading_intel.positions import book_data as D
from trading_intel.positions import book_events as E
from trading_intel.positions import players as PL
from trading_intel.positions import vs_reads as V
from trading_intel.positions.book_card import card
from trading_intel.timeutils import eastern_now, eastern_today

log = structlog.get_logger(__name__)
FIRST_BOOK = date(2026, 8, 1)
STICKY_VETO = 0.3  # the tape must lean at least this hard AGAINST a named builder to keep its own read
PRE_SESSIONS = 10
# 2026-12-08: the IV-change side guess is OFF. Full replays from Aug (read-only, scored on the VolSignals labels + their
# daily totals) showed it carried no skill - labels 18/27 with or without it - but it swung the whole book with the
# reference strike (12/03 total -1.6 / -7.2 / -4.3 $bn for three equally defensible references; VS -1.45). The book now
# signs only what was measured (tape, packages, named players, open/close); the rest stays unsigned (lower confidence).
# iv_lean is still computed and stored as a diagnostic.
USE_IV_LEAN = False  # backfill: a named builder's line is signed on its side this many sessions before it was first named


def sticky_side(slug: str | None) -> int:
    """+1 / -1 for a named SINGLE-LEG builder of longer-dated lines (Year-End Put Whale), else 0. Short-dated single-leg
    sellers (1-Week Put Seller) are left out: their lines roll off within days and every new strike is a new trade."""
    r = PL.RULE_BY_SLUG.get(slug or "")
    if r is None or r.side is None or tuple(r.structure) != ("single",) or not r.dte or r.dte[0] < 15:
        return 0
    return int(r.side)


def _upsert(session: Session, model, rows: list[dict], keys: list[str], chunk: int = 2000) -> int:
    if not rows:
        return 0
    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    upd = [c for c in rows[0] if c not in keys]
    for i in range(0, len(rows), chunk):
        stmt = insert(model).values(rows[i : i + chunk])
        stmt = stmt.on_conflict_do_update(
            index_elements=keys, set_={c: getattr(stmt.excluded, c) for c in upd}
        )
        session.execute(stmt)
    session.commit()
    return len(rows)


def compute_session(
    t: date,
    book_t: dict,
    book_n: dict,
    tape: dict,
    pkgs: list[dict],
    state: dict,
    spot: float | None,
    override: dict | None = None,
    sticky: dict | None = None,
    atm_spot: float | None = None,
) -> list[dict]:
    """Rows of pos_book_daily for session t (pure: no DB). ``state`` = {contract: last stored row dict};
    ``override`` = {contract: lean} from a named player's known side (weight 1);
    ``sticky`` = {contract: side} - a named single-leg builder already holds this line (2026-12-07, X-harvest 1.3):
    any OI rise on it is signed on the player's side unless the tape clearly says the opposite."""
    override = override or {}
    sticky = dict(sticky or {})
    for key, prev in state.items():
        side = sticky_side(prev.get("player_slug"))
        if side and key not in sticky:
            sticky[key] = side
    # 2026-12-07 (fix of the fix): the IV-lean reference strike stays where it was before 1.1 (``atm_spot`` = the old
    # spot rule). Moving it to the session close re-signed thousands of tape-less contracts at once (12/03 total
    # -1.6 -> -7.2 $bn vs VolSignals -1.45). Gamma and the row's spot keep the session close.
    ref = atm_spot if atm_spot else spot
    atm_t, atm_n = D.atm_iv(book_t, ref), D.atm_iv(book_n, ref)
    legs = D.package_legs(pkgs)
    rows = []
    for key in set(book_n) | set(state):
        root, exp, k, cp = key
        if exp <= t:
            continue
        nxt = book_n.get(key)
        prev = state.get(key)
        if nxt is None:  # strike left the pulled window: carry unchanged
            if prev is None:
                continue
            oi_after, gamma = float(prev["oi"] or 0), prev.get("gamma")
        else:
            oi_after, gamma = nxt["oi"], nxt["gamma"]
            g_bs = B.bs_gamma(spot, k, nxt.get("iv"), V.t_years(exp, t, root))
            if g_bs is not None:  # 2026-12-07: gamma at session t's close, not the next morning's vendor number
                gamma = g_bs
        cur = book_t.get(key)
        oi_before = cur["oi"] if cur else (float(prev["oi"]) if prev else None)
        line = (
            None
            if prev is None
            else B.Line(
                pos=float(prev["cust_pos"] or 0),
                known=float(prev["known"] or 0),
                oi=float(prev["oi"] or 0),
                seed_oi=float(prev["seed_oi"] or 0),
            )
        )
        tp = tape.get(key, {})
        pk = legs.get(key, [0.0, 0.0])
        buy, sell = tp.get("buy", 0.0) + pk[0], tp.get("sell", 0.0) + pk[1]
        d_iv = (
            None
            if not (cur and nxt and cur.get("iv") is not None and nxt.get("iv") is not None)
            else nxt["iv"] - cur["iv"]
        )
        d_atm = (
            None
            if (root, exp) not in atm_t or (root, exp) not in atm_n
            else atm_n[(root, exp)] - atm_t[(root, exp)]
        )
        ivl = B.iv_lean(d_iv, d_atm)
        d_oi = oi_after - (oi_before if oi_before is not None else 0.0)
        lean, w = (
            B.session_lean(buy, sell, d_oi, ivl if USE_IV_LEAN else 0.0) if (nxt is not None) else (0.0, 0.0)
        )
        # event detection (who is trading) still uses the IV read: a 60k-lot build the tape missed is found and named;
        # only a NAMED player's known side then signs the book (override pass), never the IV guess itself
        lean_detect = B.session_lean(buy, sell, d_oi, ivl)[0] if nxt is not None else 0.0
        if key in override and nxt is not None:
            lean, w = override[key], 1.0
        elif key in sticky and nxt is not None and d_oi > 0 and B.tape_lean(buy, sell) * sticky[key] > -STICKY_VETO:
            lean, w = float(sticky[key]), 1.0
        net = (buy - sell) if (nxt is not None and key not in override and key not in sticky) else None
        new = B.step(line, oi_before, oi_after, lean, w, net)
        if new.oi <= 0 and new.pos == 0:
            continue
        rows.append(
            {
                "key": key,
                "date": t,
                "symbol": "SPX",
                "root": root,
                "expiry": exp,
                "strike": k,
                "cp": cp,
                "oi": new.oi,
                "d_oi": d_oi,
                "tape_buy": round(tp.get("buy", 0.0), 1),
                "tape_sell": round(tp.get("sell", 0.0), 1),
                "pkg_buy": pk[0],
                "pkg_sell": pk[1],
                "iv_lean": ivl,
                "lean": round(lean, 4),
                "lean_detect": round(lean_detect, 4),
                "cust_pos": round(new.pos, 1),
                "known": round(new.known, 1),
                "seed_oi": round(new.seed_oi, 1),
                "confidence": B.confidence(new),
                "gamma": gamma,
                "spot": spot,
                "mm_gamma_usd_1pct": B.gamma_usd_1pct(-new.pos, gamma, spot),
                "naive_mm_gamma_usd_1pct": B.gamma_usd_1pct(
                    new.oi if cp == "C" else -new.oi, gamma, spot
                ),
                "player_slug": prev.get("player_slug") if prev else None,
            }
        )
    return rows


def find_players(
    t: date, rows: list[dict], tape: dict, pkgs: list[dict], prints: list[dict], spot: float | None
) -> list[dict]:
    """Sightings for session t; also tags ``rows`` (player_slug) for every leg a player touched."""
    legs = D.package_legs(pkgs)
    by_key = {r["key"]: r for r in rows}
    lines = E.pair_lines(
        E.line_events(t, rows, tape, spot, legs),
        {k: r.get("lean_detect", r["lean"]) for k, r in by_key.items()},
    )
    evs = E.package_events(t, pkgs, spot) + E.label_actions(lines) + E.print_events(t, prints, spot)
    out, now = [], eastern_now()
    for ev in evs:
        slug = PL.classify(ev)
        if not slug:
            continue
        ev["_slug"] = slug
        for leg in ev["legs"]:
            if leg in by_key:
                by_key[leg]["player_slug"] = slug
        out.append(
            {
                "date": t,
                "player_slug": slug,
                "ref": ev["ref"][:120],
                "structure": ev["structure"],
                "cp": ev["cp"],
                "expiry": ev["expiry"],
                "strike": ev["strike"],
                "strike2": ev["strike2"],
                "dte": ev["dte"],
                "otm_pct": ev["otm"],
                "lots": ev["lots"],
                "side": ev["side"],
                "action": ev["action"],
                "premium_usd": ev["premium"],
                "clips": ev["clips"],
                "fingerprint": PL.fingerprint(ev),
                "ingested_at": now,
                "_override": _override(slug, ev),
                "_legs": list(ev["legs"]),
            }
        )
    return out


def _override(slug: str, ev: dict) -> dict:
    rule = PL.RULE_BY_SLUG.get(slug)
    if rule is None:
        return {}
    if ev.get("structure") == "single":  # named single-leg player: always its known side, full weight
        return PL.leg_leans(slug, ev)
    return {} if ev.get("side") == rule.side else PL.leg_leans(slug, ev)


def session_book(
    t: date,
    book_t: dict,
    book_n: dict,
    tape: dict,
    pkgs: list[dict],
    prints: list[dict],
    state: dict,
    spot: float | None,
    sticky: dict | None = None,
    atm_spot: float | None = None,
) -> tuple[list[dict], list[dict]]:
    """compute_session + find_players; when a named spread trader's known side disagrees with what the legs showed,
    recompute those legs with the trader's side (one extra pass) and re-tag."""
    rows = compute_session(t, book_t, book_n, tape, pkgs, state, spot, None, sticky, atm_spot)
    sight = find_players(t, rows, tape, pkgs, prints, spot)
    override = spread_consistency(rows, sight)
    override.update({k: v for s in sight for k, v in s.get("_override", {}).items()})
    if override:
        rows = compute_session(t, book_t, book_n, tape, pkgs, state, spot, override, sticky, atm_spot)
        sight = find_players(t, rows, tape, pkgs, prints, spot)
        for s_ in sight:  # the corrected side is the trader's
            if PL.leg_leans(s_["player_slug"], {"structure": s_["structure"], "legs": [1, 2]}):
                s_["side"] = PL.RULE_BY_SLUG[s_["player_slug"]].side
    for s_ in sight:
        s_.pop("_override", None)
        s_.pop("_legs", None)
    return rows, sight


def spread_consistency(rows: list[dict], sight: list[dict]) -> dict:
    """2026-12-08: the two legs of one spread cannot both be bought (or both sold). Replays from Aug showed the tape's
    per-leg tags often do exactly that on package legs (11/24 Jan 8 iron condor: both put legs 'bought' 5.4k, both
    call legs 'sold' 5k -> 7,150P and 7,200C signed the wrong way). For every spread event seen this session whose legs
    carry the SAME sign: if the spread's side is known, the dear leg gets the side and the cheap leg the opposite (half
    weight lean); if not, both legs stay unsigned for this session. Returns {contract: lean} overrides."""
    lean = {r["key"]: r["lean"] for r in rows}
    out: dict = {}
    for s_ in sight:
        legs = s_.get("_legs") or []
        if s_.get("structure") not in ("vertical",) or len(legs) != 2:
            continue
        a, b = (lean.get(legs[0]) or 0.0), (lean.get(legs[1]) or 0.0)
        if a * b <= 0:  # opposite signs (or one unknown): consistent, leave it
            continue
        side = int(s_.get("side") or 0)
        out[legs[0]], out[legs[1]] = (0.5 * side, -0.5 * side) if side else (0.0, 0.0)
    return out


def _d(v) -> date | None:
    return v if (v is None or isinstance(v, date)) else date.fromisoformat(str(v)[:10])


def refresh_players(session: Session) -> None:
    """flow_players = seeds + every slug ever sighted; counts / first / last seen from the sightings table.
    Names Mithil gave are never overwritten. 'habit-' slugs belong to the repeat_patterns job (2026-12-22)."""
    from trading_intel.memory.models_positions import FlowPlayer

    have = {
        r[0]: (r[1], r[2])
        for r in session.execute(
            text("SELECT slug, name, status FROM flow_players WHERE slug NOT LIKE 'habit-%'")
        )
    }
    stats = {
        r[0]: r[1:]
        for r in session.execute(
            text(
                "SELECT player_slug, count(*), min(date), max(date) FROM flow_player_sightings "
                "WHERE player_slug NOT LIKE 'habit-%' GROUP BY player_slug"
            )
        )
    }
    now, rows = eastern_now(), []
    for slug in set(PL.SEED_PLAYERS) | set(stats):
        n, first, last = stats.get(slug, (0, None, None))
        first, last = _d(first), _d(last)
        name, desc = PL.SEED_PLAYERS.get(slug, (None, None))
        old_name, old_status = have.get(slug, (None, None))
        named = bool(old_name) and (slug in PL.SEED_PLAYERS or old_status == "named")
        rows.append(
            {
                "slug": slug,
                "name": old_name or name,
                "description": desc,
                "status": PL.player_status(slug, int(n), named),
                "first_seen": first,
                "last_seen": last,
                "n_sightings": int(n),
                "ingested_at": now,
            }
        )
    if session.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    for r in rows:
        stmt = insert(FlowPlayer).values(r)
        upd = {
            c: getattr(stmt.excluded, c)
            for c in ("status", "first_seen", "last_seen", "n_sightings", "ingested_at")
        }
        if r["description"]:
            upd["description"] = stmt.excluded.description
        if r["name"] and not have.get(r["slug"], (None,))[0]:
            upd["name"] = stmt.excluded.name
        session.execute(stmt.on_conflict_do_update(index_elements=["slug"], set_=upd))
    session.commit()


def name_player(session: Session, slug: str, name: str) -> None:
    session.execute(
        text("UPDATE flow_players SET name = :n, status = 'named' WHERE slug = :s"),
        {"n": name, "s": slug},
    )
    session.commit()


def pre_windows(sightings: list[dict], dates: list[date], n: int = PRE_SESSIONS) -> dict[date, dict]:
    """{session: {contract: side}} for the ``n`` sessions before each named single-leg builder's FIRST sighting on a
    contract (2026-12-07, X-harvest 1.3). The Year-End Put Whale built the Dec 31 7,250P from Oct 2 in 200-350 lot clips;
    the rule only fires on a big day, so the earlier build days were left to a ~10%-sampled tape (10k of ~28k signed)."""
    first: dict[tuple, tuple[date, int]] = {}
    for s_ in sightings:
        side = sticky_side(s_.get("player_slug"))
        if not side or s_.get("structure") != "single":
            continue
        key = ("SPX" if _is_am(s_) else "SPXW", s_["expiry"], float(s_["strike"]), s_["cp"])
        if key not in first or s_["date"] < first[key][0]:
            first[key] = (s_["date"], side)
    out: dict[date, dict] = {}
    for key, (d0, side) in first.items():
        before = [d for d in dates if d < d0][-n:]
        for d in before + [d0]:
            out.setdefault(d, {})[key] = side
    return out


def _is_am(s_: dict) -> bool:
    ref = str(s_.get("ref") or "")
    return ref.startswith("SPX|")


def run(session: Session, days: int = 3, backfill: bool = False, telegram: bool = True) -> dict:
    out, sight_all = _run_pass(session, days, backfill, telegram=not backfill and telegram)
    if backfill:  # second pass: sign the named builders' early build days, then send the card once
        dates = D.book_dates(session, FIRST_BOOK)
        pre = pre_windows(sight_all, dates)
        if pre:
            log.info("pos_book.pre_windows", contracts=len({k for v in pre.values() for k in v}))
            out, _ = _run_pass(session, days, backfill, telegram=telegram, pre=pre)
        elif telegram:
            out, _ = _run_pass(session, 1, False, telegram=True)
    return out


def _run_pass(
    session: Session, days: int, backfill: bool, telegram: bool, pre: dict | None = None
) -> tuple[dict, list[dict]]:
    from trading_intel.memory.models_positions import FlowPlayerSighting, PosBookDaily

    dates = D.book_dates(
        session, FIRST_BOOK if backfill else eastern_today() - timedelta(days=days * 2 + 10)
    )
    pairs = list(itertools.pairwise(dates))  # (session T, next book date)
    if not backfill:
        pairs = pairs[-days:]
    out, state, last_rows, last_sight, last_t, sight_all = {}, None, [], [], None, []
    for t, n in pairs:
        if state is None or not backfill:
            _, state = D.load_state(session, t)
        spot = D.close_on(session, t)  # 2026-12-07 (1.1): session t's own close, never a later session's spot
        atm_spot = D.spot_on(session, n) or D.spot_on(session, t)  # IV-lean reference only (pre-1.1 rule)
        book_t, book_n = D.load_book(session, t), D.load_book(session, n)
        tape, pkgs = D.load_tape(session, t), D.load_packages(session, t)
        rows, sight = session_book(
            t,
            book_t,
            book_n,
            tape,
            pkgs,
            D.big_0dte_prints(session, t),
            state,
            spot,
            (pre or {}).get(t),
            atm_spot,
        )
        sight_all.extend(sight)
        now = eastern_now()
        db_rows = [
            {k: v for k, v in r.items() if k not in ("key", "lean_detect")} | {"ingested_at": now} for r in rows
        ]
        _upsert(
            session, PosBookDaily, db_rows, ["date", "symbol", "root", "expiry", "strike", "cp"]
        )
        _upsert(session, FlowPlayerSighting, sight, ["date", "player_slug", "ref"])
        state = {r["key"]: r for r in rows}
        out[str(t)] = {
            "lines": len(rows),
            "sightings": len(sight),
            "tape": len(tape),
            "packages": len(pkgs),
        }
        log.info("pos_book.session", day=str(t), **out[str(t)])
        last_rows, last_sight, last_t = rows, sight, t
    refresh_players(session)
    if telegram and last_t is not None:
        _send(session, last_t, last_rows, last_sight)
    try:
        from trading_intel.scheduler import track

        n_rows = sum(v["lines"] for v in out.values())
        track.report(rows_attempted=n_rows, rows_written=n_rows)
    except Exception:  # noqa: S110 - bookkeeping only
        pass
    return out, sight_all


def _send(session: Session, t: date, rows: list[dict], sight: list[dict]) -> None:
    from trading_intel.clients.telegram import TelegramClient

    players = list(
        session.execute(
            text("SELECT slug, name, status FROM flow_players WHERE slug NOT LIKE 'habit-%'")
        )
    )
    names = {r[0]: r[1] for r in players}
    unnamed = [r[0] for r in players if r[2] == "unnamed"]
    cov = session.execute(
        text(
            "SELECT coverage_pct, vs_median_pct, status, empty_rth_slots, prints FROM tape_coverage_daily "
            "WHERE date = :d AND root = 'SPX*'"
        ),
        {"d": t},
    ).first()
    TelegramClient(get_settings()).send_message(
        card(t, rows, sight, names, unnamed, coverage_text(cov))
    )


def coverage_text(cov) -> str | None:
    """One line on how much of that session's tape we caught; works before any % exists (first weeks)."""
    if not cov:
        return None
    pct = cov[0] if cov[0] is not None else cov[1]
    size = f"{pct:.0f}% of normal" if pct is not None else f"{(cov[4] or 0):,} prints"
    return f"Tape captured: {size} ({cov[2]})" + (f" · empty: {cov[3]}" if cov[3] else "")


def main(argv: list[str] | None = None) -> int:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="pos_book")
    ap.add_argument("--days", type=int, default=3, help="redo the newest N sessions (default 3)")
    ap.add_argument(
        "--backfill", action="store_true", help="rebuild every session since 2026-08-01, in order"
    )
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--name", nargs=2, metavar=("SLUG", "NAME"), help="give a repeat trader a name")
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        if a.name:
            name_player(s, a.name[0], a.name[1])
            print("named", a.name[0], "->", a.name[1])
            return 0
        res = run(s, a.days, a.backfill, telegram=not a.no_telegram)
    for k, v in res.items():
        print(k, v)
    return 0


if __name__ == "__main__":
    sys.exit(main())
