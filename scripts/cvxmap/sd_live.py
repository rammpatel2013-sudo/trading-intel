"""sd_live.py - created 2026-12-12 (Single Definition Plan stage 9, TEST cockpit only). The NEW engine, live.

Every minute, for SPX / SPY / QQQ and each book Mithil set on 12/12 - 0DTE, Week (to this week's last trading day),
Month (to the monthly expiry), All - runs the house definitions (trading_intel/greeks/defs.py) and writes
data/test/sd_live.json for the test cockpit's "New defs" card (:8898). The production map is NOT changed.

Inputs (no vendor call here):
  0DTE         live.json rows (the Convex minute pull the map already uses): OI + today's volume, each leg's own IV,
               the parity forward from the minute's mids
  Week / Month od_near.json (optionsdata.ai, <= 60 days, +-10% strikes, every minute)
  All          od_near + the nightly full chain beyond 60 days (oi_chain_eod 'od_full%', read once a day)
Per book: gamma flip + vanna zero (official = nearest crossing inside 3 expected moves, strike-step grid + straight
line), Brent check, edge flag (strikes must reach 1.5 EM past the crossing), flip zone, max gamma level, net / gross
GEX at spot, the EM window and the rate used. Positioning label: OI + volume = "activity", a proxy, not inventory.

2026-12-19 (Mithil 04:10 "agree to view 2"): the 9:45 plan for the 0DTE vanna zero. At the first pass at or after
09:45 the 0DTE book (OI + volume so far, each leg's IV) is held fixed and only the clock moves: the same book_read
gives the vanna zero every 5 minutes to 15:50 -> sd_live.json "proj" + sd_levels book PROJ_BOOK (ts = the minute the
point is FOR; note = when it was made). "path" = today's actual 0DTE vanna zero + spot per minute. The gap actual -
plan = what new trades / IV / price did since 09:45 (the clock part was known at 09:45). Display only (test card).

2026-12-19 (Mithil 05:11 "big data missed. make sure its not collected by other pull from convexvalue"): the
optionsdata live collector (od_near.json) has written nothing since at least 12/14, so Week / Month / All held only
0DTE + >60-day contracts (All vanna zero stuck ~6,140). The Convex minute pull already carries every expiry to 31
days at +-4.2% (book30_live.json, written by cvx_live.py - no extra vendor call): it is now the 1-31 day source; the
nightly optionsdata full chain covers beyond 31 days; od_near.json is only a fallback when book30 is missing.
book30 IV = the vendor's IV per leg (no mids -> forward = S e^rT, labelled by defs.parity_forward).

2026-12-20 (Mithil 01:09 "add this as a new fuel tab on both cockpits"): each pass also calls fuel_live.step ->
data/fuel.json + data/fuel.html (cockpit Fuel tab + Read tab strip; a point every 5 minutes; display only, on test).
2026-12-20 (Mithil 06:34 "snapshot of this view every 30 min ... posted on discord"): each pass also calls
exposure_snap.maybe_start -> at 10:00, 10:30 ... 15:30 one background run posts the annotated Exposure (Vanna, Net,
0DTE, SPX / SPY / QQQ) + vol read to Discord (post ``exposure_snap`` in post_routes). No new container, no DSM task.

2026-12-21 (Mithil 18:40 "send snapshot to discord from main and test in same time"): each pass also calls
map_compare.maybe_start (10:05, 12:05, 14:05, 15:45) and all_book.maybe_start (data/all_book.json, every expiry on OI).

2026-12-20 (Mithil 05:12 "yes to all ... as long as u follow rules of how we collect and store and pull data"):
- the All book also gets the vanna-regime numbers (trading_intel/greeks/vanna_regime.py: near / total vanna, charm,
  call / put gamma, OI, 7- and 30-day ATM IV; OI weight) on its sd_levels row (migration 0116); every 5 minutes the
  cockpit Vanna tab page is rebuilt from sd_levels (trading_intel/dashboard/vanna_regime_view.py).

Run: started by run_cvxmap.sh with the cockpit (container cvxmap-sdlive); self-exits 16:20 (2026-12-12: the 16:00-16:15 option session).
    python scripts/cvxmap/sd_live.py --once
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))

from trading_intel.greeks import defs as D  # noqa: E402
from trading_intel.greeks import vanna_regime as VR  # noqa: E402

DATA = Path(os.environ.get("DASH_DIR", HERE / "data"))
OUT = DATA / "test" / "sd_live.json"
SYMS = ("SPX", "SPY", "QQQ")
STEP = {"SPX": 5.0, "SPY": 1.0, "QQQ": 1.0}
BOOKS = ("0dte", "week", "month", "all")
OI_BOOK, OI_WEEK = "0dte_oi", "week_oi"     # 2026-12-21: the same expiries on open interest only (rows beside 0dte / week)
ALL_BOOKS = ("0dte", OI_BOOK, "week", OI_WEEK, "month", "all")
# 2026-12-21 (Mithil: walls and flip "should not shift based on volume but OI. It might change for 0DTE"): today's volume
# counts in the 0DTE and Week books; Month / All weigh open interest only (before: SPX 0DTE volume pulled all four
# flips to the same 7,335 on 12/21).
# 18:30-18:39 ("Weekly should have weekly volume", "All: only OI based"): Week carries the volume of every expiry through
# the week's last session; both Week and 0DTE are also kept on OI only, so a flip can be read for either button.
BASIS = {"0dte": "oiv", "0dte_oi": "oi", "week": "oiv", "week_oi": "oi", "month": "oi", "all": "oi"}
LIVE_STALE_MIN = 4              # live.json older than this in a session -> today's legs from the optionsdata backup
END = dt.time(16, 20)
B30_DAYS = 31                   # book30_live.json reach (book30_feed.MAX_DTE); beyond it: last night's full chain
OD_NEAR_DAYS = 60               # od_near.json reach (fallback source)
PROJ_AT = dt.time(9, 45)        # 2026-12-19 view 2: the plan is made at the first pass at or after this
PROJ_END = dt.time(15, 50)         # the house "last smooth column" (defs.LAST_SMOOTH_COLUMN) - not the 16:00 edge
PROJ_EVERY = 5                  # minutes between plan points
PROJ_BOOK = "0dte_p945"         # sd_levels book of the plan points   # 2026-12-12 (Mithil: markets run more hours): SPY / QQQ options trade 16:00-16:15 ET since 10/19


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def legs_from_live(d: dict, day: dt.date) -> list[dict]:
    """live.json SPX/SPY/QQQ block -> legs of today's expiry (the map's own 0DTE pull)."""
    out = []
    try:
        exp = dt.date.fromisoformat(str(d.get("exp"))[:10])
    except Exception:
        exp = day
    for r in d.get("rows") or []:
        out.append({"e": exp, "fam": "PM", "k": float(r["k"]), "cOI": r.get("cOI"), "pOI": r.get("pOI"),
                    "cV": r.get("cV"), "pV": r.get("pV"), "cIV": r.get("cIV"), "pIV": r.get("pIV"),
                    "cM": r.get("cM"), "pM": r.get("pM")})
    return out


def legs_from_book30(b30: dict, sym: str) -> list[dict]:
    """book30_live.json (Convex minute pull, expiries to 31 days, +-4.2%) -> legs (one per expiry x strike)."""
    out = []
    for g in (((b30 or {}).get("syms") or {}).get(sym) or {}).get("exps") or []:
        try:
            e = dt.date.fromisoformat(str(g["e"])[:10])
        except Exception:
            continue
        fam = "AM" if g.get("set") == "AM" else "PM"
        for i, k in enumerate(g.get("k") or []):
            col = lambda c: (g.get(c) or [None] * (i + 1))[i]  # noqa: E731
            out.append({"e": e, "fam": fam, "k": float(k), "cOI": col("cOI"), "pOI": col("pOI"), "cV": col("cV"),
                        "pV": col("pV"), "cIV": col("cIVv") or None, "pIV": col("pIVv") or None, "cM": None, "pM": None})
    return out


def legs_from_near(b: dict) -> list[dict]:
    out = []
    for r in (b or {}).get("rows") or []:
        try:
            e = dt.date.fromisoformat(r["e"])
        except Exception:
            continue
        out.append({**r, "e": e})
    return out


def build_book(legs: list[dict], S: float, asof: dt.datetime, curve: D.RateCurve, mult: float = 100.0,
               basis: str = "oiv"):
    """Legs (one per root x strike, call + put) -> defs.Book with a parity forward per expiry, + horizon info.
    ``basis`` "oiv" = OI + today's volume (the live 0DTE book), "oi" = open interest only (every other book)."""
    by_e: dict[tuple, list] = {}
    for g in legs:
        by_e.setdefault((g["e"], g.get("fam", "PM")), []).append(g)
    K, T, IV, CP, W, F, R = [], [], [], [], [], [], []
    terms = []
    for (e, fam), rows in by_e.items():
        t = D.years_to_settlement(e, asof, fam)
        if t is None:
            continue
        r = curve.rate(t)
        fw = D.parity_forward([(g["k"], g.get("cM"), g.get("pM")) for g in rows], S, r, t, band=0.02, min_pairs=3)
        ks = sorted(g["k"] for g in rows if g.get("cIV") and g.get("pIV"))
        if ks:
            civ = {g["k"]: g["cIV"] for g in rows if g.get("cIV")}
            piv = {g["k"]: g["pIV"] for g in rows if g.get("pIV")}
            atm = D.atm_iv_at_forward(ks, [civ[k] for k in ks], [piv[k] for k in ks], fw.F)
            if atm:
                terms.append((t, atm))
        for g in rows:
            for side in ("C", "P"):
                p = "c" if side == "C" else "p"
                iv = g.get(p + "IV")
                if not iv or iv <= 0:
                    continue          # no valid own IV -> no greek (D3)
                K.append(g["k"]), T.append(t), IV.append(iv), CP.append(side), F.append(fw.F), R.append(r)
                W.append(float(g.get(p + "OI") or 0) + (float(g.get(p + "V") or 0) if basis == "oiv" else 0.0))
    return D.Book.build(K, T, IV, CP, W, F, R, S, mult), terms


