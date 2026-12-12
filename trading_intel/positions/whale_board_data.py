"""whale_board_data.py - created 2026-12-10. Loads + writes the cockpit "Whales" tab (data/whale_board.json).

Read-only on the DB, no vendor calls, no AI. Called every minute by scripts/whales_feed.py (09:31-16:05) and once with
``--once``. History (sightings + their votes) is built once per day and cached in data/whale_board_hist.json; the live
part (today's big tape packages, spot) is rebuilt every pass. See whale_board.py for the method.
"""

from __future__ import annotations

import json
import os
import shutil
from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

from trading_intel.positions import whale_board as W
from trading_intel.positions import whale_board_pk as P
from trading_intel.positions.whale_board_load import (  # noqa: F401 - re-exported for callers / tests
    CHAIN_SOURCES,
    CVX_SOURCES,
    ROOTS,
    _d,
    _f,
    _ts,
    chain_rows,
    day_prints,
    line_key,
    load_names,
    load_sightings,
    od_change,
    sessions,
    tape_prints,
)
from trading_intel.positions.whale_board_out import assemble  # noqa: F401 - re-exported (tests)
from trading_intel.positions.whale_board_tape import tape_history
from trading_intel.timeutils import is_trading_session

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "scripts" / "cvxmap" / "data"
OUT = DATA / "whale_board.json"
HIST = DATA / "whale_board_hist.json"
OVERRIDES = DATA / "whale_overrides.json"
LIVE = DATA / "live.json"
PAGE_SRC = REPO / "scripts" / "cvxmap" / "whale_board_page.html"
PAGE_OUT = DATA / "whale_board.html"
CADENCE_DAYS = 200          # sightings read for cadence (whole book history from 08/2026)
VOTE_SESSIONS = 42          # sightings in the last two months get the full vote (~2-3 min once a day)
VOTE_MIN_PREMIUM = 2_000_000
VOTE_MIN_LOTS = 1000
TODAY_PER_GROUP = {"SPX": 60, "SPY": 30, "QQQ": 30, "NDX": 20, "ETF": 60}   # biggest live packages kept per group

def load_overrides() -> dict[str, int]:
    """{'2026-12-01|2027-02-19|P|7300|6900': +1} - hand sides (bought +1 / sold -1)."""
    try:
        raw = json.loads(OVERRIDES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: (1 if str(v).lower() in ("buy", "bought", "1", "+1") else -1) for k, v in raw.items()}


