"""whale_board_load.py - created 2026-12-10 (split from whale_board_data.py to keep modules under 400 lines).

Read-only DB loaders for the cockpit "Whales" tab: position-book sightings, player names, the day's big SPX / SPXW tape
prints, end-of-day chain rows (open interest, IV, Convex day buy / sell volume) and OptionsDepth 0DTE position change.
No vendor calls, no writes.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import bindparam, text

from trading_intel.timeutils import is_trading_session

ROOTS = ("SPX", "SPXW")
CHAIN_SOURCES = ("convex_eod", "convex_eod_set")
CVX_SOURCES = ("cvx_full", "cvx_full_set")


def sessions(lo: date, hi: date) -> list[date]:
    out, d = [], lo
    while d <= hi:
        if is_trading_session(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _f(v) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _d(v) -> date | None:
    """DATE from the driver (Postgres gives date, SQLite a string)."""
    if v is None or isinstance(v, date) and not isinstance(v, datetime):
        return v
    if isinstance(v, datetime):
        return v.date()
    return date.fromisoformat(str(v)[:10])


def _ts(v) -> datetime | None:
    if v is None or isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v))

def line_key(d: date, exp: date, cp: str, dear: float, cheap: float | None) -> str:
    return f"{d.isoformat()}|{exp.isoformat()}|{cp}|{dear:g}|{'' if cheap is None else f'{cheap:g}'}"


# ------------------------------------------------------------------ loaders
def load_sightings(s, lo: date) -> list[dict]:
    rows = s.execute(text(
        "SELECT date, player_slug, structure, cp, expiry, strike, strike2, dte, otm_pct, lots, side, action, "
        "premium_usd, clips, fingerprint FROM flow_player_sightings WHERE date >= :lo "
        "AND player_slug NOT LIKE 'habit-%' ORDER BY date"), {"lo": lo})
    cols = ("date", "player_slug", "structure", "cp", "expiry", "strike", "strike2", "dte", "otm_pct", "lots", "side",
            "action", "premium_usd", "clips", "fingerprint")
    out = []
    for r in rows:
        x = dict(zip(cols, r, strict=False))
        x["date"], x["expiry"] = _d(x["date"]), _d(x["expiry"])
        out.append(x)
    return out


def load_names(s) -> dict[str, str]:
    try:
        return {slug: name for slug, name in s.execute(text("SELECT slug, name FROM flow_players")) if name}
    except Exception:  # noqa: BLE001 - a missing table only loses the names
        s.rollback()
        return {}


def day_prints(s, d: date, legs: set[tuple], roots: tuple = ROOTS) -> dict[tuple, list[dict]]:
    """tas_prints of the given (expiry, strike, cp) legs on day d, one family's roots (default SPX)."""
    if not legs:
        return {}
    exps = sorted({e for e, _, _ in legs})
    rows = s.execute(text(
        "SELECT expiry, strike, cp, side, quote_loc, size, price, ts FROM tas_prints WHERE trade_date = :d "
        "AND root IN :roots AND expiry IN :exps").bindparams(bindparam("roots", expanding=True),
                                                             bindparam("exps", expanding=True)),
        {"d": d, "roots": list(roots), "exps": exps})
    out: dict[tuple, list[dict]] = defaultdict(list)
    for e, k, cp, side, ql, size, px, ts in rows:
        key = (_d(e), float(k), cp)
        if key in legs:
            out[key].append({"side": side, "quote_loc": ql, "size": size, "price": px, "ts": _ts(ts)})
    return out


