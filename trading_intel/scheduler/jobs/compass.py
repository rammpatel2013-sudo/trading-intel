"""compass - created 2026-11-20 (Macro view). Mithil 04:17 "build macro view now".

Steps (default all three):
  collect  vendors -> DB: daily bars for the cross-asset grid into equity_bars (the equity pipeline, FMP via
           CVForge); a grid name with less than a year of bars gets its history from 2023 once.
  auction  DB only: bars_1m (the chain bank's 1-minute bars) -> the auction columns of compass_daily (0076).
  build    DB only: equity_bars + greeks_snapshots (chain bank) + oi_chain_daily (Convex EOD ATM IV / walls,
           history since 06/2026) + finra_short_volume + the auction columns + tas_daily_flow + equity_stages +
           earnings_events -> compass_daily (one row per name, with the scanner hits incl. the convexity flags,
           volume shelves, dollar-volume rank and the signed option tape - compass/enrich.py, 0075), then scripts/cvxmap/data/compass.json + compass.html (cockpit Compass tab and
           http://192.168.1.211:8899/compass.html).
Run: python -m trading_intel.scheduler.jobs.compass [--day YYYY-MM-DD] [--steps collect,auction,build] [--force]
DSM "TI compass" Mon-Fri 16:35 and 18:50 (the second run adds the FINRA file and the Convex EOD IV):
    run_job.sh compass
Descriptors only (rule 4); maths in trading_intel/compass.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel import compass as C
from trading_intel.chain_bank import BANK_SOURCE, expiry_floor
from trading_intel.greeks.roots import plain_only_multi
from trading_intel.config import Settings, get_settings
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "compass.html"
RTH = (time(9, 30), time(16, 0))
PANEL_DAYS = 120
HIT_TOP = 15
YEAR_BARS = 250


def _f(x):  # noqa: ANN001, ANN202
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _r(x, n=4):  # noqa: ANN001, ANN202
    v = _f(x)
    return None if v is None else round(v, n)


def _prev_session(d: date) -> date:
    p = d - timedelta(days=1)
    for _ in range(10):
        if is_trading_session(p):
            return p
        p -= timedelta(days=1)
    return p


# ── collect ────────────────────────────────────────────────────────────
def collect(session: Session, settings: Settings, day: date) -> dict:
    from trading_intel.clients.equity_data import default_source
    from trading_intel.equity import parse, pipeline, store
    from trading_intel.memory.models_equity import EquityBar

    src = default_source(settings)
    n = dict(session.execute(select(EquityBar.symbol, func.count()).where(EquityBar.symbol.in_(C.GRID))
                             .group_by(EquityBar.symbol)).all())
    short = [s for s in C.GRID if n.get(s, 0) < YEAR_BARS]
    hist = 0
    if short:
        got = src.fetch_many(short, lambda s: src.bars(s, pipeline.HISTORY_START.isoformat()), label="compass_hist")
        for s, raw in got.items():
            hist += store.upsert(session, EquityBar, parse.bar_rows(s, raw), ["symbol", "date"], commit=False, chunk=2000)
        session.commit()
    fresh = pipeline.refresh_bars(session, src, [s for s in C.GRID if s not in short], day)
    return {"history_names": len(short), "history_rows": hist, "refresh_rows": fresh}


# ── auction ────────────────────────────────────────────────────────────
def _bars_day(session: Session, day: date, symbols: list[str] | None = None) -> pd.DataFrame:
    from trading_intel.market.prices import minute_bars   # 2026-12-13: one bar per minute (house source order)

    t0, t1 = datetime.combine(day, RTH[0]), datetime.combine(day, RTH[1])
    bars = minute_bars(session, symbols or None, t0, t1)
    df = pd.DataFrame([{"symbol": b["symbol"], "ts": b["ts"], "open": b["open"], "high": b["high"], "low": b["low"],
                        "close": b["close"], "volume": b["volume"], "source": b["src"]} for b in bars],
                      columns=["symbol", "ts", "open", "high", "low", "close", "volume", "source"])
    if df.empty:
        return df
    df["ts"] = pd.to_datetime(df["ts"])
    return df.sort_values(["symbol", "ts"])


AUC_TEXT = ("day_type", "open_vs_value", "close_vs_value", "poor_high", "poor_low")


def run_auction(session: Session, day: date, symbols: list[str] | None = None) -> dict:
    """bars_1m -> the auction columns of compass_daily (0076; was the auction_daily table). Upserts ONLY those
    columns, so the build step's columns on the same row are never touched (and vice versa)."""
    from trading_intel.equity.store import upsert
    from trading_intel.memory.models_compass import AUCTION_COLS, CompassDaily

    df = _bars_day(session, day, symbols)
    if df.empty:
        return {"names": 0}
    prev = _prev_session(day)
    prior = {r.symbol: {"val": r.val, "vah": r.vah} for r in session.execute(
        select(CompassDaily.symbol, CompassDaily.val, CompassDaily.vah)
        .where(CompassDaily.date == prev, CompassDaily.poc.is_not(None))).all()}
    rows = []
    for sym, g in df.groupby("symbol"):
        a = C.auction(g, prior.get(sym))
        if not a:
            continue
        rows.append({"symbol": sym, "date": day, "auc_minutes": a.get("n_minutes"), "auc_method": a.get("method"),
                     "tpo_poc": _f(a.get("tpo_poc")), "tpo_vah": _f(a.get("tpo_vah")), "tpo_val": _f(a.get("tpo_val")),
                     **{k: a[k] for k in AUC_TEXT}, **{col: _f(a[k]) for k, col in AUCTION_COLS.items()}})
    n = upsert(session, CompassDaily, rows, ["symbol", "date"])
    return {"names": n}


