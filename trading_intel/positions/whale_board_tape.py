"""whale_board_tape.py - created 2026-12-11. Whales tab for SPY / QQQ / NDX / ETFs: repeat flow found from the tape itself.

Mithil 12/11 00:12 "Add es spy qqq nq n etf" + 00:15 "Yes" (SPY, QQQ, NDX and the recorded ETFs now; ES / NQ options after
the Schwab probe - no data for them today). SPX keeps the position book (whale_board_data.build_history); every other
family has no book, so each past session's tape (tas_prints, from 2026-09-22) is turned into big packages / lines with the
same finder (whale_board.find_packages) and those become the sightings for the repeat lists. Big lines also get:
    convex - Convex day buy / sell volume (oi_chain_eod cvx_full, SPY / QQQ)
    OI     - next-session open interest change (SPY / QQQ convex_am, ETFs convex_eod; NDX has no chain -> pending)
    manual - data/whale_overrides.json, key "<FAMILY>|date|expiry|cp|dear|cheap"
Cached by day inside data/whale_board_hist.json; the last REDO_LAST sessions are rebuilt each day (their OI / Convex
rows land the next session). Read-only on the DB, display only.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

from trading_intel.positions import whale_board as W
from trading_intel.positions import whale_board_pk as P
from trading_intel.positions.whale_board_load import chain_rows, last_spots, line_key, tape_prints

TAPE_SESSIONS = 60          # past sessions read (the tape starts 2026-09-22)
REDO_LAST = 3               # newest cached sessions rebuilt each day (next-day OI / Convex land later)


def others() -> dict[str, dict]:
    return {f: c for f, c in P.FAMILIES.items() if f != "SPX"}


def is_big(x: dict, cfg: dict) -> bool:
    p, n = cfg["big"]
    return (x.get("premium_usd") or 0) >= p or P.size_of(cfg, float(x.get("lots") or 0), x.get("spot")) >= n


def enrich(s, rows: list[dict], d: date, nxt: date, fams: dict[str, dict], over: dict) -> None:
    """Big rows of day d: Convex vote, next-session OI change, IVs, manual side. Every row: cost in points."""
    by_fam: dict[str, list[dict]] = {}
    for r in rows:
        r["cost_pts"] = r.get("avg_pts")
        if is_big(r, fams[r["fam"]]):
            r["big"] = True
            by_fam.setdefault(r["fam"], []).append(r)
    for f, rs in by_fam.items():
        cfg = fams[f]
        legs = {(date.fromisoformat(r["expiry"]), k, r["cp"]) for r in rs for k in (r["dear"], r["cheap"]) if k is not None}
        ch = chain_rows(s, d, nxt, legs, cfg["chain"], cfg["oi_src"], cfg["cvx_src"]) if cfg["chain"] else {}
        for r in rs:
            e, cp, dear, cheap = date.fromisoformat(r["expiry"]), r["cp"], r["dear"], r["cheap"]
            single = cheap is None
            cd = ch.get((d, e, dear, cp)) or {}
            cc = {} if single else ch.get((d, e, cheap, cp)) or {}
            v = dict(r["votes"])
            if cd.get("cvx"):
                v["convex"] = W.package_vote(cd["vb"] - cd["vs"], (cc.get("vb", 0) - cc.get("vs", 0)) if cc else 0.0,
                                             single)
            m = over.get(f"{f}|{line_key(d, e, cp, dear, cheap)}")
            if m:
                v["manual"] = m
            r["votes"], r["conf"] = v, W.confidence(v)
            a = (ch.get((nxt, e, dear, cp)) or {}).get("oi")
            b = cd.get("oi")
            if a and b is not None:
                dd = a - b
                lots = float(r["lots"] or 0)
                r["oi"] = {"word": "opened" if dd > 0.3 * lots else "closed" if dd < -0.3 * lots else "mixed", "d": dd}
            else:
                r["oi"] = {"word": "pending" if cfg["chain"] else "no chain", "d": None}
            r["ivs"] = {f"{dear:g}": cd.get("iv"), "" if single else f"{cheap:g}": cc.get("iv")}


def now_values(s, today: date, tape: dict[str, list[dict]], fams: dict[str, dict]) -> dict[str, dict]:
    """Latest IV + OI of every open big line's legs: {'SPY|2027-01-16|P|600': {iv, oi, day}}."""
    legs: dict[str, set] = {}
    for rows in tape.values():
        for r in rows:
            if r.get("big") and r["expiry"] >= today.isoformat() and fams[r["fam"]]["chain"]:
                for k in (r["dear"], r["cheap"]):
                    if k is not None:
                        legs.setdefault(r["fam"], set()).add((date.fromisoformat(r["expiry"]), k, r["cp"]))
    out: dict[str, dict] = {}
    for f, lg in legs.items():
        cfg = fams[f]
        for (d, e, k, cp), r in sorted(chain_rows(s, today - timedelta(days=7), today, lg, cfg["chain"], cfg["oi_src"],
                                                  cfg["cvx_src"]).items()):
            if r.get("oi") or r.get("iv"):
                out[f"{f}|{e.isoformat()}|{cp}|{k:g}"] = {"iv": r.get("iv"), "oi": r.get("oi"), "day": d.isoformat()}
    return out


def tape_history(s, today: date, sess: list[date], prev: dict | None, over: dict, log: Callable = print) -> dict:
    """{'tape': {day: [rows]}, 'now_x': {...}, 'spots': {family: price}} for every non-SPX family."""
    fams = others()
    days = [d for d in sess if d < today][-TAPE_SESSIONS:]
    old = (prev or {}).get("tape") or {}
    redo_from = days[-REDO_LAST] if len(days) >= REDO_LAST else (days[0] if days else today)
    tape: dict[str, list[dict]] = {}
    built = 0
    for i, d in enumerate(days):
        k = d.isoformat()
        if k in old and d < redo_from:
            tape[k] = old[k]
            continue
        rows: list[dict] = []
        for f, ps in tape_prints(s, d, fams).items():
            rows += P.find_packages(ps, d, fams[f], f)
        nxt = days[i + 1] if i + 1 < len(days) else next((z for z in sess if z > d), d + timedelta(days=1))
        enrich(s, rows, d, nxt, fams, over)
        for r in rows:
            r.pop("clips", None)
        tape[k] = rows
        built += 1
    now = now_values(s, today, tape, fams)
    spots = last_spots(s, today, fams)
    log(f"whale_board.tape days={len(tape)} built={built} rows={sum(len(v) for v in tape.values())} "
        f"big={sum(1 for v in tape.values() for r in v if r.get('big'))} legs_now={len(now)} spots={len(spots)}")
    return {"tape": tape, "now_x": now, "spots": spots}