def book_read(book: D.Book, terms, S: float, asof: dt.datetime, horizon: dt.date, step: float) -> dict:
    if not len(book.K):
        return {"note": "no contracts"}
    T_h = D.years_to_settlement(horizon, asof, "PM") or (1 / D.MIN_PER_YEAR)
    iv_h, how = D.iv_at_horizon(T_h, terms)
    if iv_h is None and terms:
        iv_h, how = min(terms, key=lambda x: abs(x[0] - T_h))[1], "nearest (labelled)"
    n = D.trading_sessions_between(asof, horizon)
    em = D.expected_move(S, iv_h or 0.0, n)
    g = D.flip_scan(book, step, em, "gamma")
    v = D.flip_scan(book, step, em, "vanna")
    at = float(D.gex_at(book, S, "gamma")[0])
    gross = float(sum(abs(x) for x in D.gex_at(book, [S], "gamma")))

    def c2d(c):
        if c is None:
            return None
        return {"price": round(c.price, 2), "brent": None if c.brent is None else round(c.brent, 2),
                "dist_em": round(c.dist_em, 2), "slope": round(c.slope, 4), "edge": c.edge}

    return {"em": round(em, 2), "iv_h": None if iv_h is None else round(iv_h, 4), "iv_how": how,
            "sessions": round(n, 2), "window": [round(x, 1) for x in g.window],
            "gamma_flip": c2d(g.official), "flip_zone": g.zone, "gamma_note": g.note,
            "vanna_zero": c2d(v.official), "vanna_note": v.note,
            "other_flips": [round(c.price, 1) for c in g.crossings if c is not g.official][:6],
            "max_gamma": D.max_abs_level(book, step, em), "gex_at_spot_bn": round(at, 3), "gross_bn": round(gross, 3),
            "n_contracts": int(len(book.K)), "last_expiry": horizon.isoformat()}


