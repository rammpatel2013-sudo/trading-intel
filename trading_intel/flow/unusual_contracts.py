"""Unusual contracts (created 2026-12-05): catch MOD-like single-stock option flow live, from EVERY print.

Why (Mithil 2026-12-05): 500+ MOD Mar-2027 190 calls traded in the minute before the close on Fri 12/04, the
evening Samsung's ~$15B bid was reported. Our tape table kept only prints of $25k or more, so the order - worked in
clips of under ~34 lots - never reached it, and the answer to "MOD option flow today" missed it. "Catching MOD-like
flow is key. Size depends on the name's own flow; index must not be used to judge relative size."

How: tas_capture_job already pulls the WHOLE market-wide tape every poll (40,000 prints, every size) and throws the
small single-stock prints away. ``capture`` (called from that job, no extra vendor calls) adds every single-stock
print to a running count per contract for the day, kept in memory. When a contract passes the size floor it is
checked against two baselines we already store:
  * the contract's open interest at today's start = optionsdata.ai's live chain (OCC overnight OI; its oi_date is
    the session the OI follows, i.e. yesterday - checked 2026-12-20);
    if that call fails, the newest chain-bank close before today (greeks_chain, source cvforge_bank, 16:05 run,
    every listed contract) - which is one day older, so it can miss yesterday's opening trades, and
  * the name's normal day = compass_daily.opt_vol20 (20-session average option contracts a day, all strikes).

RULE v1 (frozen 2026-12-05 - judged against the name itself, never against an index):
    lots today >= MIN_LOTS (100)
    AND lots today >= X_OI (3) x open interest before today          (OI 0 = a brand-new line: counts as 1)
    AND lots today >= NAME_SHARE (5%) of the name's normal day (opt_vol20)
        - a name with no opt_vol20 needs NO_BASE_LOTS (300) lots instead
Cash-index roots (SPX, SPXW, NDX, RUT, VIX ...) are left out. Tags, not gates: % out of the money, days to expiry,
BUILD = the same contract was flagged on the previous session too; biggest minute = most lots in any one
minute (and in how many trades) - MOD put 538 of its 765 lots into the 15:55 minute in many small clips.
MOD replay (bank OI): Thu 12/03 154 lots vs OI 34 (4.5x, 2% of 7,855 normal) - below the 5% bar; Fri 12/04 765 lots vs OI 120
(6.4x, 12% of 6,237) - flagged within the 15:55 minute (optionsdata.ai minute volume: 193 at 13:06 -> 731 at 15:55:57).

Flagged contracts are upserted into ``tas_unusual_contract`` (one row per day per contract, totals growing every
poll). Restart guard: the first poll of a day reloads today's flagged rows and skips their prints at or before the
stored last print. Counts of contracts not yet flagged live in memory only, so a daemon restart forgets them (the
daemon restarts every ~15 min only after a crash). Descriptive flow only (rule 4).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from trading_intel.memory.models import TasUnusualContract
from trading_intel.timeutils import eastern_now

MIN_LOTS = 100
X_OI = 3.0
NAME_SHARE = 0.05
NO_BASE_LOTS = 300
RULE = "v1"
SOURCE = "convex_tape"
INDEX_ROOTS = frozenset({"SPX", "SPXW", "SPXO", "SPXPM", "XSP", "NDX", "NDXP", "XND", "RUT", "RUTW", "MRUT", "VIX",
                         "VIXW", "DJX", "OEX", "XEO"})
_KEY = ("trade_date", "root", "expiry", "strike", "cp")


@dataclass
class Agg:
    lots: int = 0
    buy: int = 0
    sell: int = 0
    prem: float = 0.0
    n: int = 0
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    spot: float | None = None
    cur_m: datetime | None = None       # the minute being counted
    cur_l: int = 0
    cur_n: int = 0
    peak_l: int = 0                     # most lots in any one minute today (a burst = urgency)
    peak_n: int = 0                     # trades in that minute (many small clips = an order worked in pieces)
    peak_m: datetime | None = None
    spread: int = 0                     # lots the vendor marks as a leg of a spread (hedge / structure, not a bet)
    bid: float | None = None            # last quote seen with a print
    ask: float | None = None
    iv: float | None = None             # last implied volatility seen


@dataclass
class DayState:
    trade_date: date
    aggs: dict = field(default_factory=dict)          # (root, expiry, strike, cp) -> Agg
    seen: deque = field(default_factory=lambda: deque(maxlen=3))   # print keys of the last 3 polls
    cutoff: dict = field(default_factory=dict)        # contract -> last print time already stored (restart guard)
    flagged: dict = field(default_factory=dict)       # contract -> first flagged time
    checked: dict = field(default_factory=dict)       # contract -> lots at the last failed check
    vol20: dict | None = None                         # symbol -> 20-session average contracts a day
    oi: dict = field(default_factory=dict)            # symbol -> {(root, expiry, strike, cp): oi} (chain bank)
    od_oi: dict = field(default_factory=dict)         # contract -> live start-of-day OI from optionsdata.ai
    prev: set | None = None                           # contracts flagged on the previous session
    loaded: bool = False


_STATE: dict = {}
OD_PER_POLL = 8          # optionsdata.ai OI look-ups per tape poll at most (the capture loop must stay fast)
_OD: dict = {"client": None, "dead": False}


def reset_state() -> None:
    _STATE.clear()


def set_od_client(client: object | None) -> None:
    """Inject the optionsdata.ai client (tests: a fake; None + dead = bank OI only)."""
    _OD["client"], _OD["dead"] = client, client is None


def _od_client() -> object | None:
    if _OD["client"] is None and not _OD["dead"]:
        try:
            from trading_intel.clients.optionsdata import OptionsDataClient
            from trading_intel.config import get_settings

            _OD["client"] = OptionsDataClient(get_settings(), timeout=15.0)
        except Exception:  # noqa: BLE001 - no key / no network: bank OI only
            _OD["dead"] = True
    return _OD["client"]


def od_oi(client: object, symbol: str, root: str, expiry: date, strike: float, cp: str) -> tuple[int, date | None] | None:
    """Live OI for one contract from optionsdata.ai: (open_interest, oi_date) or None. A listed contract with no OI
    row is a brand-new line (0)."""
    rows = client.chain(symbol, expiry, strike_min=strike, strike_max=strike)
    iid = None
    for r in rows:
        if r.get("record") != "contract":
            continue
        try:
            k = float(r.get("strike") or "nan")
        except ValueError:
            continue
        if abs(k - strike) < 1e-6 and (r.get("right") or "")[:1].upper() == cp and \
                (r.get("root") or symbol).upper() == root:
            iid = r.get("iid")
            break
    if iid is None:
        return None
    for r in rows:
        if r.get("record") == "oi" and r.get("iid") == iid:
            try:
                d = date.fromisoformat(r["oi_date"]) if r.get("oi_date") else None
                return int(float(r.get("open_interest") or 0)), d
            except ValueError:
                return None
    return 0, None


# ---------------------------------------------------------------- pure logic (tests/flow/test_unusual_contracts.py)
def underlying(root: str, known: dict | None = None) -> str:
    """Option root -> stock symbol. Adjusted roots carry a trailing digit (MOD1 = MOD after the Gentherm spin)."""
    r = (root or "").upper()
    if known is not None and r in known:
        return r
    if len(r) > 1 and r[-1].isdigit():
        return r.rstrip("0123456789") or r
    return r


def rule(lots: int, oi: int | None, vol20: float | None) -> tuple[bool, float, float | None]:
    """Return (flag, lots / OI, lots / normal day). OI unknown (no chain-bank row) = never flagged."""
    if oi is None:
        return False, 0.0, None
    x_oi = lots / max(int(oi), 1)
    share = lots / vol20 if vol20 and vol20 > 0 else None
    big = lots >= MIN_LOTS and (share >= NAME_SHARE if share is not None else lots >= NO_BASE_LOTS)
    return bool(big and x_oi >= X_OI), x_oi, share


def _parse(r: dict) -> tuple | None:
    """One tape row -> (contract, ts, price, size, side, spot) or None (index / unreadable)."""
    from trading_intel.scheduler.jobs.tas_capture_job import _decode, _f, _i, _norm_cp, _norm_side

    raw = r.get("symbol")
    raw = str(raw) if raw is not None and not (isinstance(raw, float) and pd.isna(raw)) else None
    root = r.get("root")
    root = str(root).upper() if isinstance(root, str) and root else None
    cp = _norm_cp(r.get("cp") if r.get("cp") is not None else r.get("opt_kind"))
    strike = _f(r.get("strike"))
    exp = pd.to_datetime(r.get("expiry") if r.get("expiry") is not None else r.get("expiration"), errors="coerce")
    exp_d = exp.date() if pd.notna(exp) else None
    if (root is None or cp is None or strike is None or exp_d is None) and raw:
        d_root, d_exp, d_cp, d_strike = _decode(raw)
        root = root or (d_root.upper() if d_root else None)
        cp, exp_d = cp or d_cp, exp_d or d_exp
        strike = strike if strike is not None else d_strike
    if root is None or root in INDEX_ROOTS or cp is None or strike is None or exp_d is None:
        return None
    price, size = _f(r.get("price")), _i(r.get("size"))
    ts = pd.to_datetime(r.get("time"), errors="coerce")
    if price is None or price <= 0 or size is None or size <= 0 or pd.isna(ts):
        return None
    side = _norm_side(r.get("side") if r.get("side") is not None else r.get("aggressor_side"))
    return (root, exp_d, float(strike), cp), ts.to_pydatetime().replace(tzinfo=None), price, size, side, \
        _f(r.get("spot")), raw


def _col(df: pd.DataFrame, *names: str) -> pd.Series:
    for n in names:
        if n in df.columns:
            return df[n]
    return pd.Series([None] * len(df), index=df.index, dtype=object)


def _rows(df: pd.DataFrame):
    """Vectorised parse of one tape frame (40,000 prints a poll): yields (contract, ts, price, size, side, spot, raw)
    for the single-stock prints. Rows the vendor did not decode fall back to the per-row parser."""
    if df is None or df.empty:
        return
    root = _col(df, "root").astype("string").str.upper()
    cp = _col(df, "cp", "opt_kind").astype("string").str.upper().str[:1]
    exp = pd.to_datetime(_col(df, "expiry", "expiration"), errors="coerce")
    strike = pd.to_numeric(_col(df, "strike"), errors="coerce")
    price = pd.to_numeric(_col(df, "price"), errors="coerce")
    size = pd.to_numeric(_col(df, "size"), errors="coerce")
    ts = pd.to_datetime(_col(df, "time"), errors="coerce")
    if getattr(ts.dt, "tz", None) is not None:
        ts = ts.dt.tz_localize(None)          # the client hands Eastern-aware times: keep the Eastern wall clock
    side = _col(df, "side", "aggressor_side").astype("string").str.strip().str.lower()
    spot = pd.to_numeric(_col(df, "spot"), errors="coerce")
    raw = _col(df, "symbol")
    leg = _col(df, "spread_leg").map(lambda v: str(v).strip().lower() in ("true", "1", "t", "y", "yes"))
    bid = pd.to_numeric(_col(df, "bid_price", "bid"), errors="coerce")
    ask = pd.to_numeric(_col(df, "ask_price", "ask"), errors="coerce")
    iv = pd.to_numeric(_col(df, "iv", "volatility"), errors="coerce")
    decoded = root.notna() & cp.isin(["C", "P"]) & exp.notna() & strike.notna()
    ok = decoded & ~root.isin(list(INDEX_ROOTS)) & (price > 0) & (size > 0) & ts.notna()
    nan = lambda v: None if pd.isna(v) else float(v)  # noqa: E731
    for r_, c_, e_, k_, p_, z_, t_, sd, sp, rw, lg, b_, a_, v_ in zip(
            root[ok], cp[ok], exp[ok], strike[ok], price[ok], size[ok], ts[ok], side[ok], spot[ok], raw[ok], leg[ok],
            bid[ok], ask[ok], iv[ok], strict=True):
        yield ((str(r_), e_.date(), float(k_), str(c_)), t_.to_pydatetime(), float(p_), int(z_),
               sd if sd in ("buy", "sell") else "other", nan(sp),
               None if rw is None or (isinstance(rw, float) and pd.isna(rw)) else str(rw),
               bool(lg), nan(b_), nan(a_), nan(v_))
    for i in df.index[~decoded]:              # vendor left the contract undecoded: parse the symbol
        p = _parse(df.loc[i].to_dict())
        if p is not None:
            yield (*p, False, None, None, None)


def accumulate(st: DayState, df: pd.DataFrame) -> set:
    """Add one poll's single-stock prints to the day's running counts. Returns the contracts touched."""
    prior = set().union(*st.seen) if st.seen else set()
    used, touched, frame = set(), set(), set()
    for c, ts, price, size, side, spot, raw, leg, bid, ask, iv in _rows(df):
        key = (ts, raw or c, price, size)
        frame.add(key)   # 2026-12-11: remember every print seen, not only the counted ones (quiet-hour re-counts)
        if key in prior or key in used:
            continue
        cut = st.cutoff.get(c)
        if cut is not None and ts <= cut:
            continue
        used.add(key)
        a = st.aggs.get(c)
        if a is None:
            a = st.aggs[c] = Agg()
        a.lots += size
        a.n += 1
        a.prem += price * size * 100.0
        if side == "buy":
            a.buy += size
        elif side == "sell":
            a.sell += size
        a.first_ts = ts if a.first_ts is None else min(a.first_ts, ts)
        a.last_ts = ts if a.last_ts is None else max(a.last_ts, ts)
        if spot is not None:
            a.spot = spot
        if leg:
            a.spread += size
        if bid is not None and ask is not None and ask > 0 and ask >= bid:
            a.bid, a.ask = bid, ask
        if iv is not None and iv > 0:
            a.iv = iv
        m = ts.replace(second=0, microsecond=0)
        if m == a.cur_m:
            a.cur_l, a.cur_n = a.cur_l + size, a.cur_n + 1
        else:
            a.cur_m, a.cur_l, a.cur_n = m, size, 1
        if a.cur_l > a.peak_l:
            a.peak_l, a.peak_n, a.peak_m = a.cur_l, a.cur_n, m
        touched.add(c)
    st.seen.append(frame)
    return touched


def otm_pct(cp: str, strike: float, spot: float | None) -> float | None:
    """How far out of the money, % of spot (negative = in the money)."""
    if not spot:
        return None
    return (strike / spot - 1.0) * 100.0 if cp == "C" else (1.0 - strike / spot) * 100.0


# ---------------------------------------------------------------- baselines (owner tables, read only)
def load_vol20(session: Session, day: date) -> dict:
    """symbol -> 20-session average option contracts a day, from the newest compass_daily row before ``day``."""
    rows = session.execute(text(
        "SELECT symbol, opt_vol20 FROM compass_daily WHERE opt_vol20 > 0 AND date = "
        "(SELECT max(date) FROM compass_daily WHERE date < :d AND opt_vol20 > 0)"), {"d": day}).all()
    return {str(s).upper(): float(v) for s, v in rows}


def _bank_at(session: Session, symbol: str, ts: object) -> dict:
    rows = session.execute(text(
        "SELECT root, expiry, strike, cp, oi FROM greeks_chain WHERE symbol = :s AND source = 'cvforge_bank' "
        "AND ts = :t"), {"s": symbol, "t": ts}).all()
    out = {}
    for root, exp, strike, cp, oi in rows:
        e = exp if isinstance(exp, date) else pd.to_datetime(exp).date()
        out[((root or symbol).upper(), e, float(strike), str(cp).upper()[:1])] = int(oi or 0)
    return out


def load_oi(session: Session, symbol: str, day: date) -> dict:
    """{(root, expiry, strike, cp): oi} from the newest chain-bank run before ``day`` (one run a day at 16:05).
    The bank's ts is Eastern wall time (labelled +00 on the NAS), so a plain date bound works."""
    last = session.execute(text(
        "SELECT max(ts) FROM greeks_chain WHERE symbol = :s AND source = 'cvforge_bank' "
        "AND ts >= :lo AND ts < :hi"), {"s": symbol, "lo": day - timedelta(days=10), "hi": day}).scalar()
    return {} if last is None else _bank_at(session, symbol, last)


