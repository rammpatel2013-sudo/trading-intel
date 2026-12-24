"""Chain bank (2026-11-20): every option of every optionable name, once a day after the close (hourly until 2026-12-23).

Mithil 2026-11-20: "pull 1500 stock or all SPX n QQQ symbol and key etf ... all option and price, volume
data" -> "remember our foundational database. everything has to go through this" -> "u can build with
focus on database foundational and one source of truth" -> "all. i have enough space".

Owner tables (schema contract, one owner per concept; nothing written outside Postgres):
  greeks_chain      every contract, every run, source = BANK_SOURCE (+ root, spot, day VWAP / close)
  greeks_snapshots  one row per name per run, source = BANK_SOURCE: the house totals (same maths as the
                    CVForge sector rows: compute_exposures + gex_flip + positioning_extras) + IV30/IV90,
                    term, 25-delta skew, call/put OI, call/put $ premium
  bars_1m           1-minute OHLCV, source 'fmp' (the same rows flow_bank writes -> one truth, upsert)
Readers that never filtered source keep today's behaviour by excluding BANK_SOURCE (rule 9).
This module = the pure parts. Descriptors only (rule 4); no AI (rule 7).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from trading_intel.greeks.roots import plain_only
from trading_intel.timeutils import session_close

BANK_SOURCE = "cvforge_bank"
# 2026-11-20 focus names: Mithil's up-to-4 picks a day, live from ConvexValue (0-7 DTE), every 5 minutes
FOCUS_SOURCE = "convex_focus"
# rows the older readers never saw: they read only the sources they were built on (schema rule 9)
SIDE_SOURCES = (BANK_SOURCE, FOCUS_SOURCE)
INDEXES = ("SPX", "NDX", "RUT", "VIX", "XSP")
# cross-asset ETFs for the Macro Compass (bonds, commodities, world, sectors, vol) - on top of ETF_LIST
MACRO_ETFS = (
    "SPY QQQ IWM DIA RSP MDY IJR EFA EEM INDA FXI EWJ EWZ EWW EWY EWT KWEB FEZ EWG "
    "SHY IEF TLT TIP LQD HYG JNK EMB "
    "GLD SLV USO UNG DBC GDX GDXJ COPX CPER URA "
    "XLK XLF XLE XLV XLI XLY XLP XLU XLB XLRE XLC SMH SOXX IGV KRE XBI XHB XRT ITB IYR "
    "ARKK IBIT BITO UUP FXE FXY VXX UVXY SVXY TQQQ SQQQ SPXL SOXL"
).split()

SNAP_COLS = (
    "ticker", "underlying_ticker", "contract_type", "expiration_date", "strike_price", "implied_volatility",
    "delta", "gamma", "theta", "vega", "open_interest", "day_volume", "day_close", "day_vwap",
    "underlying_price",
)
PAGE = 10_000            # CVForge /query hard cap per call (probed 2026-11-20: max_rows above it is ignored)
GROUP_MAX = 9_500        # contracts per batch of underlyings, a little under the cap
_TICKER = re.compile(r"^O:([A-Z0-9.]+?)(\d{6})([CP])(\d{8})$")

# extra greeks_snapshots columns this job fills (migration 0066_chain_bank; the 60-day four since 0088)
SNAP_EXTRA = ("iv30", "iv90", "ts_30_90", "skew25_30", "put25_30", "call25_30", "call_oi", "put_oi",
              "call_premium_usd", "put_premium_usd", "iv60", "skew25_60", "put25_60", "call25_60")
# 0088 (2026-12-02, skew board): only contracts that are really there feed the IV / skew read - open interest of
# at least this many contracts, or traded today. One stale print on a thin weekly used to swing the 25-delta read.
LIVE_MIN_OI = 10
# 2026-12-10 ([stated] Mithil 21:19 "agree"): bank iv30 / iv60 / iv90 / ts_30_90 use the call / put PAIR-average ATM
# from this session on (atm_paired); rows before it used the plain strike average. Thin names step at this date.
ATM_PAIR_SINCE = date(2026, 12, 11)


def universe(sp1500: Iterable[str], qqq: Iterable[str], etfs: Iterable[str]) -> list[str]:
    """Our spellings, deduplicated, sorted: indexes first, then everything else."""
    rest = {s.strip().upper() for s in [*sp1500, *qqq, *etfs, *MACRO_ETFS] if s and s.strip()}
    rest -= set(INDEXES)
    return list(INDEXES) + sorted(rest)


def batches(counts: Mapping[str, int], limit: int = GROUP_MAX) -> list[list[str]]:
    """Group underlyings so each SQL call stays under the row cap. Big chains (SPX ~30k) go alone and are paged."""
    out: list[list[str]] = []
    cur: list[str] = []
    n = 0
    for u, c in sorted(counts.items(), key=lambda kv: -kv[1]):
        if c >= limit:
            out.append([u])
            continue
        if cur and n + c > limit:
            out.append(cur)
            cur, n = [], 0
        cur.append(u)
        n += c
    if cur:
        out.append(cur)
    return out


def sql_list(vals: Sequence[str]) -> str:
    """Quoted SQL list. Symbols are checked against a strict pattern first (no injection)."""
    ok = [v for v in vals if v and all(ch.isalnum() or ch in ".:-/" for ch in v)]
    return ",".join(f"'{v}'" for v in ok)


def parse_ticker(t: str) -> tuple[str, str, str, float] | None:
    """CVForge contract ticker 'O:SPXW261211P06200000' -> (root, 'YYYY-MM-DD', 'C'|'P', strike)."""
    m = _TICKER.match(t or "")
    if not m:
        return None
    root, ymd, cp, k = m.groups()
    return root, f"20{ymd[:2]}-{ymd[2:4]}-{ymd[4:]}", cp, int(k) / 1000.0


def tidy(raw: pd.DataFrame, ours: Mapping[str, str]) -> pd.DataFrame:
    """CVForge snapshot rows -> one clean frame (our symbol spelling, root, typed numbers)."""
    p = [parse_ticker(str(t)) for t in raw["ticker"]]
    d = pd.DataFrame({
        "symbol": [ours.get(u, str(u).replace("I:", "")) for u in raw["underlying_ticker"]],
        "root": [x[0] if x else "" for x in p],
        "cp": raw["contract_type"].astype(str).str[0].str.upper(),
        "expiry": pd.to_datetime(raw["expiration_date"], errors="coerce"),
        "strike": pd.to_numeric(raw["strike_price"], errors="coerce"),
        "iv": pd.to_numeric(raw["implied_volatility"], errors="coerce"),
        "delta": pd.to_numeric(raw["delta"], errors="coerce"),
        "gamma": pd.to_numeric(raw["gamma"], errors="coerce"),
        "theta": pd.to_numeric(raw["theta"], errors="coerce"),
        "vega": pd.to_numeric(raw["vega"], errors="coerce"),
        "oi": pd.to_numeric(raw["open_interest"], errors="coerce"),
        "volume": pd.to_numeric(raw["day_volume"], errors="coerce"),
        "px_close": pd.to_numeric(raw["day_close"], errors="coerce"),
        "px_vwap": pd.to_numeric(raw["day_vwap"], errors="coerce"),
        "spot": pd.to_numeric(raw["underlying_price"], errors="coerce"),
    })
    return d[d["strike"].notna() & d["expiry"].notna() & d["cp"].isin(["C", "P"])].reset_index(drop=True)


def add_greeks(d: pd.DataFrame, ref: date, floor: date) -> pd.DataFrame:
    """Same synthesis as CVForgeClient.chain(): vanna, charm (per YEAR since 2026-12-12; was per day), gxoi / dxoi / vxoi.
    Expiries before ``floor`` (settled) are dropped; IVs outside (0, 5) are kept as rows but get no vanna/charm."""
    from trading_intel.greeks.black_scholes import bs_charm, bs_vanna, years_to_expiry

    d = d[d["expiry"].dt.normalize() >= pd.Timestamp(floor)].copy()
    if d.empty:
        return d
    t = years_to_expiry(d["expiry"], ref)
    ok = (d["iv"] > 0) & (d["iv"] < 5) & (d["spot"] > 0)
    van = np.full(len(d), np.nan)
    cha = np.full(len(d), np.nan)
    m = ok.to_numpy()
    if m.any():
        with np.errstate(all="ignore"):
            van[m] = bs_vanna(d["spot"].to_numpy(float)[m], d["strike"].to_numpy(float)[m],
                              d["iv"].to_numpy(float)[m], np.asarray(t)[m])
            cha[m] = bs_charm(d["spot"].to_numpy(float)[m], d["strike"].to_numpy(float)[m],
                              d["iv"].to_numpy(float)[m], np.asarray(t)[m])
    d["vanna"], d["charm"] = van, cha
    oi = d["oi"].fillna(0.0)
    d["gxoi"] = d["gamma"].fillna(0.0) * oi
    d["dxoi"] = d["delta"].fillna(0.0) * oi
    d["vxoi"] = d["vega"].fillna(0.0) * oi
    d["cxoi"] = pd.Series(cha, index=d.index).fillna(0.0) * oi
    return d


def chain_records(d: pd.DataFrame, ts: datetime, stamp: datetime, source: str = BANK_SOURCE) -> list[dict]:
    """greeks_chain rows (source BANK_SOURCE unless told otherwise)."""
    out = d[["symbol", "root", "cp", "strike", "oi", "volume", "delta", "gamma", "theta", "vega", "vanna", "charm",
             "iv", "gxoi", "dxoi", "vxoi", "cxoi", "spot", "px_vwap", "px_close"]].copy()
    out["expiry"] = d["expiry"].dt.date
    out["oi"] = out["oi"].round().astype("Int64")
    out["volume"] = out["volume"].round().astype("Int64")
    out = out.astype(object).where(out.notna(), None)
    recs = out.to_dict("records")
    for r in recs:
        r["ts"], r["source"], r["ingested_at"] = ts, source, stamp
    return recs


# ---------------------------------------------------------------- per-name vol summary
def _interp(x: np.ndarray, y: np.ndarray, at: float) -> float | None:
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if len(x) == 0:
        return None
    o = np.argsort(x)
    x, y = x[o], y[o]
    if at < x[0] or at > x[-1]:
        return None          # never extrapolate: no listed strike / delta on that side
    return float(np.interp(at, x, y))


def atm_paired(g: pd.DataFrame, spot: float) -> float | None:
    """ATM IV of one expiry from put + call PAIRS: the average of the put and the call IV at each strike within 10%
    of the price, interpolated at the price. The vendor's per-contract IV comes from last prices that can be hours
    stale; at one strike that error pushes the put and the call opposite ways, so the pair average cancels most of it
    (12/09 FXI 31.5: put 37.5%, call 14.0%). Falls back to out-of-the-money puts below / calls above the price."""
    near = g[(g["strike"] >= spot * 0.9) & (g["strike"] <= spot * 1.1) & (g["iv"] > 0) & (g["iv"] < 5)]
    if near.empty:
        return None
    pv = near.pivot_table(index="strike", columns="cp", values=["iv", "oi"], aggfunc="mean")
    if ("iv", "C") in pv and ("iv", "P") in pv:
        oi = pv[("oi", "C")].fillna(0) + pv[("oi", "P")].fillna(0)
        pair = ((pv[("iv", "C")] + pv[("iv", "P")]) / 2)[oi >= LIVE_MIN_OI].dropna()
        if len(pair) and pair.index.min() <= spot <= pair.index.max():
            return float(np.interp(spot, pair.index.to_numpy(float), pair.to_numpy(float)))
    otm = near[((near["cp"] == "P") & (near["strike"] <= spot)) | ((near["cp"] == "C") & (near["strike"] >= spot))]
    k = otm.groupby("strike")["iv"].mean()
    return _interp(k.index.to_numpy(float), k.to_numpy(float), spot) if len(k) > 1 else None


def per_expiry(g: pd.DataFrame, spot: float) -> dict:
    """ATM IV (by strike at spot, calls+puts averaged) and 25-delta put / call IV for one expiry."""
    calls = g[g["cp"] == "C"]
    puts = g[g["cp"] == "P"]
    k = g.groupby("strike")["iv"].mean()
    atm = _interp(k.index.to_numpy(float), k.to_numpy(float), spot) if len(k) else None
    p25 = _interp(puts["delta"].to_numpy(float), puts["iv"].to_numpy(float), -0.25) if len(puts) > 1 else None
    c25 = _interp(calls["delta"].to_numpy(float), calls["iv"].to_numpy(float), 0.25) if len(calls) > 1 else None
    return {"atm": atm, "p25": p25, "c25": c25}


# 2026-12-22 (audit claude/iv-rv-skew-audit-20261222.md): the vendor solves IV against the wrong forward, which pushes
# every put IV of an expiry up and every call IV down (or the reverse) by about the same amount - straight into
# put-minus-call skew. So each wing is moved by half the call / put gap measured at the money, only out-of-the-money
# contracts are read, and an expiry whose gap is over WING_GAP_MAX of its IV gives no skew. Gate set on 12/21, checked on
# 12/17 untouched against IVs solved from prices: big names' median error 0.73 -> 0.37 pt, wrong sign 10% -> 3%, bias 0.
WING_GAP_MAX = 0.10
WING_MIN_STRIKES = 3
# 2026-12-23: a wing further than this from the at-the-money IV is one broken far quote, not a skew (XLB 12/22: call wing 155%
# on a 19% name, stored skew -135 points; about 5% of the bank's names a day). On 471 rows solved from real prices the wings
# sit between 0.81 and 1.26 times the at-the-money IV, so 1.5 never touches a clean one.
WING_FAR_MAX = 1.5


def wings_paired(g: pd.DataFrame, spot: float) -> tuple[float | None, float | None]:
    """(25-delta put IV, 25-delta call IV) of one expiry with the call / put gap taken out; (None, None) if unusable."""
    is_c = (g["cp"] == "C").to_numpy()
    k, iv, dl = (g[c].to_numpy(float) for c in ("strike", "iv", "delta"))
    if is_c.sum() < WING_MIN_STRIKES or (~is_c).sum() < WING_MIN_STRIKES:
        return None, None
    near = np.abs(k - spot) < 0.12 * spot
    ck, ci = np.unique(k[is_c & near], return_index=True)       # one contract per strike and side (plain root only)
    pk, pi = np.unique(k[~is_c & near], return_index=True)
    both, a, b = np.intersect1d(ck, pk, assume_unique=True, return_indices=True)
    if len(both) < 2:
        return None, None
    cv, pv = iv[is_c & near][ci][a], iv[~is_c & near][pi][b]
    mid, half = _interp(both, (cv + pv) / 2, spot), _interp(both, (cv - pv) / 2, spot)
    if not mid or half is None or abs(2 * half) / mid > WING_GAP_MAX:
        return None, None
    po, co = ~is_c & (k <= spot * 1.02), is_c & (k >= spot * 0.98)
    if po.sum() < WING_MIN_STRIKES or co.sum() < WING_MIN_STRIKES:
        return None, None
    p, c = _interp(dl[po], iv[po], -0.25), _interp(dl[co], iv[co], 0.25)
    if p is None or c is None:
        return None, None
    p, c = p + half, c - half
    if not all(1 / WING_FAR_MAX <= w / mid <= WING_FAR_MAX for w in (p, c)):
        return None, None
    return p, c


def const_maturity(dtes: Sequence[float], ivs: Sequence[float | None], target: float) -> float | None:
    """IV at a constant maturity: linear in total variance (iv^2 * t) between the expiries around it.
    Outside the listed range: the nearest expiry's IV, but only within 1.5x of its maturity."""
    pts = sorted((t, v) for t, v in zip(dtes, ivs, strict=False) if v is not None and v > 0 and t > 0)
    if not pts:
        return None
    if target <= pts[0][0]:
        return pts[0][1] if target >= pts[0][0] / 1.5 else None
    if target >= pts[-1][0]:
        return pts[-1][1] if target <= pts[-1][0] * 1.5 else None
    for (t1, v1), (t2, v2) in zip(pts, pts[1:], strict=False):
        if t1 <= target <= t2:
            w = v1 * v1 * t1 + (v2 * v2 * t2 - v1 * v1 * t1) * (target - t1) / (t2 - t1)
            return math.sqrt(w / target) if w > 0 else None
    return None