def far_legs(day: dt.date, sym: str, cache: dict) -> list[dict]:
    """Expiries beyond 60 days from last night's full chain (read once a day)."""
    key = (day, sym)
    if key in cache:
        return cache[key]
    legs = []
    try:
        from sqlalchemy import text

        from trading_intel.config import Settings
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(Settings())() as s:
            last = s.execute(text("SELECT max(ts) FROM oi_chain_eod WHERE symbol = :s AND source LIKE 'od_full%' "
                                  "AND ts < :d"), {"s": sym, "d": dt.datetime.combine(day, dt.time(0))}).scalar()
            if last:
                rows = s.execute(text(
                    "SELECT source, expiry, strike, cp, oi, iv FROM oi_chain_eod WHERE symbol = :s AND ts = :t "
                    "AND source LIKE 'od_full%' AND expiry > :e"),
                    {"s": sym, "t": last, "e": day + dt.timedelta(days=B30_DAYS)}).all()
                by = {}
                for src, e, k, cp, oi, iv in rows:
                    root = src.split(":", 1)[1] if ":" in src else sym
                    r = by.setdefault((root, e, float(k)), {"e": e if isinstance(e, dt.date) else dt.date.fromisoformat(str(e)[:10]),
                                                            "k": float(k), "fam": "AM" if root == "SPX" else "PM"})
                    p = "c" if cp == "C" else "p"
                    r[p + "OI"], r[p + "IV"] = oi, iv
                legs = list(by.values())
    except Exception as exc:
        print("sd_live.far_failed", sym, str(exc)[:160], flush=True)
    cache[key] = legs
    return legs