def load_oi_after(session: Session, symbol: str, day: date) -> dict:
    """Same, from the FIRST chain-bank run after ``day`` - its OI includes ``day``'s trades."""
    nxt = session.execute(text(
        "SELECT min(ts) FROM greeks_chain WHERE symbol = :s AND source = 'cvforge_bank' "
        "AND ts >= :lo AND ts < :hi"), {"s": symbol, "lo": day + timedelta(days=1),
                                       "hi": day + timedelta(days=10)}).scalar()
    return {} if nxt is None else _bank_at(session, symbol, nxt)


def _prev_flagged(session: Session, day: date) -> set:
    last = session.execute(select(TasUnusualContract.trade_date).where(TasUnusualContract.trade_date < day)
                           .order_by(TasUnusualContract.trade_date.desc()).limit(1)).scalar()
    if last is None:
        return set()
    rows = session.execute(select(TasUnusualContract.root, TasUnusualContract.expiry, TasUnusualContract.strike,
                                  TasUnusualContract.cp).where(TasUnusualContract.trade_date == last)).all()
    return {(r, e, float(s), c) for r, e, s, c in rows}


def _reload(session: Session, st: DayState) -> None:
    """First poll of a day: today's flagged rows back into memory (daemon restart)."""
    for r in session.execute(select(TasUnusualContract).where(
            TasUnusualContract.trade_date == st.trade_date)).scalars():
        c = (r.root, r.expiry, float(r.strike), r.cp)
        st.aggs[c] = Agg(lots=r.lots or 0, buy=r.buy_lots or 0, sell=r.sell_lots or 0, prem=r.premium_usd or 0.0,
                         n=r.n_prints or 0, first_ts=r.first_ts, last_ts=r.last_ts, spot=r.spot,
                         peak_l=r.peak_min_lots or 0, peak_n=r.peak_min_prints or 0, peak_m=r.peak_min_ts,
                         spread=r.spread_lots or 0, bid=r.bid, ask=r.ask, iv=r.iv)
        st.cutoff[c] = r.last_ts
        st.flagged[c] = r.flagged_ts
        st.od_oi[c] = r.oi_prev
    st.loaded = True


