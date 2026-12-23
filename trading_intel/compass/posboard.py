"""Positioning board for the Compass per-name panel (2026-11-30, build-queue 0t; spec claude/positioning-card-20261130.md).

Mithil's shared gexstream-style card rebuilt on our own data: a strike ladder of net gamma in SHARES PER $1 move
(calls +, puts - : an ASSUMED sign, we never know the real dealer side), dots = open interest added overnight per
strike, the biggest bars scaled to % of average daily volume (Lakha 10% rule: below 10% a "wall" is too small to
hold price) and a net / gross gamma gate (low = levels are not load-bearing, read the chart instead). Right side:
the RATIO / NET table with sigma vs the name's own recent history, and two heatmaps (net gamma by price level x
day, IV by moneyness x day).

DB rules: no new table, no new pull. Reads greeks_chain (source cvforge_bank) - ONE bulk query per run for the
latest chain of every name and one for the session before (OI added), plus a short per-name history query only for
the names that already get full charts (grid + scanner hits + focus picks). Writes nothing to the DB; the board
rides in the per-name panel file compass_p/<SYM>.json. Descriptor only (rule 4).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.chain_bank import BANK_SOURCE as BANK  # noqa: E402 - "cvforge_bank", one spelling
from trading_intel.greeks.roots import plain_only, plain_only_multi  # noqa: E402
SHARES = 100.0            # gxoi x 100 = shares per $1 move (one contract = 100 shares)
MAX_DTE = 45
BAND = 0.15               # strikes within +-15% of spot
LADDER_ROWS = 40
WALL_PCT_ADV = 10.0       # Lakha rule
HM_DAYS = 20
HM_LEVELS = 25
IV_POINTS = (-0.15, -0.12, -0.09, -0.06, -0.03, 0.0, 0.03, 0.06, 0.09, 0.12, 0.15)
COLS = ["symbol", "expiry", "strike", "cp", "oi", "iv", "gxoi", "spot"]


def _last_chains(session: Session, start: datetime, end: datetime, syms: list[str] | None = None) -> pd.DataFrame:
    """Each name's LAST bank chain with ts in [start, end). The run times come from the snapshot table (source
    cvforge_bank: one row per name per run, same ts as the chain rows), restricted to the runs that filed chains
    (10:05 + close since batch5), so the big chain table is only read for the (symbol, ts) pairs we need."""
    from sqlalchemy import tuple_

    from trading_intel.memory.models import GreeksChain as G
    from trading_intel.memory.models import GreeksSnapshot as S

    from trading_intel.chain_bank import chain_run_ts, expiry_floor

    runs = chain_run_ts(session, start, end, syms or ())    # 2026-12-01 batch5: only runs that filed chains (10:05 + close)
    if not runs:
        return pd.DataFrame(columns=COLS)
    q = select(S.symbol, func.max(S.ts)).where(S.source == BANK, S.ts.in_(runs))
    if syms:
        q = q.where(S.symbol.in_(syms))
    pairs = [(s, t) for s, t in session.execute(q.group_by(S.symbol)).all() if t is not None]
    parts = []
    by_floor: dict[date, list] = defaultdict(list)          # 2026-12-23: a closing pull drops what expired that day
    for p in pairs:
        by_floor[expiry_floor(p[1])].append(p)
    for floor, part in [(f, ps[i:i + 400]) for f, ps in by_floor.items() for i in range(0, len(ps), 400)]:
        cq = (select(G.symbol, G.expiry, G.strike, G.cp, G.oi, G.iv, G.gxoi, G.spot, G.root)
              .where(G.source == BANK, tuple_(G.symbol, G.ts).in_(part), G.expiry >= floor,
                     G.expiry <= end.date() + timedelta(days=MAX_DTE)))
        parts += session.execute(cq).all()
    # 2026-12-10: plain root only (MOD1 next to MOD is a different deliverable)
    return plain_only_multi(pd.DataFrame(parts, columns=[*COLS, "root"])).drop(columns="root")


def load_today(session: Session, day: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(latest chain of ``day`` per name, the last chain before ``day`` per name) - two bulk queries."""
    t0 = datetime.combine(day, time(0))
    now = _last_chains(session, t0 - timedelta(days=3), t0 + timedelta(days=1))
    prev = _last_chains(session, t0 - timedelta(days=6), t0)
    prev = prev[prev["symbol"].isin(set(now["symbol"]))] if len(now) else prev
    return now, prev


def _friday(day: date) -> date:
    return day + timedelta(days=(4 - day.weekday()) % 7)


def _side(sub: pd.DataFrame, col: str) -> pd.DataFrame:
    g = sub.assign(**{col: sub[col].astype(float)}).groupby(["strike", "cp"])[col].sum().unstack(fill_value=0.0)
    for c in ("C", "P"):
        if c not in g:
            g[c] = 0.0
    return g


