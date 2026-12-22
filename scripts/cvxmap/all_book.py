"""all_book.py - created 2026-12-21 (Mithil 18:16 / 18:39: All = "all expiry OI base only").

Writes data/all_book.json: every listed expiry of SPX / SPY / QQQ on open interest, for the TEST cockpit's All book
(tg_books.js reads the expiries after the morning book from it). No vendor call: the stored chains, priced the house way
(session_levels.price_legs - the same legs the stored flips use). Source = the newest stored chain; when that is the
08:35 pull, the expiries it does not hold come from last night's every-expiry chain.
  {"ts": prices taken, "syms": {"SPX": {"spot", "src", "exps": [{"e", "set": PM | AM, "fb": forward - spot,
                                "k": [], "c": [call OI], "p": [put OI], "iv": []}]}}}
Called from sd_live.py: at start, then every CHECK_MIN minutes, in the background; the file is only rewritten when a newer chain is stored.
    python scripts/cvxmap/all_book.py          (once, by hand)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

DATA = Path(os.environ.get("DASH_DIR", HERE / "data"))
OUT = DATA / "all_book.json"
SYMS = ("SPX", "SPY", "QQQ")
REACH = 0.35                     # strikes within +-35% of spot (beyond it the gamma is nil)
CHECK_MIN = 30


def exps_from_legs(df, spot: float) -> dict[tuple[str, str], dict]:
    """legs_frame table -> {(expiry, PM | AM): block}. One IV per strike: the smile is already one curve per expiry."""
    out: dict[tuple[str, str], dict] = {}
    df = df[(df["strike"] / spot - 1.0).abs() <= REACH]
    for (e, am), g in df.groupby(["expiry", "am"]):
        by: dict[float, list] = {}
        for k, cp, iv, oi in zip(g["strike"], g["cp"], g["iv"], g["oi"], strict=True):
            r = by.setdefault(float(k), [0.0, 0.0, float(iv)])
            r[0 if cp == "C" else 1] += float(oi)
        ks = [k for k in sorted(by) if by[k][2] > 0]
        if ks:
            day = str(e)[:10]
            out[(day, "AM" if am else "PM")] = {
                "e": day, "set": "AM" if am else "PM", "fb": round(float(g["fwd"].iloc[0]) - spot, 2), "k": ks,
                "c": [int(by[k][0]) for k in ks], "p": [int(by[k][1]) for k in ks], "iv": [round(by[k][2], 4) for k in ks]}
    return out


def merge(new: dict, full: dict) -> list[dict]:
    """Newest chain first; an expiry it does not hold comes from the every-expiry chain."""
    return [b for _, b in sorted({**full, **new}.items())]


def refs(session, sym: str) -> list:
    """[newest chain] or [newest chain, last every-expiry chain]."""
    from sqlalchemy import select

    from trading_intel.greeks import session_levels as SL
    from trading_intel.memory.models import OiChainEod as O

    new = SL.newest_chain(session, sym)
    if new is None or new.sources == SL.FULL:
        return [new] if new else []
    ts = session.execute(select(O.ts).where(O.symbol == sym, O.source.in_(SL.FULL)).order_by(O.ts.desc()).limit(1)).scalar()
    if ts is None:
        return [new]
    at = dt.datetime.combine(ts.date(), SL.cb.EOD_BOOK_TIME)
    return [new, SL.ChainRef(sym, ts, SL.FULL, at, new.session)]


def block(session, sym: str, rs: list) -> dict | None:
    from trading_intel.greeks import session_levels as SL

    got, spot, src = [], None, []
    for ref in rs:
        s = SL.chain_spot(session, ref)
        if not s:
            continue
        legs, _t, _n = SL.price_legs(SL.chain_rows(session, ref), float(s), ref.priced_at, ref.session,
                                     SL.curve_on(session, ref.priced_at.date()), symbol=sym)
        ex = exps_from_legs(SL.legs_frame(legs), float(s))
        if ex:
            got.append(ex)
            src.append(ref.label)
            spot = spot or float(s)
    if not got:
        return None
    return {"spot": spot, "src": " + ".join(src), "exps": merge(got[0], got[1] if len(got) > 1 else {})}


def write(session, out: Path | None = None) -> dict:
    out = out or OUT
    rs = {s: refs(session, s) for s in SYMS}
    key = "|".join("%s:%s" % (s, ",".join(r.priced_at.isoformat() for r in v)) for s, v in rs.items())
    try:
        old = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if old.get("key") == key and old.get("syms"):
        return {"written": False, "ts": old.get("ts")}
    syms = {s: b for s, v in rs.items() if v and (b := block(session, s, v))}
    if not syms:
        return {"written": False, "ts": None}
    ts = max(r.priced_at for v in rs.values() for r in v).isoformat()
    # a symbol that could not be read must be tried again at the next check
    res = {"ts": ts, "key": key if len(syms) == len(SYMS) else "", "syms": syms}
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, out)
    return {"written": True, "ts": ts, "expiries": {s: len(b["exps"]) for s, b in syms.items()}}


def maybe_start(now: dt.datetime, st: dict) -> bool:
    """Every CHECK_MIN minutes, in the background at low priority: pricing three full chains is about a minute of CPU
    and must not hold up the minute pass."""
    last = st.get("at")
    if last and (now - last).total_seconds() < CHECK_MIN * 60:
        return False
    if st.get("p") is not None and st["p"].poll() is None:      # the last one is still running
        return False
    st["at"] = now
    st["p"] = subprocess.Popen([sys.executable, str(Path(__file__)), "--nice"], cwd=str(HERE.parents[1]))
    return True


if __name__ == "__main__":
    if "--nice" in sys.argv and hasattr(os, "nice"):
        os.nice(10)
    from trading_intel.config import Settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(Settings())() as _s:
        print("all_book", write(_s), flush=True)