def chain_rows(s, d0: date, d1: date, legs: set[tuple], symbol: str = "SPX", oi_src: tuple = CHAIN_SOURCES,
               cvx_src: tuple = CVX_SOURCES) -> dict[tuple, dict]:
    """oi_chain_eod rows d0..d1 for the legs: {(day, expiry, strike, cp): {oi, iv, vb, vs}} (SPX: AM + PM roots summed).
    oi_src rows give OI + IV, cvx_src rows Convex's day buy / sell volume (one source may be both)."""
    if not legs or not symbol or not (oi_src or cvx_src):
        return {}
    exps = sorted({e for e, _, _ in legs})
    rows = s.execute(text(
        "SELECT ts, source, expiry, strike, cp, oi, iv, vol_buy, vol_sell FROM oi_chain_eod WHERE symbol = :sym "
        "AND ts >= :a AND ts < :b AND source IN :src AND expiry IN :exps").bindparams(
            bindparam("src", expanding=True), bindparam("exps", expanding=True)),
        {"a": datetime.combine(d0, datetime.min.time()), "b": datetime.combine(d1 + timedelta(days=1), datetime.min.time()),
         "src": sorted({*oi_src, *cvx_src}), "exps": exps, "sym": symbol})
    out: dict[tuple, dict] = {}
    for ts, src, e, k, cp, oi, iv, vb, vs in rows:
        e = _d(e)
        if (e, float(k), cp) not in legs:
            continue
        r = out.setdefault((_ts(ts).date(), e, float(k), cp), {"oi": 0.0, "iv": None, "vb": 0.0, "vs": 0.0, "cvx": False})
        if src in oi_src:
            r["oi"] += float(oi or 0)
            if iv and (r["iv"] is None or src == "convex_eod_set"):
                r["iv"] = float(iv)
        if src in cvx_src:
            if not oi_src and iv and r["iv"] is None:
                r["iv"] = float(iv)
            r["vb"] += float(vb or 0)
            r["vs"] += float(vs or 0)
            r["cvx"] = True
    return out


def od_change(s, d: date, cp: str, strikes: list[float]) -> dict[float, float]:
    """OptionsDepth customer position change (latest current - open) at strikes on 0DTE day d."""
    try:
        rows = s.execute(text(
            "SELECT strike, open_pos, current_pos, as_of FROM od_positions WHERE expiry = :d AND chart = :c "
            "ORDER BY as_of"), {"d": d, "c": cp}).all()
    except Exception:  # noqa: BLE001 - table missing on an old DB
        s.rollback()
        return {}
    out = {}
    for k, op, cur, _ in rows:
        if float(k) in strikes and op is not None and cur is not None:
            out[float(k)] = float(cur) - float(op)
    return out


def tape_prints(s, d: date, fams: dict[str, dict]) -> dict[str, list[dict]]:
    """Day d's prints of every family at or above its own smallest print ({family: [print]}), one query."""
    if not fams:
        return {}
    root_fam = {r: f for f, c in fams.items() for r in c["roots"]}
    floor = min(c["floor"] for c in fams.values())
    rows = s.execute(text(
        "SELECT ts, root, expiry, strike, cp, side, quote_loc, size, price, spot FROM tas_prints WHERE trade_date = :d "
        "AND root IN :roots AND size >= :fl ORDER BY ts").bindparams(bindparam("roots", expanding=True)),
        {"d": d, "roots": sorted(root_fam), "fl": floor}).all()
    out: dict[str, list[dict]] = defaultdict(list)
    for ts, root, e, k, cp, side, ql, size, px, spot in rows:
        f = root_fam.get(root)
        if f is None or float(size or 0) < fams[f]["floor"]:
            continue
        out[f].append({"ts": _ts(ts), "root": root, "expiry": _d(e), "strike": float(k), "cp": cp, "side": side,
                       "quote_loc": ql, "size": float(size or 0), "price": float(px or 0), "spot": _f(spot)})
    return out


def last_spots(s, d: date, fams: dict[str, dict]) -> dict[str, float]:
    """Underlying price at each family's last print on day d (or the latest day before it with prints)."""
    root_fam = {r: f for f, c in fams.items() for r in c["roots"]}
    if not root_fam:
        return {}
    last = s.execute(text("SELECT max(trade_date) FROM tas_prints WHERE trade_date <= :d"), {"d": d}).scalar()
    if last is None:
        return {}
    rows = s.execute(text(
        "SELECT t.root, t.spot FROM tas_prints t JOIN (SELECT root, max(ts) AS m FROM tas_prints WHERE trade_date = :d "
        "AND root IN :roots AND spot > 0 GROUP BY root) x ON t.root = x.root AND t.ts = x.m "
        "WHERE t.trade_date = :d AND t.spot > 0").bindparams(bindparam("roots", expanding=True)),
        {"d": _d(last), "roots": sorted(root_fam)}).all()
    out: dict[str, float] = {}
    for root, spot in rows:
        out[root_fam[root]] = float(spot)
    return out