def _row(st: DayState, c: tuple, a: Agg, oi: int, x_oi: float, share: float | None, vol20: float | None,
         sym: str) -> dict:
    root, exp, strike, cp = c
    now = eastern_now().replace(tzinfo=None)
    return {
        "trade_date": st.trade_date, "root": root, "expiry": exp, "strike": strike, "cp": cp, "symbol": sym,
        "lots": a.lots, "buy_lots": a.buy, "sell_lots": a.sell, "n_prints": a.n, "premium_usd": round(a.prem, 2),
        "avg_price": round(a.prem / (a.lots * 100.0), 4) if a.lots else None, "spot": a.spot,
        "oi_prev": oi, "x_oi": round(x_oi, 2), "name_vol20": vol20,
        "pct_name": round(share * 100.0, 2) if share is not None else None,
        "otm_pct": (round(v, 2) if (v := otm_pct(cp, strike, a.spot)) is not None else None),
        "dte": (exp - st.trade_date).days, "first_ts": a.first_ts, "last_ts": a.last_ts,
        "peak_min_lots": a.peak_l, "peak_min_prints": a.peak_n, "peak_min_ts": a.peak_m,
        "spread_lots": a.spread, "bid": a.bid, "ask": a.ask, "iv": a.iv,
        "flagged_ts": st.flagged.get(c) or a.last_ts, "build": c in (st.prev or set()), "rule": RULE,
        "source": SOURCE, "ingested_at": now,
    }