# ── build: loads ───────────────────────────────────────────────────────
def _universe(session: Session, day: date) -> list[str]:
    from trading_intel.memory.models import GreeksSnapshot
    from trading_intel.memory.models_equity import EquityMember

    try:
        mem = set(session.execute(select(EquityMember.symbol).where(EquityMember.end_date.is_(None))).scalars())
    except Exception:  # noqa: BLE001 - column naming differs in old schemas
        session.rollback()
        mem = set(session.execute(select(EquityMember.symbol)).scalars())
    bank = set(session.execute(select(GreeksSnapshot.symbol).where(
        GreeksSnapshot.source == BANK_SOURCE, GreeksSnapshot.ts >= datetime.combine(day, time(0)),
        GreeksSnapshot.ts < datetime.combine(day + timedelta(days=1), time(0))).distinct()).scalars())
    return sorted(set(C.GRID) | set(C.GROUP_OF) | mem | bank)  # GROUP_OF also holds the ETF board's 48


def _bars(session: Session, syms: list[str], day: date) -> dict[str, pd.DataFrame]:
    from trading_intel.memory.models_equity import EquityBar

    out: dict[str, list] = defaultdict(list)
    for i in range(0, len(syms), 500):
        part = syms[i:i + 500]
        for r in session.execute(select(EquityBar.symbol, EquityBar.date, EquityBar.close, EquityBar.high,
                                        EquityBar.low, EquityBar.volume)
                                 .where(EquityBar.symbol.in_(part), EquityBar.date <= day,
                                        EquityBar.date >= day - timedelta(days=400))
                                 .order_by(EquityBar.symbol, EquityBar.date)).all():
            out[r[0]].append(r[1:])
    return {s: pd.DataFrame(v, columns=["date", "close", "high", "low", "volume"]) for s, v in out.items()}


def _bank(session: Session, day: date) -> pd.DataFrame:
    """The chain bank's last run of each session (greeks_snapshots, source cvforge_bank), last ~13 months."""
    from trading_intel.memory.models import GreeksSnapshot

    since = datetime.combine(day - timedelta(days=400), time(0))
    end = datetime.combine(day + timedelta(days=1), time(0))
    ts = list(session.execute(select(GreeksSnapshot.ts).where(GreeksSnapshot.source == BANK_SOURCE,
                                                               GreeksSnapshot.ts >= since, GreeksSnapshot.ts < end)
                              .distinct()).scalars())
    last: dict[date, datetime] = {}
    for t in ts:
        t = t.replace(tzinfo=None)
        if t.date() not in last or t > last[t.date()]:
            last[t.date()] = t
    if not last:
        return pd.DataFrame()
    cols = ["symbol", "ts", "spot", "iv30", "iv90", "ts_30_90", "skew25_30", "put25_30", "call25_30", "gex_total", "gex_flip",
            "call_premium_usd", "put_premium_usd", "iv60", "skew25_60", "call_volume", "put_volume", "call_oi",
            "put_oi"]
    rows = session.execute(select(*[getattr(GreeksSnapshot, c) for c in cols])
                           .where(GreeksSnapshot.source == BANK_SOURCE, GreeksSnapshot.ts.in_(list(last.values())))).all()
    df = pd.DataFrame(rows, columns=cols)
    df["date"] = pd.to_datetime(df["ts"]).dt.tz_localize(None).dt.date if len(df) else []
    return df


def _skew_hist(session: Session, day: date) -> pd.DataFrame:
    """The one-time history pull's rows (compass_daily skew_src 'hist', jobs/skew_history.py) before ``day``,
    shaped like ``_bank`` so the ranks / charts read one series (0088, skew board)."""
    from trading_intel.memory.models_compass import CompassDaily as CD

    try:
        rows = session.execute(select(CD.symbol, CD.date, CD.iv30, CD.skew25, CD.iv60, CD.skew25_60)
                               .where(CD.skew_src == "hist", CD.date < day, CD.date >= day - timedelta(days=400))).all()
    except Exception:  # noqa: BLE001 - schema before 0088
        session.rollback()
        return pd.DataFrame()
    return pd.DataFrame(rows, columns=["symbol", "date", "iv30", "skew25_30", "iv60", "skew25_60"])