def _ladder(ch: pd.DataFrame, prev: pd.DataFrame | None, spot: float, adv: float | None) -> dict | None:
    if ch.empty:
        return None
    gam = _side(ch, "gxoi") * SHARES
    oi = _side(ch, "oi")
    add = None
    if prev is not None and len(prev):
        p = prev[prev["expiry"].isin(set(ch["expiry"]))]
        if len(p):
            add = oi.sub(_side(p, "oi").reindex(oi.index, fill_value=0.0), fill_value=0.0)
    net = gam["C"] - gam["P"]
    keep = sorted(net.index, key=lambda k: abs(k - spot))[:LADDER_ROWS]
    rows = []
    for k in sorted(keep, reverse=True):
        r = {"k": float(k), "n": round(float(net[k]))}
        if add is not None and k in add.index:
            c, p = float(add.loc[k, "C"]), float(add.loc[k, "P"])
            if c:
                r["ac"] = round(c)
            if p:
                r["ap"] = round(p)
        rows.append(r)
    gross_c, gross_p = float(gam["C"].sum()), float(gam["P"].sum())
    gross = gross_c + gross_p
    pos_k, neg_k = net.idxmax(), net.idxmin()
    co_k, po_k = oi["C"].idxmax(), oi["P"].idxmax()

    def pct_adv(v: float) -> float | None:   # shares per $1 x a 1% move, as % of a normal day's volume
        return None if not adv else round(abs(v) * spot * 0.01 / adv * 100.0, 2)

    above = float(net[(net.index > spot) & (net.index <= spot * 1.02)].sum())
    below = float(net[(net.index < spot) & (net.index >= spot * 0.98)].sum())
    out = {
        "rows": rows, "net": round(float(net.sum())), "gross": round(gross),
        "gex_ratio": round(gross_c / gross, 3) if gross else None,
        "net_gross": round(abs(float(net.sum())) / gross, 3) if gross else None,
        "pos": {"k": float(pos_k), "v": round(float(net[pos_k])), "pct_adv": pct_adv(float(net[pos_k]))},
        "neg": {"k": float(neg_k), "v": round(float(net[neg_k])), "pct_adv": pct_adv(float(net[neg_k]))},
        "call_oi": {"k": float(co_k), "v": int(oi.loc[co_k, "C"])},
        "put_oi": {"k": float(po_k), "v": int(oi.loc[po_k, "P"])},
        "convexity": round(above - below),
    }
    if add is not None:
        ca, pa = float(add["C"].clip(lower=0).sum()), float(add["P"].clip(lower=0).sum())
        out["flow"] = {"call_added": round(ca), "put_added": round(pa), "net": round(ca - pa),
                       "ratio": round(ca / (ca + pa), 3) if ca + pa else None}
    return out


def board(sym_now: pd.DataFrame, sym_prev: pd.DataFrame | None, day: date, spot: float | None,
          adv: float | None) -> dict | None:
    """The two ladders (this week / all <= 45 days) + their stats for one name's latest bank chain."""
    if sym_now is None or sym_now.empty:
        return None
    ch = sym_now.copy()
    ch["expiry"] = pd.to_datetime(ch["expiry"]).dt.date
    s0 = float(ch["spot"].median()) if ch["spot"].notna().any() else None
    s0 = s0 or spot
    if not s0:
        return None
    ch = ch[(ch["expiry"] >= day) & (ch["strike"].between(s0 * (1 - BAND), s0 * (1 + BAND)))]
    ch = ch.fillna({"gxoi": 0.0, "oi": 0.0})
    if ch.empty:
        return None
    pv = None
    if sym_prev is not None and len(sym_prev):
        pv = sym_prev.copy()
        pv["expiry"] = pd.to_datetime(pv["expiry"]).dt.date
        pv = pv.fillna({"oi": 0.0})
    exps = sorted(set(ch["expiry"]))
    wk_end = _friday(day)
    wk = [e for e in exps if e <= wk_end] or exps[:1]
    out = {"spot": round(s0, 4), "adv": round(adv) if adv else None, "wall_pct": WALL_PCT_ADV,
           "week": _ladder(ch[ch["expiry"].isin(wk)], pv, s0, adv), "all": _ladder(ch, pv, s0, adv),
           "week_exp": [str(wk[0]), str(wk[-1])], "all_exp": [str(exps[0]), str(exps[-1])]}
    return out if out["all"] else None


def adv20(bars: pd.DataFrame | None, day: date) -> float | None:
    if bars is None or bars.empty or "volume" not in bars:
        return None
    v = bars[bars["date"] <= day]["volume"].dropna().astype(float).tail(20)
    return float(v.mean()) if len(v) >= 10 and v.mean() > 0 else None