def check(session: Session, st: DayState, touched: set) -> list[dict]:
    """Rule check for the touched contracts; returns the rows to upsert (new flags + growing flagged ones)."""
    if st.vol20 is None:
        st.vol20 = load_vol20(session, st.trade_date)
    if st.prev is None:
        st.prev = _prev_flagged(session, st.trade_date)
    out, od_budget = [], [OD_PER_POLL]
    for c in sorted(touched, key=lambda k: -st.aggs[k].lots):
        a = st.aggs[c]
        sym = underlying(c[0], st.vol20)
        vol20 = st.vol20.get(sym)
        if c not in st.flagged:
            if a.lots < MIN_LOTS:
                continue
            need = NAME_SHARE * vol20 if vol20 else NO_BASE_LOTS
            if a.lots < need:
                continue
            if st.checked.get(c) is not None and a.lots < st.checked[c] * 1.2:   # re-check after +20% only
                continue
        oi = st.od_oi.get(c)
        if oi is None and c not in st.flagged and od_budget[0] > 0 and (cl := _od_client()) is not None:
            od_budget[0] -= 1
            try:
                got = od_oi(cl, sym, c[0], c[1], c[2], c[3])
            except Exception:  # noqa: BLE001 - vendor hiccup: fall back to the bank this poll
                got = None
            if got is not None and (got[1] is None or got[1] >= st.trade_date - timedelta(days=4)):
                oi = st.od_oi[c] = got[0]
        if oi is None:
            if sym not in st.oi:
                st.oi[sym] = load_oi(session, sym, st.trade_date)
            oi = st.oi[sym].get(c)
            if oi is None and st.oi[sym]:
                oi = 0                  # the name is in the bank but the line is not: a brand-new contract
        flag, x_oi, share = rule(a.lots, oi, vol20)
        if c not in st.flagged:
            if not flag:
                st.checked[c] = a.lots
                continue
            st.flagged[c] = a.last_ts
            st.od_oi.setdefault(c, oi)      # the open interest the flag was judged on stays fixed for the day
        out.append(_row(st, c, a, int(oi or 0), x_oi, share, vol20, sym))
    return out