def merge_hist(bank_by: dict[str, pd.DataFrame], hist: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Add the history rows for sessions the bank does not have (the bank wins on a shared date). Pure (tested)."""
    if hist is None or hist.empty:
        return bank_by
    out = dict(bank_by)
    for s, h in hist.groupby("symbol"):
        b = out.get(s)
        if b is not None and len(b):
            h = h[~h["date"].isin(set(b["date"]))]
            if h.empty:
                continue
            m = pd.concat([b, h], ignore_index=True)
        else:
            m = h.copy()
        out[s] = m.sort_values("date").reset_index(drop=True)
    return out


def _own_vol(session: Session, day: date) -> pd.DataFrame:
    """2026-12-22: the owner's own rows (skew_src 'own', jobs/house_vol.py) up to and including ``day``."""
    from trading_intel.memory.models_compass import CompassDaily as CD

    cols = ["symbol", "date", "iv30", "skew25", "iv60", "skew25_60", "iv90", "ts_30_90", "put25_30", "call25_30", "iv_src",
            "vol_why"]
    try:
        rows = session.execute(select(*[getattr(CD, c) for c in cols]).where(
            CD.skew_src == "own", CD.date <= day, CD.date >= day - timedelta(days=400))).all()
    except Exception:  # noqa: BLE001 - schema before 0121
        session.rollback()
        rows = []
    return pd.DataFrame(rows, columns=cols).rename(columns={"skew25": "skew25_30"})


def overlay_own(bank_by: dict[str, pd.DataFrame], own: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Our own IV / skew (solved from prices) wins over the bank's on every date it exists; the bank's gamma, premium and
    volume columns stay. One series per name, so ranks and charts never mix two numbers for one day. Pure (tested)."""
    if own is None or own.empty:
        return bank_by
    vals = ["iv30", "skew25_30", "iv60", "skew25_60", "iv90", "ts_30_90", "put25_30", "call25_30"]
    out = dict(bank_by)
    for s, o in own.groupby("symbol"):
        b = out.get(s)
        o = o.set_index("date")[[*vals, "iv_src", "vol_why"]]
        if b is None or not len(b):
            m = o.reset_index()
            for c in ("gex_total", "gex_flip", "call_premium_usd", "put_premium_usd", "call_volume", "put_volume",
                      "call_oi", "put_oi", "spot"):
                m[c] = np.nan
        else:
            m = b.set_index("date")
            m = m.reindex(m.index.union(o.index))
            for c in [*vals, "iv_src", "vol_why"]:
                if c not in m:
                    m[c] = None if c in ("iv_src", "vol_why") else np.nan
                if c in vals:
                    m[c] = pd.to_numeric(m[c], errors="coerce").astype(float)
                    m.loc[o.index, c] = pd.to_numeric(o[c], errors="coerce").astype(float)
                else:
                    m[c] = m[c].astype(object)
                    m.loc[o.index, c] = o[c].astype(object)
            m = m.reset_index().rename(columns={"index": "date"})
        for c in vals:
            m[c] = pd.to_numeric(m[c], errors="coerce")
        m["symbol"] = s
        out[s] = m.sort_values("date").reset_index(drop=True)
    return out


def _convex_eod(session: Session, day: date) -> pd.DataFrame:
    from trading_intel.memory.models import OiChainDaily

    rows = session.execute(select(OiChainDaily.symbol, OiChainDaily.ts, OiChainDaily.atm_iv_30d,
                                  OiChainDaily.call_wall, OiChainDaily.put_wall)
                           .where(OiChainDaily.source.in_(("convex_eod", "cvforge_bank")), OiChainDaily.ts <= day,
                                  OiChainDaily.ts >= day - timedelta(days=400))).all()
    return pd.DataFrame(rows, columns=["symbol", "date", "iv", "call_wall", "put_wall"])


def _finra(session: Session, syms: list[str], day: date) -> dict[str, pd.DataFrame]:
    from trading_intel.memory.models_desk import FinraShortVolume

    out: dict[str, list] = defaultdict(list)
    for i in range(0, len(syms), 500):
        for r in session.execute(select(FinraShortVolume.symbol, FinraShortVolume.date, FinraShortVolume.short_volume,
                                        FinraShortVolume.total_volume)
                                 .where(FinraShortVolume.symbol.in_(syms[i:i + 500]), FinraShortVolume.date <= day,
                                        FinraShortVolume.date >= day - timedelta(days=100))
                                 .order_by(FinraShortVolume.symbol, FinraShortVolume.date)).all():
            out[r[0]].append(r[1:])
    return {s: pd.DataFrame(v, columns=["date", "short", "total"]) for s, v in out.items()}


def _auctions(session: Session, day: date) -> dict[str, list[dict]]:
    """Last ~3 weeks of auction columns per name from compass_daily, keyed as C.auction() returns them."""
    from trading_intel.memory.models_compass import AUCTION_COLS, CompassDaily

    cols = {"date": CompassDaily.date, **{k: getattr(CompassDaily, c) for k, c in AUCTION_COLS.items()},
            **{k: getattr(CompassDaily, k) for k in AUC_TEXT}}
    out: dict[str, list[dict]] = defaultdict(list)
    q = (select(CompassDaily.symbol, *cols.values())
         .where(CompassDaily.date <= day, CompassDaily.date >= day - timedelta(days=21), CompassDaily.poc.is_not(None))
         .order_by(CompassDaily.date))
    for r in session.execute(q).all():
        out[r[0]].append(dict(zip(cols, r[1:], strict=True)))
    return out


def _bank_walls(session: Session, day: date, syms: list[str] | None = None,
                closes: dict[str, float] | None = None) -> dict[str, dict]:
    """Call / put wall from the bank's last chain of the day - THE shared definition (greeks/wall_def.py): expiries
    within 60 days, call wall at or above the day's close (``closes``) and put wall at or below it - the same chain, rule and
    price as the owner wall_levels (2026-12-23). Once the owner has the day's row, every name shows that row, not this result."""
    from trading_intel.greeks import wall_def
    from trading_intel.memory.models import GreeksChain

    t0, t1 = datetime.combine(day, time(0)), datetime.combine(day + timedelta(days=1), time(0))
    last = session.execute(select(func.max(GreeksChain.ts)).where(GreeksChain.source == BANK_SOURCE,
                                                                   GreeksChain.ts >= t0, GreeksChain.ts < t1)).scalar()
    if last is None:
        return {}
    q = (select(GreeksChain.symbol, GreeksChain.root, GreeksChain.cp, GreeksChain.strike, GreeksChain.expiry,
                func.sum(GreeksChain.gxoi), func.sum(GreeksChain.oi), func.max(GreeksChain.spot),
                func.sum(GreeksChain.volume))
         .where(GreeksChain.source == BANK_SOURCE, GreeksChain.ts == last, GreeksChain.expiry >= expiry_floor(last),
                GreeksChain.expiry <= day + timedelta(days=60))
         .group_by(GreeksChain.symbol, GreeksChain.root, GreeksChain.cp, GreeksChain.strike, GreeksChain.expiry))
    if syms:
        q = q.where(GreeksChain.symbol.in_(syms))
    # 2026-12-10: plain root only (MOD1 next to MOD is a different deliverable); SPX keeps SPXW + SPXO summed.
    # 2026-12-11: merged with the one wall definition (walls ship) - the filter picks rows, wall_def does the rest.
    rows = session.execute(q).all()
    keep = plain_only_multi(pd.DataFrame([(r[0], r[1]) for r in rows], columns=["symbol", "root"])).index
    per: dict[str, list] = {}
    spots: dict[str, float] = {}
    for i in keep:
        s_, _root, cp, k, exp, g, oi, sp, vol = rows[i]
        per.setdefault(s_, []).append(wall_def.Raw(exp, k, cp, g, oi, vol or 0.0))
        if sp:
            spots[s_] = float(sp)
    out: dict[str, dict] = {}
    for s_, raw in per.items():
        res = wall_def.walls_from_rows(raw, spot=(closes or {}).get(s_) or spots.get(s_))
        d: dict = {}
        if res["call_wall"] is not None and (res["call_wall_gxoi"] or 0) > 0:
            d["call_wall"] = float(res["call_wall"])
        if res["put_wall"] is not None and (res["put_wall_gxoi"] or 0) > 0:
            d["put_wall"] = float(res["put_wall"])
        if d:
            out[s_] = d
    out.update(_owner_walls(session, day, syms))
    return out


def _owner_walls(session: Session, day: date, syms: list[str] | None = None) -> dict[str, dict]:
    """The 60-day walls stored by their owner for ``day`` (empty before the evening walls job)."""
    from trading_intel.memory.models import WallLevel as W

    try:
        rows = session.execute(select(W.symbol, W.call_wall, W.put_wall).where(
            W.ts == day, W.book == "eod", W.dte_max == 60, *([W.symbol.in_(syms)] if syms else []))).all()
    except Exception:  # noqa: BLE001 - schema before 0106
        session.rollback()
        return {}
    return {s: {"call_wall": c, "put_wall": p} for s, c, p in rows}


# ── build: one name ────────────────────────────────────────────────────
def name_row(sym: str, day: date, bars: pd.DataFrame | None, bank: pd.DataFrame | None, cvx: pd.DataFrame | None,
             fin: pd.DataFrame | None, auc: list[dict] | None, walls: dict | None) -> dict | None:
    """Everything the Compass knows about one name on ``day`` (None when there is no daily bar for the day)."""
    if bars is None or bars.empty or bars["date"].iloc[-1] != day:
        return None
    c = bars["close"].astype(float).to_numpy()
    r: dict = {"symbol": sym, "date": day, "grp": C.GROUP_OF.get(sym, "stock"), "close": float(c[-1]),
               "ret1": C.pct_ret(c, 1), "ret5": C.pct_ret(c, 5), "ret20": C.pct_ret(c, 20),
               "hv10": C.hv(c, 10), "hv30": C.hv(c, 30), "bb_pctb": C.bollinger_pctb(c)}
    # implied vol: the bank once it has 20 sessions, else Convex EOD ATM IV (cleaned), else realized
    ivs, src = None, None
    own_src = _own_src(bank, day)
    if bank is not None and len(bank) and (own_src or bank["iv30"].notna().sum() >= C.MIN_RANK_OBS):
        ivs, src = bank.set_index("date")["iv30"].dropna(), own_src or BANK_SOURCE
    elif cvx is not None and len(cvx) and cvx["iv"].notna().sum() >= 3:
        ivs, src = C.clean_iv(cvx.set_index("date")["iv"].dropna()), "convex_eod"
    elif bank is not None and len(bank) and bank["iv30"].notna().any():
        ivs, src = bank.set_index("date")["iv30"].dropna(), BANK_SOURCE
    if ivs is not None and len(ivs):
        ivs = ivs.sort_index()
        r["iv30"] = float(ivs.iloc[-1]) if ivs.index[-1] >= day - timedelta(days=4) else None
        prev = ivs[ivs.index < day]
        iv_prev = float(prev.iloc[-1]) if len(prev) else None
        hist = ivs[ivs.index > day - timedelta(days=365)]
        r["iv_rank"] = C.rank(hist.tolist(), r["iv30"])
    else:
        iv_prev, r["iv30"], r["iv_rank"] = None, None, None
    hv_prev = C.hv(c[:-1], 20)
    r["sigma_move"] = C.sigma_move(r["ret1"], iv_prev or hv_prev)
    r["iv_src"] = src if iv_prev else ("hv20" if hv_prev else None)
    r["carry"] = (r["iv30"] - r["hv10"]) if r.get("iv30") and r.get("hv10") else None
    if bank is not None and len(bank):
        b = bank.sort_values("date")
        t = b.iloc[-1] if b["date"].iloc[-1] == day else None
        if t is not None:
            r.update(ts_30_90=_f(t["ts_30_90"]), skew25=_f(t["skew25_30"]), gex=_f(t["gex_total"]),
                     gex_flip=_f(t["gex_flip"]), **{c: _f(t.get(c)) for c in ("iv90", "put25_30", "call25_30")})
            cp, pp = _f(t["call_premium_usd"]) or 0.0, _f(t["put_premium_usd"]) or 0.0
            r["prem_usd"] = cp + pp
            r["call_share"] = cp / (cp + pp) if cp + pp > 0 else None
            bb = b[b["call_premium_usd"].notna() | b["put_premium_usd"].notna()]   # bank rows only (not 'hist')
            past = (bb["call_premium_usd"].fillna(0) + bb["put_premium_usd"].fillna(0)).iloc[:-1].tail(20)
            r["prem_x20"] = (r["prem_usd"] / past.mean()) if len(past) >= 5 and past.mean() > 0 else None
            sk = b["skew25_30"].dropna()
            r["skew_rank"] = C.rank(sk.iloc[:-1].tail(250).tolist(), r["skew25"]) if len(sk) > 1 else None
            r["skew_chg5"] = (float(sk.iloc[-1] - sk.iloc[-6])) if len(sk) >= 6 else None
            r.update(skew_read(b, t, r.get("iv30")))
    if not r.get("call_wall") and cvx is not None and len(cvx):
        last = cvx.sort_values("date").iloc[-1]
        if last["date"] >= day - timedelta(days=4):          # never a stale wall
            r["call_wall"], r["put_wall"] = _f(last["call_wall"]), _f(last["put_wall"])
    if walls:
        r.update({k: v for k, v in walls.items() if v})
    if fin is not None and len(fin) and fin["date"].iloc[-1] == day:
        r["dark_ratio"], r["dark_z"] = C.dark_stats(fin["short"].tolist(), fin["total"].tolist())
    if auc:
        a = auc[-1] if auc[-1]["date"] == day else None
        if a:
            r.update({k: a[k] for k in ("vwap", "vwap_sd", "poc", "vah", "val", "day_type", "open_vs_value",
                                        "close_vs_value", "poor_high", "poor_low")})
        r["naked_pocs"] = C.naked_pocs(auc[-10:])
        r["balance3"] = C.balance(auc)
    r["flags"] = C.flags(r)
    return r


def _own_src(bank: pd.DataFrame | None, day: date) -> str | None:
    """'own_od' / 'own_cvx' when today's IV is our own (jobs/house_vol.py), else None."""
    if bank is None or not len(bank) or "iv_src" not in bank:
        return None
    x = bank.loc[bank["date"] == day, "iv_src"]
    return str(x.iloc[-1]) if len(x) and isinstance(x.iloc[-1], str) else None


def skew_read(b: pd.DataFrame, t: pd.Series, iv30: float | None) -> dict:
    """0088 skew board columns from the bank (+ history) frame ``b`` whose last row ``t`` is today: 60-day skew and
    its 1-year rank, IV60, 30-day skew as a share of IV30, 20-session average option contracts a day and today's
    open interest. Pure (tested)."""
    out: dict = {"skew25_60": _f(t.get("skew25_60")), "iv60": _f(t.get("iv60"))}
    s60 = b["skew25_60"].dropna() if "skew25_60" in b else pd.Series(dtype=float)
    out["skew_rank60"] = (C.rank(s60.iloc[:-1].tail(250).tolist(), out["skew25_60"])
                          if out["skew25_60"] is not None and len(s60) > 1 else None)
    sk = _f(t.get("skew25_30"))
    out["skew_pct"] = sk / iv30 if sk is not None and iv30 else None
    if "call_volume" in b and "put_volume" in b:
        v = (b["call_volume"].astype(float) + b["put_volume"].astype(float)).dropna().tail(20)
        out["opt_vol20"] = float(v.mean()) if len(v) else None
    ci, pi = _f(t.get("call_oi")), _f(t.get("put_oi"))
    out["opt_oi"] = (ci or 0.0) + (pi or 0.0) if ci is not None or pi is not None else None
    return out


# ── build: panel data (grid names + scanner hits) ──────────────────────
def _roll_hv(c: pd.Series, n: int) -> pd.Series:
    return np.log(c).diff().rolling(n).std() * math.sqrt(C.TRADING_DAYS)


def panel(sym: str, row: dict, bars: pd.DataFrame, bank: pd.DataFrame | None, cvx: pd.DataFrame | None,
          fin: pd.DataFrame | None, auc: list[dict] | None, term: list | None, gamma: dict | None) -> dict:
    b = bars.tail(PANEL_DAYS + 30).reset_index(drop=True)
    c = b["close"].astype(float)
    ma, sd = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    hv10, hv30, hv20 = _roll_hv(c, 10), _roll_hv(c, 30), _roll_hv(c, 20)
    dates = b["date"].tolist()
    iv = pd.Series(index=dates, dtype=float)
    if str(row.get("iv_src")).startswith((BANK_SOURCE, "own_")) and bank is not None and len(bank):
        iv = bank.set_index("date")["iv30"].reindex(dates)
    elif cvx is not None and len(cvx):
        iv = C.clean_iv(cvx.set_index("date")["iv"].dropna()).reindex(dates)
    ivp = iv.ffill().shift(1)
    vol_prev = ivp.where(ivp.notna(), hv20.shift(1).set_axis(dates))
    ret = c.pct_change().set_axis(dates)
    sm = ret / (vol_prev / math.sqrt(C.TRADING_DAYS))
    sk = bank.set_index("date")["skew25_30"].reindex(dates) if bank is not None and len(bank) else None
    dr = None
    if fin is not None and len(fin):
        f = fin.set_index("date")
        dr = (f["short"] / f["total"].where(f["total"] > 0)).reindex(dates)
    k = slice(-PANEL_DAYS, None)

    def L(s, n=4):  # noqa: ANN001, ANN202
        return [_r(x, n) for x in list(s)[k]]

    out = {"d": [str(x) for x in dates[k]], "c": L(c, 4), "bbu": L(ma + 2 * sd, 4), "bbl": L(ma - 2 * sd, 4),
           "ma": L(ma, 4), "hv10": L(hv10.set_axis(dates)), "hv30": L(hv30.set_axis(dates)), "iv": L(iv),
           "sm": L(sm, 3)}
    if sk is not None and sk.notna().any():
        out["sk"] = L(sk)
    if dr is not None and dr.notna().any():
        out["dr"] = L(dr)
    if auc:
        a = auc[-1]
        out["auc"] = {k2: (str(v) if isinstance(v, date) else _r(v, 4) if isinstance(v, float) else v)
                      for k2, v in a.items()}
    if term:
        out["term"] = term
    if gamma:
        out["gamma"] = gamma
    return out


def _term_gamma(session: Session, sym: str, day: date, spot: float | None) -> tuple[list, dict | None]:
    """From the bank's last chain of ``day``: ATM IV per expiry (today, ~1 week and ~1 month ago when banked)
    and call / put gamma x OI by strike (expiries within 45 days, strikes within 15% of spot)."""
    from trading_intel.memory.models import GreeksChain

    def last_ts(d: date):  # noqa: ANN202
        return session.execute(select(func.max(GreeksChain.ts)).where(
            GreeksChain.symbol == sym, GreeksChain.source == BANK_SOURCE,
            GreeksChain.ts >= datetime.combine(d - timedelta(days=3), time(0)),
            GreeksChain.ts < datetime.combine(d + timedelta(days=1), time(0)))).scalar()

    def chain(ts):  # noqa: ANN001, ANN202
        return pd.DataFrame(session.execute(select(GreeksChain.expiry, GreeksChain.strike, GreeksChain.cp,
                                                   GreeksChain.iv, GreeksChain.gxoi, GreeksChain.spot)
                                            .where(GreeksChain.symbol == sym, GreeksChain.source == BANK_SOURCE,
                                                   GreeksChain.ts == ts, GreeksChain.expiry >= expiry_floor(ts))).all(),
                            columns=["expiry", "strike", "cp", "iv", "gxoi", "spot"])

    term, gamma = [], None
    for label, d in (("now", day), ("1w", day - timedelta(days=7)), ("1m", day - timedelta(days=30))):
        ts = last_ts(d)
        if ts is None:
            continue
        ch = chain(ts)
        if ch.empty:
            continue
        s0 = _f(ch["spot"].median()) or spot
        if not s0:
            continue
        pts = []
        for exp, g in ch[(ch["iv"] > 0) & (ch["iv"] < 5)].groupby("expiry"):
            dte = (pd.Timestamp(exp).date() - ts.date()).days
            if dte < 1 or dte > 400:
                continue
            k = g.groupby("strike")["iv"].mean()
            if len(k) < 2 or not (k.index.min() <= s0 <= k.index.max()):
                continue
            pts.append([dte, round(float(np.interp(s0, k.index.to_numpy(float), k.to_numpy(float))), 4)])
        if pts:
            term.append({"label": label, "pts": sorted(pts)})
        if label == "now":
            near = ch[(pd.to_datetime(ch["expiry"]).dt.date <= day + timedelta(days=45))
                      & (ch["strike"].between(s0 * 0.85, s0 * 1.15))]
            if len(near):
                g = near.groupby(["strike", "cp"])["gxoi"].sum().unstack(fill_value=0.0)
                gamma = {"k": [float(x) for x in g.index], "c": [_r(x, 1) for x in g.get("C", pd.Series(0, g.index))],
                         "p": [_r(x, 1) for x in g.get("P", pd.Series(0, g.index))], "spot": s0}
    return term, gamma


def _posboard(session: Session, PB, s: str, r: dict, day: date, now, prev, bars, hist: dict,  # noqa: ANN001
              rich: bool) -> dict | None:
    """The positioning board for one name (compass/posboard.py) + the compass numbers its table shows."""
    pb = PB.board(now, prev, day, r.get("close"), PB.adv20(bars, day))
    if not pb:
        return None
    pb["flip"] = _r(r.get("gex_flip"), 4)
    pb["iv"] = {"iv30": _r(r.get("iv30")), "skew25": _r(r.get("skew25")), "iv_rank": _r(r.get("iv_rank")),
                "skew_rank": _r(r.get("skew_rank"))}
    pb["prem"] = {"usd": _r(r.get("prem_usd"), 0), "call_share": _r(r.get("call_share"), 3)}
    pb["z"] = {"gex": PB.zscore(hist.get("gex", []), _f(r.get("gex"))),
               "iv30": PB.zscore(hist.get("iv30", []), _f(r.get("iv30"))),
               "skew25": PB.zscore(hist.get("skew25", []), _f(r.get("skew25"))), "n": len(hist.get("gex", []))}
    if rich:
        try:
            pb["hm"] = PB.history(session, s, day, pb["spot"])
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            log.warning("compass.posboard_history_failed", symbol=s, error=str(exc)[:160])
    return pb


def _exchange_breadth(session: Session, day: date) -> dict | None:
    """NYSE + Nasdaq advancers / decliners for ``day`` (breadth_snapshots source nyse_nasdaq, written by
    exchange_breadth on the 18:xx breadth chain). None until that row exists (the 16:35 run reads the prior day's)."""
    from trading_intel.memory.models import BreadthSnapshot as B

    try:
        row = session.execute(select(B.ts, B.advancers, B.decliners).where(
            B.source == "nyse_nasdaq", B.ts <= day).order_by(B.ts.desc()).limit(1)).first()
    except Exception:  # noqa: BLE001 - an old schema without the row never stops the build
        session.rollback()
        return None
    if row is None or row[1] is None:
        return None
    return {"date": str(row[0]), "up": int(row[1]), "down": int(row[2] or 0)}


def _market_block(rows: list[dict], exch: dict | None = None) -> dict:
    """Market line under every board: S&P (SPX, else SPY) gamma + flip and today's up - down count of the stocks."""
    by = {r["symbol"]: r for r in rows}
    ref = by.get("SPX") or by.get("SPY") or {}
    st = [r.get("ret1") for r in rows if r.get("grp") == "stock" and r.get("ret1") is not None]
    return {"ref": ref.get("symbol"), "close": _r(ref.get("close"), 2), "gex": _r(ref.get("gex"), 2),
            "flip": _r(ref.get("gex_flip"), 2), "up": sum(1 for x in st if x > 0), "down": sum(1 for x in st if x < 0),
            "exch": exch}


def _plain(v):  # noqa: ANN001, ANN202
    """numpy scalar -> Python scalar (anything else unchanged)."""
    return v.item() if isinstance(v, np.generic) else v


def _blank(v) -> bool:  # noqa: ANN001
    return v is None or (isinstance(v, (str, list, tuple)) and len(v) == 0)


# ── build ──────────────────────────────────────────────────────────────
def build(session: Session, day: date, out_dir: Path | None = None) -> dict:
    from trading_intel.equity.store import upsert
    from trading_intel.memory.models_compass import COMPASS_FLOATS, CompassDaily

    syms = _universe(session, day)
    bars = _bars(session, syms, day)
    bank = _bank(session, day)
    bank_by = {s: g.sort_values("date").reset_index(drop=True) for s, g in bank.groupby("symbol")} if len(bank) else {}
    bank_by = merge_hist(bank_by, _skew_hist(session, day))   # 0088: 1-year skew / IV history for the ranks
    bank_by = overlay_own(bank_by, _own_vol(session, day))    # 2026-12-22: our own IV / skew first
    cvx = _convex_eod(session, day)
    cvx_by = {s: g.sort_values("date").reset_index(drop=True) for s, g in cvx.groupby("symbol")} if len(cvx) else {}
    fin = _finra(session, syms, day)
    auc = _auctions(session, day)
    walls = _bank_walls(session, day, closes={x: float(b["close"].iloc[-1]) for x, b in bars.items()
                                             if len(b) and b["date"].iloc[-1] == day})
    from trading_intel.compass import enrich as E   # 0075: shelves, $ volume, option tape, convexity flags

    tas, stages, earn = E.load_tas(session, day), E.load_stages(session, day), E.load_earnings(session, day)
    rows, full_levels = [], {}
    for s in syms:
        r = name_row(s, day, bars.get(s), bank_by.get(s), cvx_by.get(s), fin.get(s), auc.get(s), walls.get(s))
        if r:
            full_levels[s] = E.enrich(r, bars.get(s), tas.get(s), stages.get(s), earn.get(s), day)
            rows.append(r)
    stamp = eastern_now().replace(microsecond=0)
    db_rows = [{"symbol": r["symbol"], "date": day, "grp": r["grp"], "iv_src": r.get("iv_src"),
                "flags": ",".join(r["flags"])[:400], "computed_at": stamp, "dv_rank": r.get("dv_rank"),
                "dv_days": r.get("dv_days"), "dv_last_comp": r.get("dv_last_comp"),
                "skew_src": ("own" if str(r.get("iv_src")).startswith("own_") else
                             "bank" if r.get("skew25") is not None else None),
                **{k: _f(r.get(k)) for k in COMPASS_FLOATS}} for r in rows]
    # 0088: a name with no bank skew that day must not blank the one-time history's skew / IV60 on a re-run of a
    # past day - those rows go in their own batch without the skew columns
    keep_hist = ("skew25", "skew25_60", "iv60", "skew_src", "put25_30", "call25_30")
    with_sk = [x for x in db_rows if x.get("skew25") is not None]
    no_sk = [{k: v for k, v in x.items() if k not in keep_hist} for x in db_rows if x.get("skew25") is None]
    upsert(session, CompassDaily, with_sk, ["symbol", "date"])
    upsert(session, CompassDaily, no_sk, ["symbol", "date"])

    by = {r["symbol"]: r for r in rows}
    scanners = []
    for sid, (cat, title, meaning) in C.SCANNERS.items():
        hits = [r for r in rows if sid in r["flags"]]
        key = {"big_move": lambda r: -abs(r.get("sigma_move") or 0), "iv_high": lambda r: -(r.get("iv_rank") or 0),
               "iv_low": lambda r: r.get("iv_rank") or 0, "carry_rich": lambda r: -(r.get("carry") or 0),
               "carry_cheap": lambda r: r.get("carry") or 0, "term_inverted": lambda r: -(r.get("ts_30_90") or 0),
               "prem_surge": lambda r: -(r.get("prem_x20") or 0), "dark_spike": lambda r: -(r.get("dark_z") or 0),
               "dark_high_falling": lambda r: -(r.get("dark_z") or 0),
               "cx_up": lambda r: -(r.get("cx_score") or 0), "cx_down": lambda r: -(r.get("cx_score") or 0),
               "cx_rich": lambda r: -(r.get("cx_score") or 0), "cx_avoid": lambda r: -(r.get("cx_score") or 0),
               "near_wall": lambda r: min(abs((w or 1e9) / r["close"] - 1) for w in (r.get("call_wall"), r.get("put_wall"))),
               }.get(sid, lambda r: -(r.get("prem_usd") or 0))
        hits.sort(key=key)
        scanners.append({"id": sid, "cat": cat, "title": title, "meaning": meaning, "n": len(hits),
                         "hits": [r["symbol"] for r in hits[:HIT_TOP]]})
    # charts for EVERY name, one small file each (scripts/cvxmap/data/compass_p/<SYM>.json, fetched when a name is
    # opened); the bank's term structure + gamma by strike for the grid, the scanner hits and today's focus names
    rich = set(C.GRID) | {s for sc in scanners for s in sc["hits"]}
    try:
        from trading_intel import focus as _focus

        rich |= set(_focus.get_picks(session, day))
    except Exception:  # noqa: BLE001 - focus_names may not exist in an old schema
        session.rollback()
    folder = Path(out_dir or os.environ.get("DASH_DIR") or COCKPIT_DATA)
    pdir = folder / "compass_p"
    pdir.mkdir(parents=True, exist_ok=True)
    # 2026-11-30 (0t): positioning board for EVERY name with a bank chain - two bulk chain queries per run
    from trading_intel.compass import posboard as PB

    try:
        pb_now, pb_prev = PB.load_today(session, day)
        pb_hist = PB.compass_history(session, day)
    except Exception as exc:  # noqa: BLE001 - the board is an extra; the panels still get written
        session.rollback()
        log.warning("compass.posboard_load_failed", error=str(exc)[:160])
        pb_now = pb_prev = pd.DataFrame(columns=PB.COLS)
        pb_hist = {}
    now_by = {s: g for s, g in pb_now.groupby("symbol")} if len(pb_now) else {}
    prev_by = {s: g for s, g in pb_prev.groupby("symbol")} if len(pb_prev) else {}
    panels = boards = 0
    for s, r in by.items():
        try:
            term, gamma = (_term_gamma(session, s, day, r.get("close"))
                           if s in rich and bank_by.get(s) is not None else ([], None))
            pj = panel(s, r, bars[s], bank_by.get(s), cvx_by.get(s), fin.get(s), auc.get(s), term, gamma)
            pj["date"] = day.isoformat()
            pb = _posboard(session, PB, s, r, day, now_by.get(s), prev_by.get(s), bars.get(s), pb_hist.get(s, {}),
                           s in rich)
            if pb:
                pj["pb"] = pb
                boards += 1
            (pdir / f"{s.replace('/', '_')}.json").write_text(json.dumps(pj, separators=(",", ":"), default=str),
                                                              encoding="utf-8")
            panels += 1
        except Exception as exc:  # noqa: BLE001 - one bad panel never blanks the page
            log.warning("compass.panel_failed", symbol=s, error=str(exc)[:160])
    keep = ("grp", "close", "ret1", "ret5", "ret20", "sigma_move", "hv10", "hv30", "iv30", "iv_rank", "iv_src",
            "carry", "ts_30_90", "skew25", "skew_rank", "bb_pctb", "dark_ratio", "dark_z", "prem_usd", "prem_x20",
            "call_share", "gex", "gex_flip", "call_wall", "put_wall", "vwap", "poc", "vah", "val", "day_type",
            "open_vs_value", "close_vs_value", "flags", "vp_poc_3m", "vp_val_3m", "vp_vah_3m", "vp_poc_1y",
            "vp_where", "dv_usd", "dv_rank", "dv_x20", "tas_prem_usd", "tas_buy_pct", "tas_net_delta_usd",
            "tas_net_cp_usd", "stage_code", "wstage", "mrs", "cx_score")
    # numpy scalars -> plain Python first: `np.float64(x) in (None, [], "")` compares with [] and raises "truth value
    # of an empty array is ambiguous" (11/30 16:35 + 18:50 failures - the first night with bank IV, so the
    # convexity score (a numpy float) reached this dict)
    names = {r["symbol"]: {k: (_r(v, 4) if isinstance(v, float) else v) for k in keep
                           if not _blank(v := _plain(r.get(k)))} for r in rows}
    cov = {"names": len(rows), "own_iv": sum(1 for r in rows if str(r.get("iv_src")).startswith("own_")), "bank_iv": sum(1 for r in rows if r.get("iv_src") == BANK_SOURCE),
           "convex_iv": sum(1 for r in rows if r.get("iv_src") == "convex_eod"),
           "iv_rank": sum(1 for r in rows if r.get("iv_rank") is not None),
           "dark": sum(1 for r in rows if r.get("dark_ratio") is not None),
           "auction": sum(1 for r in rows if r.get("poc") is not None),
           "tas": sum(1 for r in rows if r.get("tas_prem_usd") is not None),
           "stage": sum(1 for r in rows if r.get("wstage") is not None),
           "shelves": sum(1 for r in rows if r.get("vp_poc_3m") is not None),
           "bank_days": int(bank["date"].nunique()) if len(bank) else 0}
    out = {"v": 2, "date": day.isoformat(), "generated": stamp.isoformat(), "groups": C.GROUPS,
           "scanners": scanners, "names": names, "coverage": cov, "levels": E.levels_block(rows, full_levels),
           "market": _market_block(rows, _exchange_breadth(session, day)),
           "note": "Descriptive, not signals. sigma-move = today's move / (yesterday's IV30 / sqrt 252); HV20 "
                   "when no IV. IV rank = share of the past year's IV30 at or below today's (needs 20 sessions). "
                   "Dark ratio = FINRA off-exchange short volume / total (mostly market makers filling buys)."}
    tmp = folder / "compass.json.tmp"
    tmp.write_text(json.dumps(out, separators=(",", ":"), default=str), encoding="utf-8")
    os.replace(tmp, folder / "compass.json")
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "compass.html")
    return {"rows": len(rows), "panels": panels, "boards": boards, **cov}


def run(session: Session, settings: Settings | None = None, day: date | None = None,
        steps=("collect", "auction", "build"), force: bool = False, out_dir: Path | None = None) -> dict:  # noqa: ANN001
    settings = settings or get_settings()
    day = day or eastern_now().date()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="compass")
    if not force and not is_trading_session(day):
        bound.info("compass.skip", reason="not_a_trading_session")
        return {"skipped": "not_a_trading_session"}
    out: dict = {}
    errors = []
    for step, fn in (("collect", lambda: collect(session, settings, day)), ("auction", lambda: run_auction(session, day)),
                     ("build", lambda: build(session, day, out_dir))):
        if step not in steps:
            continue
        try:
            out[step] = fn()
        except Exception as exc:  # noqa: BLE001 - a failed collect never stops the build
            session.rollback()
            # where it broke (file:line of the innermost frame) - 11/30 failed with only the message
            tb = exc.__traceback__
            while tb is not None and tb.tb_next is not None:
                tb = tb.tb_next
            at = f" @ {tb.tb_frame.f_code.co_filename.rsplit('/', 1)[-1]}:{tb.tb_lineno}" if tb is not None else ""
            log.error("compass.step_failed", step=step, exc_info=True)
            errors.append(f"{step}: {type(exc).__name__}: {str(exc)[:200]}{at}")
    out["errors"] = errors
    (bound.info if not errors else bound.error)("compass.done", **{k: v for k, v in out.items() if k != "collect"})
    try:
        from trading_intel.scheduler import track

        track.report(rows_attempted=(out.get("build") or {}).get("names"), rows_written=(out.get("build") or {}).get("rows"))
    except Exception:  # noqa: S110 - bookkeeping only
        pass
    return out


def main(argv: list[str] | None = None) -> int:
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="compass")
    ap.add_argument("--day")
    ap.add_argument("--steps", default="collect,auction,build")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    s = get_settings()
    with make_session_factory(s)() as session:
        day = date.fromisoformat(a.day) if a.day else eastern_now().date()
        res = run(session, s, day, tuple(a.steps.split(",")), a.force)
        if "build" in res:                       # 2026-12-26: the tables built from these numbers, once they are final
            from trading_intel.scheduler.jobs.house_vol import after_compass

            res["follow"] = after_compass(session, day, s)
            res["errors"] += [f"{k}: {v}" for k, v in res["follow"].items() if str(v).startswith("failed")]
    print(json.dumps(res, default=str))
    return 1 if res.get("errors") else 0


if __name__ == "__main__":
    sys.exit(main())