def _lin(dtes: Sequence[float], vals: Sequence[float | None], target: float) -> float | None:
    pts = sorted((t, v) for t, v in zip(dtes, vals, strict=False) if v is not None)
    if not pts:
        return None
    if target <= pts[0][0]:
        return pts[0][1] if target >= pts[0][0] / 1.5 else None
    if target >= pts[-1][0]:
        return pts[-1][1] if target <= pts[-1][0] * 1.5 else None
    for (t1, v1), (t2, v2) in zip(pts, pts[1:], strict=False):
        if t1 <= target <= t2:
            return v1 + (v2 - v1) * (target - t1) / (t2 - t1)
    return None


def vol_summary(g: pd.DataFrame, spot: float, day: date) -> dict:
    """IV30 / IV60 / IV90 (ATM, total-variance interpolation), IV30 / IV90 ratio, 30- and 60-day 25-delta put /
    call IV and skew (put minus call, decimals), call / put OI, call / put $ premium (day volume x day VWAP x 100,
    day close when VWAP is missing). IV and skew use only contracts with open interest >= LIVE_MIN_OI or traded
    today (0088)."""
    call = g["cp"] == "C"
    oi = g["oi"].fillna(0)
    px = g["px_vwap"].fillna(g["px_close"]).fillna(0)
    prem = g["volume"].fillna(0) * px * 100
    r: dict = {"call_oi": float(oi[call].sum()), "put_oi": float(oi[~call].sum()),
               "call_premium_usd": float(prem[call].sum()), "put_premium_usd": float(prem[~call].sum())}
    real = (g["oi"].fillna(0) >= LIVE_MIN_OI) | (g["volume"].fillna(0) > 0)
    v = g[(g["iv"] > 0) & (g["iv"] < 5) & real]
    dtes, atm, p25, c25 = [], [], [], []
    whole = dict(tuple(g.groupby(g["expiry"].dt.date)))
    for exp, ge in v.groupby(v["expiry"].dt.date):
        t = (exp - day).days
        if t < 1:
            continue
        pe = per_expiry(ge, spot)
        dtes.append(float(t))
        # ATM_PAIR_SINCE: call / put PAIR average at each strike (as the cross-asset board), on the expiry's whole
        # chain - the old strike average let a stale one-sided IV through on thin names (FXI 16 vs ~22).
        atm.append(atm_paired(whole[exp], spot) if exp in whole else pe["atm"])
        pw, cw = wings_paired(ge, spot)
        p25.append(pw)
        c25.append(cw)
    r["iv30"] = const_maturity(dtes, atm, 30)
    r["iv90"] = const_maturity(dtes, atm, 90)
    r["ts_30_90"] = r["iv30"] / r["iv90"] if r["iv30"] and r["iv90"] else None
    r["put25_30"] = _lin(dtes, p25, 30)
    r["call25_30"] = _lin(dtes, c25, 30)
    r["skew25_30"] = (r["put25_30"] - r["call25_30"]) if r["put25_30"] is not None and r["call25_30"] is not None else None
    r["iv60"] = const_maturity(dtes, atm, 60)
    r["put25_60"] = _lin(dtes, p25, 60)
    r["call25_60"] = _lin(dtes, c25, 60)
    r["skew25_60"] = (r["put25_60"] - r["call25_60"]) if r["put25_60"] is not None and r["call25_60"] is not None else None
    return r