_UPDATE = ("symbol", "lots", "buy_lots", "sell_lots", "n_prints", "premium_usd", "avg_price", "spot", "oi_prev",
           "x_oi", "name_vol20", "pct_name", "otm_pct", "dte", "last_ts", "peak_min_lots", "peak_min_prints",
           "peak_min_ts", "spread_lots", "bid", "ask", "iv", "ingested_at")   # build: set at insert, then by the context


def upsert(session: Session, rows: list[dict]) -> None:
    if not rows:
        return
    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    ins = sqlite_insert if dialect == "sqlite" else pg_insert
    for start in range(0, len(rows), 500):
        stmt = ins(TasUnusualContract).values(rows[start:start + 500])
        stmt = stmt.on_conflict_do_update(index_elements=list(_KEY), set_={c: stmt.excluded[c] for c in _UPDATE})
        session.execute(stmt)
    session.commit()


def capture(session: Session, df: pd.DataFrame, *, trade_date: date) -> int:
    """One tape poll -> running counts -> rule check -> upsert flagged rows. Returns rows written."""
    st = _STATE.get(trade_date)
    if st is None:
        _STATE.clear()                  # new day: drop yesterday's counts
        st = _STATE[trade_date] = DayState(trade_date)
    if not st.loaded:
        _reload(session, st)
    touched = accumulate(st, df)
    rows = check(session, st, touched)
    upsert(session, rows)
    return len(rows)