# ------------------------------------------------------------------ history (once a day)
def build_history(sf: Callable, today: date, log: Callable = print, prev: dict | None = None) -> dict:
    lo = today - timedelta(days=CADENCE_DAYS)
    sess = sessions(lo, today)
    vote_from = sess[-VOTE_SESSIONS] if len(sess) >= VOTE_SESSIONS else lo
    over = load_overrides()
    with sf() as s:
        raw = load_sightings(s, lo)
        names = load_names(s)
        best: dict[tuple, dict] = {}       # the book can file one event under two slugs: keep one row per event
        for x in raw:
            if x["expiry"] is None or x["strike"] is None or not x["cp"]:
                continue
            x["dear"], x["cheap"] = W.dear_cheap(x["cp"], float(x["strike"]), _f(x["strike2"]))
            k = (x["date"], x["expiry"], x["cp"], x["dear"], x["cheap"], round(float(x["lots"] or 0)))
            if k not in best or (x["premium_usd"] or 0) > (best[k]["premium_usd"] or 0) or (
                    best[k]["player_slug"] or "").startswith("auto-") and not (x["player_slug"] or "").startswith("auto-"):
                best[k] = x
        sights = sorted(best.values(), key=lambda z: z["date"])
        boxes = W.box_keys(sights)
        by_day: dict[date, list[dict]] = defaultdict(list)
        for x in sights:
            x["financing"] = ((x["date"], x["expiry"], x["cp"], x["dear"], x["cheap"]) in boxes
                              or W.financing(x["cp"], _f(x["otm_pct"]), x["dear"], x["cheap"]))
            if x["financing"]:
                continue
            big = (x["premium_usd"] or 0) >= VOTE_MIN_PREMIUM or (x["lots"] or 0) >= VOTE_MIN_LOTS
            if x["date"] >= vote_from and big:
                by_day[x["date"]].append(x)
        for d, xs in sorted(by_day.items()):
            legs = {(x["expiry"], x["dear"], x["cp"]) for x in xs} | {
                (x["expiry"], x["cheap"], x["cp"]) for x in xs if x["cheap"] is not None}
            pr = day_prints(s, d, legs)
            nxt = next((z for z in sess if z > d), d + timedelta(days=1))
            ch = chain_rows(s, d, nxt, legs)
            for x in xs:
                x["votes"] = votes_for(s, x, d, nxt, pr, ch, over)
                x["oi"] = oi_change(x, d, nxt, ch)
                x["cost_pts"] = cost_points(x, pr)
                x["when"] = W.when_profile([p for leg in ((x["expiry"], x["dear"], x["cp"]),)
                                            for p in pr.get(leg, [])])
                x["ivs"] = {x["dear"]: (ch.get((d, x["expiry"], x["dear"], x["cp"])) or {}).get("iv"),
                            x["cheap"]: (ch.get((d, x["expiry"], x["cheap"], x["cp"])) or {}).get("iv")}
        # today's IV + open interest of the big open lines (value now, OI still held)
        now_legs = {(x["expiry"], k, x["cp"]) for x in sights if not x["financing"] and x["expiry"] >= today
                    and ((x["premium_usd"] or 0) >= W.BIG_PREMIUM or (x["lots"] or 0) >= W.BIG_LOTS)
                    for k in (x["dear"], x["cheap"]) if k is not None}
        latest: dict[str, dict] = {}
        for (d, e, k, cp), r in sorted(chain_rows(s, today - timedelta(days=7), today, now_legs).items()):
            if r.get("oi") or r.get("iv"):
                latest[f"{e.isoformat()}|{cp}|{k:g}"] = {"iv": r.get("iv"), "oi": r.get("oi"), "day": d.isoformat()}
        log(f"whale_board.history sightings={len(sights)} financing={sum(1 for x in sights if x['financing'])} "
            f"voted={sum(len(v) for v in by_day.values())} legs_now={len(latest)}")
        tp = tape_history(s, today, sess, prev, over, log=log)
    return {"day": today.isoformat(), "sessions": [d.isoformat() for d in sess], "names": names, "now": latest,
            "sightings": [_ser(x) for x in sights], **tp}


def votes_for(s, x: dict, d: date, nxt: date, pr: dict, ch: dict, over: dict) -> dict[str, int]:
    single = x["cheap"] is None
    qd, td = W.leg_nets(pr.get((x["expiry"], x["dear"], x["cp"]), []))
    qc, tc = (0.0, 0.0) if single else W.leg_nets(pr.get((x["expiry"], x["cheap"], x["cp"]), []))
    v = {"quote": W.package_vote(qd, qc, single), "tape": W.package_vote(td, tc, single),
         "book": int(x["side"] or 0)}
    cd = ch.get((d, x["expiry"], x["dear"], x["cp"])) or {}
    cc = ch.get((d, x["expiry"], x["cheap"], x["cp"])) or {} if not single else {}
    if cd.get("cvx"):
        v["convex"] = W.package_vote(cd["vb"] - cd["vs"], (cc.get("vb", 0) - cc.get("vs", 0)) if cc else 0.0, single)
    if x["expiry"] == d:
        od = od_change(s, d, x["cp"], [x["dear"]] + ([] if single else [x["cheap"]]))
        if od:
            v["od"] = W.package_vote(od.get(x["dear"]), od.get(x["cheap"]) if not single else None, single)
    m = over.get(line_key(d, x["expiry"], x["cp"], x["dear"], x["cheap"]))
    if m:
        v["manual"] = m
    return v