def zscore(hist: list[float], v: float | None) -> float | None:
    h = [x for x in hist if x is not None and np.isfinite(x)]
    if v is None or len(h) < 10:
        return None
    sd = float(np.std(h))
    return None if sd <= 0 else round((v - float(np.mean(h))) / sd, 1)


def compass_history(session: Session, day: date) -> dict[str, dict[str, list[float]]]:
    """Last ~20 sessions of gex / iv30 / skew25 per name from compass_daily (one query) for the sigma column."""
    from trading_intel.memory.models_compass import CompassDaily as C

    out: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    q = (select(C.symbol, C.gex, C.iv30, C.skew25).where(C.date < day, C.date >= day - timedelta(days=32))
         .order_by(C.date))
    for s, g, iv, sk in session.execute(q).all():
        for k, v in (("gex", g), ("iv30", iv), ("skew25", sk)):
            if v is not None:
                out[s][k].append(float(v))
    return out


def history(session: Session, sym: str, day: date, spot: float) -> dict | None:
    """Heatmaps for one name: net gamma (shares per $1) by price level x day, and IV by moneyness x day, from the
    bank's last chain of each of the last ~20 sessions (2 queries)."""
    from trading_intel.memory.models import GreeksChain as G

    start = datetime.combine(day - timedelta(days=HM_DAYS * 7 // 5 + 4), time(0))
    end = datetime.combine(day + timedelta(days=1), time(0))
    from trading_intel.memory.models import GreeksSnapshot as S

    from trading_intel.chain_bank import chain_run_ts, expiry_floor

    with_chain = set(chain_run_ts(session, start, end, [sym]))   # 2026-12-01 batch5: 10:05 + close runs only
    runs = [t for t in session.execute(select(S.ts).where(S.symbol == sym, S.source == BANK, S.ts >= start,
                                                          S.ts < end)).scalars().all() if t in with_chain]
    last: dict[date, datetime] = {}
    for t in runs:
        if t.date() not in last or t > last[t.date()]:
            last[t.date()] = t
    ts = sorted(last.values())[-HM_DAYS:]
    if len(ts) < 2:
        return None
    df = pd.DataFrame(session.execute(select(G.ts, G.expiry, G.strike, G.cp, G.iv, G.gxoi, G.root).where(
        G.symbol == sym, G.source == BANK, G.ts.in_(ts))).all(), columns=["ts", "expiry", "strike", "cp", "iv", "gxoi", "root"])
    df = plain_only(df, sym).drop(columns="root")   # 2026-12-10: plain root only
    if df.empty:
        return None
    lv = np.linspace(spot * (1 - BAND), spot * (1 + BAND), HM_LEVELS)
    step = lv[1] - lv[0]
    days, gz, ivz = [], [], []
    for t, g in df.groupby("ts"):
        d0 = t.date()
        g = g.assign(expiry=pd.to_datetime(g["expiry"]).dt.date)
        near = g[(g["expiry"] >= expiry_floor(t)) & (g["expiry"] <= d0 + timedelta(days=MAX_DTE))]
        sign = np.where(near["cp"] == "C", 1.0, -1.0)
        idx = np.round((near["strike"].to_numpy(float) - lv[0]) / step).astype(int)
        col = np.zeros(HM_LEVELS)
        ok = (idx >= 0) & (idx < HM_LEVELS)
        np.add.at(col, idx[ok], (near["gxoi"].fillna(0).to_numpy(float) * SHARES * sign)[ok])
        days.append(str(d0)[5:])
        gz.append([round(float(x)) for x in col])
        ivz.append(_iv_smile(g, d0, spot))
    return {"days": days, "lv": [round(float(x), 2) for x in lv], "g": gz,
            "ivx": list(IV_POINTS), "iv": ivz}


def _iv_smile(g: pd.DataFrame, d0: date, spot: float) -> list[float | None]:
    """IV at each moneyness point on the expiry nearest 30 days (puts below spot, calls above)."""
    g = g[(g["iv"] > 0) & (g["iv"] < 5)]
    exps = sorted({e for e in g["expiry"] if (e - d0).days >= 7})
    if not exps:
        return [None] * len(IV_POINTS)
    e = min(exps, key=lambda x: abs((x - d0).days - 30))
    one = g[g["expiry"] == e]
    out = []
    for m in IV_POINTS:
        k = spot * (1 + m)
        side = one[one["cp"] == ("P" if m < 0 else "C")].groupby("strike")["iv"].mean()
        if len(side) < 2 or not (side.index.min() <= k <= side.index.max()):
            out.append(None)
            continue
        out.append(round(float(np.interp(k, side.index.to_numpy(float), side.to_numpy(float))) * 100, 1))
    return out