# ---------------------------------------------------------------- readers (feed, EOD page, MCP)
def day_rows(session: Session, day: date) -> list[dict]:
    cols = TasUnusualContract.__table__.c.keys()
    out = []
    for r in session.execute(select(TasUnusualContract).where(TasUnusualContract.trade_date == day)).scalars():
        out.append({k: getattr(r, k) for k in cols if k != "id"})
    out.sort(key=lambda d: (not d["build"], -(d["x_oi"] or 0)))
    return out


def fill_next_oi(session: Session, day: date, client: object | None = None) -> int:
    """Next-day open-interest check for ``day``'s flagged rows. First choice: optionsdata.ai's live chain once its
    OI date is after ``day`` (OCC posts overnight, so this lands the next morning); else the first chain-bank close
    after ``day``. Opened = OI rose by at least half of the day's lots; closed = OI fell; mixed = in between.
    optionsdata.ai's oi_date = the session the OI follows, so the row for ``day`` itself (oi_date == day) is the one."""
    rows = list(session.execute(select(TasUnusualContract).where(TasUnusualContract.trade_date == day,
                                                                 TasUnusualContract.oi_next.is_(None))).scalars())
    n, cache = 0, {}
    for r in rows:
        oi = None
        if client is not None:
            try:
                got = od_oi(client, r.symbol, r.root, r.expiry, float(r.strike), r.cp)
            except Exception:  # noqa: BLE001
                got = None
            # 2026-12-20: optionsdata.ai's oi_date is the session the OI FOLLOWS (oi_date D = after D's trades;
            # its 12/17 row = the chain bank's 12/18 start-of-day OI). Was "> day", which skipped the right row.
            if got is not None and got[1] is not None and got[1] >= day:
                oi = got[0]
        if oi is None:
            if r.symbol not in cache:
                cache[r.symbol] = load_oi_after(session, r.symbol, day)
            oi = cache[r.symbol].get((r.root, r.expiry, float(r.strike), r.cp))
        if oi is None:
            continue
        r.oi_next = oi
        chg = oi - (r.oi_prev or 0)
        r.oi_read = "opened" if chg >= 0.5 * (r.lots or 0) else "closed" if chg < 0 else "mixed"
        n += 1
    session.commit()
    return n