def oi_change(x: dict, d: date, nxt: date, ch: dict) -> dict:
    """Session d's OI change on the dear leg (the 00:00 book of day D holds OI at D-1's close)."""
    a = (ch.get((nxt, x["expiry"], x["dear"], x["cp"])) or {}).get("oi")
    b = (ch.get((d, x["expiry"], x["dear"], x["cp"])) or {}).get("oi")
    if a is None or b is None or not (ch.get((nxt, x["expiry"], x["dear"], x["cp"])) or {}).get("oi"):
        return {"word": "pending", "d": None}
    dd = a - b
    lots = float(x["lots"] or 0)
    word = "opened" if dd > 0.3 * lots else "closed" if dd < -0.3 * lots else "mixed"
    return {"word": word, "d": dd}


def cost_points(x: dict, pr: dict) -> float | None:
    """Package price in points from the day's tape (size-weighted dear - cheap), else premium / lots / 100."""
    def vwap(rows):
        n = sum(float(r["size"] or 0) for r in rows)
        return sum(float(r["price"] or 0) * float(r["size"] or 0) for r in rows) / n if n else None
    pd_ = vwap(pr.get((x["expiry"], x["dear"], x["cp"]), []))
    if x["cheap"] is None:
        return pd_
    pc = vwap(pr.get((x["expiry"], x["cheap"], x["cp"]), []))
    if pd_ is not None and pc is not None:
        return pd_ - pc
    if x.get("premium_usd") and x.get("lots"):
        return float(x["premium_usd"]) / float(x["lots"]) / 100.0
    return None


def _ser(x: dict) -> dict:
    out = {}
    for k, v in x.items():
        if isinstance(v, date):
            out[k] = v.isoformat()
        elif k == "ivs":
            out[k] = {("" if kk is None else f"{kk:g}"): vv for kk, vv in v.items()}
        else:
            out[k] = v
    return out


# ------------------------------------------------------------------ today (every pass)
def today_packages(sf: Callable, d: date) -> list[dict]:
    """Big packages / lines in today's tape, every family (SPX, SPY, QQQ, NDX, ETFs): whale_board.find_packages."""
    with sf() as s:
        pr = tape_prints(s, d, P.FAMILIES)
    rows: list[dict] = []
    for f, ps in pr.items():
        rows += P.find_packages(ps, d, P.FAMILIES[f], f)
    rows.sort(key=lambda r: -r["premium_usd"])
    out, n = [], defaultdict(int)
    for r in rows:
        g = P.FAMILIES[r["fam"]]["group"]
        n[g] += 1
        if n[g] <= TODAY_PER_GROUP.get(g, 30):
            out.append(r)
    return out


# ------------------------------------------------------------------ write
def live_spot() -> float | None:
    try:
        live = json.loads(LIVE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for path in (("SPX", "spot"), ("spot",)):
        cur = live
        for k in path:
            cur = cur.get(k) if isinstance(cur, dict) else None
        if _f(cur):
            return _f(cur)
    return None


def _write(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    os.replace(tmp, path)


def copy_page() -> None:
    try:
        if PAGE_SRC.exists() and (not PAGE_OUT.exists() or PAGE_SRC.read_bytes() != PAGE_OUT.read_bytes()):
            PAGE_OUT.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PAGE_SRC, PAGE_OUT)
    except OSError:
        pass


def run(sf: Callable, today: date, *, log: Callable = print) -> dict:
    """One pass: history from the day's cache (built once a day), today's packages live, write whale_board.json."""
    copy_page()
    hist = prev = None
    try:
        prev = json.loads(HIST.read_text(encoding="utf-8"))
        hist = prev if prev.get("day") == today.isoformat() else None
    except (OSError, ValueError):
        prev = None
    if hist is None:
        hist = build_history(sf, today, log=log, prev=prev)
        _write(HIST, hist)
    tp = today_packages(sf, today) if is_trading_session(today) else []
    spots = dict(hist.get("spots") or {})
    for t in tp:
        if t.get("spot"):
            spots[t["fam"]] = t["spot"]
    spots["SPX"] = live_spot() or spots.get("SPX")
    out = assemble(hist, tp, spots.get("SPX"), today, spots=spots)
    _write(OUT, out)
    log(f"whale_board.done today={len(tp)} whales={len(out['whales'])} players={len(out['players'])}")
    return out