def expiry_floor(ts: datetime) -> date:
    """First expiry still alive in a bank pull taken at ``ts``: that day, or the next one once the session has closed."""
    ts = ts.replace(tzinfo=None)
    return ts.date() + timedelta(days=1) if ts >= datetime.combine(ts.date(), session_close(ts.date())) else ts.date()


def surviving(ch: pd.DataFrame, ts: datetime, col: str = "expiration") -> pd.DataFrame:
    """Contracts that still exist at ``ts``: after that day's close the ones that expired that day are gone.

    2026-12-23: the 16:05 pull still lists them, so SPY on 12/22 read -$993M per 1% with them and +$1,195M without."""
    return ch[pd.to_datetime(ch[col]).dt.normalize() >= pd.Timestamp(expiry_floor(ts))]


def snapshot_record(g: pd.DataFrame, symbol: str, day: date, ts: datetime, stamp: datetime,
                    source: str = BANK_SOURCE) -> dict | None:
    """greeks_snapshots row for one name: the house totals (exactly what CVForgeClient.exposures returns for the
    sector rows) + the bank's vol / OI / premium columns."""
    from trading_intel.greeks.exposures import compute_exposures, positioning_extras
    from trading_intel.greeks.flip_point import gex_flip

    g = plain_only(g, symbol)   # 2026-12-10: MOD only, not MOD1 (adjusted root = other deliverable); indexes kept whole
    spots = g["spot"].dropna()
    if spots.empty or not (spots.median() > 0):
        return None
    spot = float(spots.median())
    ch = g.rename(columns={"cp": "opt_kind", "expiry": "expiration"}).copy()
    ch["opt_kind"] = ch["opt_kind"].map({"C": "call", "P": "put"})
    ch["underlying_price"] = spot
    live = ch[(ch["iv"] > 0) & (ch["iv"] < 5)]
    alive = surviving(live, ts)      # the totals; volumes below keep the whole day (2026-12-23)
    rec: dict = {"symbol": symbol, "ts": ts, "spot": spot, "source": source, "ingested_at": stamp,
                 "n_contracts": int(len(g))}
    # same columns for every name, live IV or not (a name with no live IV used to miss these keys)
    rec.update(dict.fromkeys(("gex_total", "dex_total", "vex_total", "chex_total", "atm_iv", "gex_flip", "dex_flip",
                              "call_volume", "put_volume", "call_notional", "put_notional")))
    if len(alive):
        ex = compute_exposures(alive, spot) or {}
        rec.update({k: ex.get(k) for k in ("gex_total", "dex_total", "vex_total", "chex_total", "atm_iv")})
        try:
            rec["gex_flip"] = gex_flip(alive, spot)
        except Exception:  # noqa: BLE001 - a flip that cannot be found stays empty
            rec["gex_flip"] = None
        rec["dex_flip"] = positioning_extras(alive, spot).get("dex_flip")
    if len(live):
        extra = positioning_extras(live, spot)
        rec.update({k: extra.get(k) for k in ("call_volume", "put_volume", "call_notional", "put_notional")})
    rec.update(vol_summary(g, spot, day))
    for k, v in list(rec.items()):
        if isinstance(v, float) and not math.isfinite(v):
            rec[k] = None
    return rec


# Days before 2026-12-23 also have a 10:05 chain and hourly greeks_snapshots rows without one. Readers that join a snapshot
# ts to greeks_chain use this list.
CHAIN_REF = ("SPY", "QQQ", "SPX")


def chain_run_ts(session, start: datetime, end: datetime, syms: Sequence[str] = ()) -> list[datetime]:  # noqa: ANN001
    """Run timestamps in [start, end) that have bank chain rows. Read off a few always-banked names (+ ``syms``)
    so the 80M-row table is touched through its (symbol, ts) key; only if none of them is there does it fall
    back to a plain ts scan of the window."""
    from sqlalchemy import select

    from trading_intel.memory.models import GreeksChain as G

    base = select(G.ts).where(G.source == BANK_SOURCE, G.ts >= start, G.ts < end).distinct()
    got = {t for (t,) in session.execute(base.where(G.symbol.in_([*CHAIN_REF, *syms]))).all() if t is not None}
    if not got:
        got = {t for (t,) in session.execute(base).all() if t is not None}
    return sorted(got)