def backup_legs(live: dict, odv: dict, sym: str, asof: dt.datetime) -> tuple[list[dict], float] | None:
    """Today's legs + spot from the optionsdata backup (od_vol.json) when the Convex minute file has stopped."""
    def age(x):
        try:
            return (asof.replace(tzinfo=None) - dt.datetime.fromisoformat(str(x)[:19])).total_seconds() / 60.0
        except ValueError:
            return 1e9
    if age(live.get("ts")) <= LIVE_STALE_MIN or age(odv.get("generated")) > LIVE_STALE_MIN:
        return None
    b = odv.get(sym) or {}
    legs = [g for g in legs_from_near(b) if g["e"] == asof.date()]
    return (legs, float(b["spot"])) if legs and b.get("spot") else None


def one_pass(asof: dt.datetime, cache: dict, curve: D.RateCurve) -> dict:
    live = _read(DATA / "live.json") or {}
    near = _read(DATA / "od_near.json") or {}
    b30 = _read(DATA / "book30_live.json") or {}
    odv = _read(DATA / "od_vol.json") or {}
    day = asof.date()
    out = {"generated": asof.isoformat(timespec="seconds"), "basis": D.POSITION_LABEL,
           "rate": {"src": curve.src, "asof": str(curve.asof), "fallback": curve.fallback}, "books": {}}
    for sym in SYMS:
        d = live.get(sym) or {}
        S = d.get("spot") or (near.get(sym) or {}).get("spot")
        bak = backup_legs(live, odv, sym, asof)
        if bak:
            S = bak[1]
        if not S:
            continue
        step = STEP[sym]
        legs0 = bak[0] if bak else legs_from_live(d, day)
        out.setdefault("_legs0", {})[sym] = legs0
        nl, near_src, reach = legs_from_book30(b30, sym), "convex book30", B30_DAYS
        if not nl:                                        # Convex minute book missing -> optionsdata near book
            nl, near_src, reach = legs_from_near(near.get(sym)), "optionsdata od_near", OD_NEAR_DAYS
        if not nl:
            near_src = "none (0DTE + full chain only)"
        res = {"spot": S, "near_src": near_src, "src0": "optionsdata backup" if bak else "convex live"}
        for bk in ALL_BOOKS:
            if bk in ("0dte", OI_BOOK):
                legs, horizon = legs0, (legs0[0]["e"] if legs0 else day)
            else:
                horizon = D.week_end(day) if bk in ("week", OI_WEEK) else D.monthly_expiry(day) if bk == "month" else None
                pool = [g for g in nl if g["e"] > (legs0[0]["e"] if legs0 else day)] + legs0
                if bk == "all":
                    pool += [g for g in far_legs(day, sym, cache) if g["e"] > day + dt.timedelta(days=reach)]
                    horizon = min(max((g["e"] for g in pool), default=day), day + dt.timedelta(days=30))
                    legs = pool
                else:
                    legs = [g for g in pool if g["e"] <= horizon]
            if bk in ("week", OI_WEEK) and horizon == (legs0[0]["e"] if legs0 else None):
                res[bk] = dict(res["0dte" if bk == "week" else OI_BOOK])     # the week's last day: Week = 0DTE
                continue
            book, terms = build_book(legs, float(S), asof, curve, basis=BASIS[bk])
            res[bk] = book_read(book, terms, float(S), asof, horizon, step)
            if bk == "all":                                   # 2026-12-20 vanna regime numbers (OI weight), stored on this row
                try:
                    res["regime"] = VR.regime_read(legs, float(S), asof, curve)
                except Exception as exc:
                    print("sd_live.regime_failed", sym, str(exc)[:160], flush=True)
        out["books"][sym] = res
    return out


def plan_points(legs0: list[dict], S: float, made: dt.datetime, curve, step: float) -> list[list]:
    """The 0DTE book at ``made`` held fixed (OI + volume, each leg's IV), clock moved forward: [[HH:MM, vanna zero or
    None], ...] every PROJ_EVERY minutes to PROJ_END (15:50) - same build_book / book_read as the live line."""
    if not legs0:
        return []
    out, horizon = [], legs0[0]["e"]
    m = (made.hour * 60 + made.minute) // PROJ_EVERY * PROJ_EVERY + PROJ_EVERY
    end = PROJ_END.hour * 60 + PROJ_END.minute
    while m <= end:
        t = made.replace(hour=m // 60, minute=m % 60, second=0, microsecond=0)
        book, terms = build_book(legs0, S, t, curve)
        v = (book_read(book, terms, S, t, horizon, step).get("vanna_zero") or {}).get("price")
        out.append([t.strftime("%H:%M"), v])
        m += PROJ_EVERY
    return out


class DayTrack:
    """Today's plan + actual path per symbol (memory; reloaded from sd_levels after a restart)."""

    def __init__(self):
        self.day, self.proj, self.path = None, {}, {}

    def reset(self, day: dt.date) -> None:
        if self.day != day:
            self.day, self.proj, self.path = day, {}, {}
            self._reload(day)

    def _reload(self, day: dt.date) -> None:
        try:
            from sqlalchemy import text

            from trading_intel.config import Settings
            from trading_intel.memory.db import make_session_factory

            d0 = dt.datetime.combine(day, dt.time(0))
            with make_session_factory(Settings())() as s:
                rows = s.execute(text("SELECT symbol, book, ts, vanna_zero, spot, note FROM sd_levels WHERE symbol = ANY(:s) "
                                      "AND ts >= :a AND ts < :b AND book IN ('0dte', :p) ORDER BY ts"),
                                 {"s": list(SYMS), "a": d0, "b": d0 + dt.timedelta(days=1), "p": PROJ_BOOK}).all()
            for sym, bk, ts, v, sp, note in rows:
                if bk == PROJ_BOOK:
                    pr = self.proj.setdefault(sym, {"made": (note or "")[-5:], "spot": sp, "pts": []})
                    pr["pts"].append([ts.strftime("%H:%M"), v])
                else:
                    self.path.setdefault(sym, []).append([ts.strftime("%H:%M"), v, sp])
        except Exception as exc:
            print("sd_live.track_reload_failed", str(exc)[:160], flush=True)

    def add(self, asof: dt.datetime, res: dict, legs0_by: dict, curve) -> list[dict]:
        """Append this minute; make the plan once per symbol at/after PROJ_AT. Returns new plan rows for sd_levels."""
        hm, new = asof.strftime("%H:%M"), []
        for sym, b in (res.get("books") or {}).items():
            v = ((b.get("0dte") or {}).get("vanna_zero") or {}).get("price")
            p = self.path.setdefault(sym, [])
            if not p or p[-1][0] != hm:
                p.append([hm, v, b.get("spot")])
            if sym not in self.proj and asof.time() >= PROJ_AT and asof.time() < PROJ_END and legs0_by.get(sym):
                S = float(b["spot"])
                pts = plan_points(legs0_by[sym], S, asof, curve, STEP[sym])
                self.proj[sym] = {"made": hm, "spot": S, "pts": pts}
                day = asof.date()
                new += [{"ts": dt.datetime.combine(day, dt.time(int(t[:2]), int(t[3:]))), "symbol": sym, "book": PROJ_BOOK,
                         "spot": S, "vanna_zero": x, "ingested_at": asof.replace(tzinfo=None),
                         "note": f"plan: 0DTE book + IV held, made {hm}"} for t, x in pts]
        return new

    def block(self) -> dict:
        return {"proj": self.proj, "path": self.path}


def level_rows(res: dict) -> list[dict]:
    """sd_live pass -> sd_levels rows (2026-12-12, decision 4: map numbers also saved to the DB)"""
    ts = dt.datetime.fromisoformat(res["generated"]).replace(second=0, microsecond=0, tzinfo=None)
    out = []
    for sym, b in (res.get("books") or {}).items():
        for bk in ALL_BOOKS:
            r = b.get(bk)
            if r is None:
                continue
            g, v, z = r.get("gamma_flip") or {}, r.get("vanna_zero") or {}, r.get("flip_zone")
            mg = r.get("max_gamma")
            out.append({"ts": ts, "symbol": sym, "book": bk, "spot": b.get("spot"),
                        "gamma_flip": g.get("price"), "flip_edge": g.get("edge"),
                        "flip_zone": None if z is None else bool(z),
                        "vanna_zero": v.get("price"), "vanna_edge": v.get("edge"),
                        "max_gamma": mg.get("max_abs") if isinstance(mg, dict) else mg,
                        "gex_at_spot_bn": r.get("gex_at_spot_bn"), "gross_bn": r.get("gross_bn"), "em": r.get("em"),
                        "iv_h": r.get("iv_h"), "sessions": r.get("sessions"), "n_contracts": r.get("n_contracts"),
                        "same_as": r.get("same_as"), "ingested_at": dt.datetime.fromisoformat(res["generated"]).replace(tzinfo=None), "note": (r.get("gamma_note") or r.get("note") or None) and str(r.get("gamma_note") or r.get("note"))[:120]})
            if bk == VR.LIVE_BOOK and b.get("regime"):
                out[-1].update({c: b["regime"].get(c) for c in VR.COLS})
    return out


def write_levels(session, rows: list[dict]) -> int:
    from trading_intel.memory.models import SdLevel

    if not rows:
        return 0
    keys = list(dict.fromkeys(k for r in rows for k in r))      # one key set for the multi-row insert (plan rows are short)
    rows = [{k: r.get(k) for k in keys} for r in rows]
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        session.execute(pg_insert(SdLevel.__table__).values(rows).on_conflict_do_nothing())
    else:
        session.execute(SdLevel.__table__.insert().prefix_with("OR IGNORE"), rows)
    session.commit()
    return len(rows)


def main(argv=None) -> int:
    from trading_intel.timeutils import eastern_now, is_trading_session

    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    cache: dict = {}
    track = DayTrack()
    import fuel_live  # noqa: E402  (same folder; 2026-12-20 Fuel tab)
    fuel_st = fuel_live.State()
    import exposure_snap  # noqa: E402  (same folder; 2026-12-20 Exposure snapshot to Discord every 30 min)
    snap_st: dict = {}
    import all_book  # noqa: E402  (same folder; 2026-12-21 every-expiry OI book for the test cockpit's All)
    all_st: dict = {}
    import map_compare  # noqa: E402  (same folder; 2026-12-21 main vs test map pictures to Discord)
    cmp_st: dict = {}
    curve, curve_day = D.LAST_RESORT, None
    while True:
        t0 = time.time()
        now = eastern_now()
        if not a.once and (not is_trading_session(now.date()) or now.time() >= END):
            return 0
        if curve_day != now.date():
            try:
                from trading_intel.config import Settings
                from trading_intel.memory.db import make_session_factory

                with make_session_factory(Settings())() as s:
                    curve = D.load_rate_curve(s, now.date())
            except Exception:
                curve = D.LAST_RESORT
            curve_day = now.date()
        try:
            res = one_pass(now, cache, curve)
            legs0_by = res.pop("_legs0", {})
            track.reset(now.date())
            plan_rows = []
            try:
                plan_rows = track.add(now, res, legs0_by, curve)
            except Exception as exc:
                print("sd_live.plan_failed", str(exc)[:200], flush=True)
            res.update(track.block())
            OUT.parent.mkdir(parents=True, exist_ok=True)
            tmp = OUT.with_suffix(".tmp")
            tmp.write_text(json.dumps(res, separators=(",", ":"), default=str), encoding="utf-8")
            os.replace(tmp, OUT)
            try:
                from trading_intel.config import Settings
                from trading_intel.memory.db import make_session_factory

                with make_session_factory(Settings())() as s:
                    write_levels(s, level_rows(res) + plan_rows)
                    if now.minute % 5 == 0:               # 2026-12-21: which source the live volume came from today
                        try:
                            from trading_intel.market import data_sources

                            data_sources.mark_live_volume(s, _read(DATA / "live.json") or {},
                                                          _read(DATA / "od_vol.json") or {}, now.replace(tzinfo=None))
                        except Exception as exc:
                            s.rollback()
                            print("sd_live.sources_failed", str(exc)[:200], flush=True)
                    if now.minute % 5 == 0:               # 2026-12-20 cockpit Vanna tab, rebuilt from sd_levels
                        try:
                            from trading_intel.dashboard import vanna_regime_view

                            vanna_regime_view.write_page(s)
                        except Exception as exc:
                            s.rollback()
                            print("sd_live.vanna_page_failed", str(exc)[:200], flush=True)
            except Exception as exc:
                print("sd_live.db_failed", str(exc)[:200], flush=True)
            try:
                fuel_live.step(now, res, fuel_st, legs_from_book30)
            except Exception as exc:
                print("sd_live.fuel_failed", str(exc)[:200], flush=True)
            try:   # 10:00, 10:30 ... 15:30: start one background snapshot (headless page + Discord post)
                started = exposure_snap.maybe_start(now, snap_st)
                if started:
                    print("sd_live.expsnap_started", started, flush=True)
            except Exception as exc:
                print("sd_live.expsnap_failed", str(exc)[:200], flush=True)
            try:   # data/all_book.json: checked every 30 minutes, rewritten only when a newer chain is stored
                all_book.maybe_start(now, all_st)
            except Exception as exc:
                print("sd_live.all_book_failed", str(exc)[:200], flush=True)
            try:   # 10:05, 12:05, 14:05, 15:45: main map next to test map -> Discord
                started = map_compare.maybe_start(now, cmp_st)
                if started:
                    print("sd_live.map_compare_started", started, flush=True)
            except Exception as exc:
                print("sd_live.map_compare_failed", str(exc)[:200], flush=True)
            print("sd_live.pass", now.strftime("%H:%M"), "%.1fs" % (time.time() - t0), flush=True)
        except Exception as exc:
            print("sd_live.failed", str(exc)[:200], flush=True)
        if a.once:
            return 0
        time.sleep(max(5.0, 60.0 - (time.time() - t0)))


if __name__ == "__main__":
    raise SystemExit(main())
