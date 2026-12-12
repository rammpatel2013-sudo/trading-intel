"""Unusual contracts - HISTORY from the end-of-day chain (2026-12-07, Claude for Mithil).

[stated] Mithil 12/06: "i want history too. if i select friday then i show me that or i select date or month range it
should show me past also. imp to see what happen in past and whats happening now. if i select some stock, i can see
which date this unusal alert was there" - and the Unusual Whales "highest volume contracts" table per stock.
12/07: "build entire thing".

The live scan (unusual_contracts.py) counts every tape print from 12/07 on. Before that we have no small prints, but
we do have the END-OF-DAY CHAIN for every session since 2026-06-18:

  oi_chain_eod  source convex_eod   ~110 names in June -> ~580 now (the watchlist): per contract the day's volume,
                                    the start-of-day open interest (OCC posts overnight), the OI change, closing
                                    bid/ask, iv, gamma / vanna x OI.  Index (symbol, ts) - read by symbol lists.
  greeks_chain  source cvforge_bank 16:05 run from 2026-11-20, ~1,550 names: same fields (+ root, vwap). Used only for
                                    names the EOD chain does not carry that day.

The SAME rule v1 runs on each session (>= 100 lots, >= 3x the start-of-day OI, >= 5% of the name's normal day -
compass opt_vol20, else the name's own 20-session chain total, else 300 lots), and the SAME MOD-like score and
checks (unusual_context). Rows go to tas_unusual_contract with source = "eod_chain"; a live tape row for the same
contract and day is never overwritten (ON CONFLICT DO NOTHING).

What the history CANNOT know (left empty, never guessed): the busiest minute, trades count, spread legs (so the
"single leg" point of the MOD-like score is not given), and bought / sold except for prints >= $25k we kept since
9/22 (tas_prints). Premium = volume x closing mid (an estimate; the live tape uses the real prices).

Also written per session: top_<YYYYMMDD>.json - every flagged stock's 15 highest-volume contracts that day (volume,
OI, volume / OI, OI change, previous day's volume, bought % of big prints) - the Unusual Whales-style table.

RUN (NAS):  bash scripts/nas/run_script.sh unusual_history --from 2026-06-18 --to 2026-12-04
The cockpit feed (unusual_feed.py) also runs the previous session each morning once its EOD chain has landed.
Read-only on owner tables except tas_unusual_contract; no vendor calls (rule 1), no AI (rule 7), descriptive (rule 4).
"""
from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable
from datetime import date, datetime, timedelta
from statistics import mean

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from trading_intel.flow import unusual_context as C
from trading_intel.flow import unusual_contracts as U
from trading_intel.greeks import roots as R
from trading_intel.memory.models import TasUnusualContract
from trading_intel.timeutils import eastern_now

SOURCE_EOD = "eod_chain"
CHAIN_SRC = "convex_eod"
BANK_SRC = "cvforge_bank"
FIRST_DAY = date(2026, 6, 18)       # first oi_chain_eod session on file
WARMUP = 6                          # sessions loaded before the first written day (BUILD / earlier-day checks)
TOP_N = 15
ACCUM_N = 5

Key = tuple  # (root, expiry, strike, cp)


def _d(v: object) -> date:
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _cp(v: object) -> str:
    return str(v or "").upper()[:1]


def _mid(bid: object, ask: object) -> float | None:
    b, a = (float(bid) if bid is not None else None), (float(ask) if ask is not None else None)
    if b is not None and a is not None and a > 0:
        return (b + a) / 2.0
    return a or b or None


def _chunks(xs: list, n: int = 800):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


# ---------------------------------------------------------------- loaders
def sessions(s: Session, lo: date, hi: date) -> list[date]:
    """Trading sessions in [lo, hi] from the daily bars (SPY, then any name)."""
    for sql in ("SELECT DISTINCT date FROM equity_bars WHERE symbol = 'SPY' AND date >= :lo AND date <= :hi",
                "SELECT DISTINCT date FROM equity_bars WHERE date >= :lo AND date <= :hi"):
        got = sorted({_d(d) for (d,) in s.execute(text(sql), {"lo": lo, "hi": hi}).all()})
        if got:
            return [d for d in got if d.weekday() < 5]
    return []


def chain_symbols(s: Session, lo: date, hi: date) -> list[str]:
    """Names the end-of-day chain carries in [lo, hi] (one scan)."""
    return sorted({str(x).upper() for (x,) in s.execute(text(
        "SELECT DISTINCT symbol FROM oi_chain_eod WHERE source = :src AND ts >= :lo AND ts < :hi"),
        {"src": CHAIN_SRC, "lo": datetime.combine(lo, datetime.min.time()),
         "hi": datetime.combine(hi + timedelta(days=1), datetime.min.time())}).all()})


def first_bank_day(s: Session) -> date | None:
    v = s.execute(text("SELECT min(ts) FROM greeks_chain WHERE symbol = 'AAPL' AND source = :b"), {"b": BANK_SRC}).scalar()
    return _d(v) if v is not None else None


def load_day(s: Session, day: date, syms: list[str], bank_syms: list[str] | None = None) -> dict[Key, dict]:
    """{(root, expiry, strike, cp): line} for one session: the EOD chain, plus the 16:05 bank for names it lacks."""
    d0 = datetime.combine(day, datetime.min.time())
    b = {"d0": d0, "d1": d0 + timedelta(days=1)}
    out: dict[Key, dict] = {}
    q = text("SELECT symbol, expiry, strike, cp, volume, oi, oi_change, bid_price, ask_price, iv, gxoi, vxoi "
             "FROM oi_chain_eod WHERE source = :src AND symbol IN :syms AND ts >= :d0 AND ts < :d1"
             ).bindparams(bindparam("syms", expanding=True))
    for part in _chunks(syms):
        for sym, e, k, cp, vol, oi, ch, bid, ask, iv, g, v in s.execute(q, {**b, "src": CHAIN_SRC, "syms": part}):
            sym = str(sym).upper()
            key = (sym, _d(e), float(k), _cp(cp))
            if key in out and (out[key]["volume"] or 0) >= (vol or 0):
                continue
            out[key] = {"symbol": sym, "volume": int(vol or 0), "oi": oi, "oi_change": ch, "bid": bid, "ask": ask,
                        "px": _mid(bid, ask), "iv": iv, "gxoi": g, "vxoi": v}
    if bank_syms is not None:
        # 2026-12-10: in oi_chain_eod an adjusted root (MOD1) overwrote the plain contract at the same expiry /
        # strike until the writer fix (greeks/roots.py). The bank keeps the root, so for those names its lines
        # replace the chain's.
        adj = adjusted_names(s, day, syms)
        if adj:
            out = {k: v for k, v in out.items() if v["symbol"] not in adj}
        have = {k[0] for k in out}
        need = sorted({*bank_syms, *adj} - have)
        q = text("SELECT symbol, root, expiry, strike, cp, volume, oi, bid, ask, px_vwap, iv, gxoi, vxoi "
                 "FROM greeks_chain WHERE source = :src AND symbol IN :syms AND ts >= :d0 AND ts < :d1"
                 ).bindparams(bindparam("syms", expanding=True))
        for part in _chunks(need):
            for sym, root, e, k, cp, vol, oi, bid, ask, vwap, iv, g, v in s.execute(q, {**b, "src": BANK_SRC,
                                                                                      "syms": part}):
                sym = str(sym).upper()
                key = ((root or sym).upper(), _d(e), float(k), _cp(cp))
                if key in out and (out[key]["volume"] or 0) >= (vol or 0):
                    continue
                out[key] = {"symbol": sym, "volume": int(vol or 0), "oi": oi, "oi_change": None, "bid": bid,
                            "ask": ask, "px": float(vwap) if vwap else _mid(bid, ask), "iv": iv, "gxoi": g, "vxoi": v}
    return out


def adjusted_names(s: Session, day: date, syms: list[str]) -> set[str]:
    """Names among ``syms`` whose chain-bank chains of ``day`` also list an adjusted root (MOD1 next to MOD)."""
    d0 = datetime.combine(day, datetime.min.time())
    q = text("SELECT DISTINCT symbol, root FROM greeks_chain WHERE source = :src AND symbol IN :syms "
             "AND ts >= :d0 AND ts < :d1 AND root <> ''").bindparams(bindparam("syms", expanding=True))
    out: set[str] = set()
    for part in _chunks(syms):
        for sym, root in s.execute(q, {"src": BANK_SRC, "syms": part, "d0": d0, "d1": d0 + timedelta(days=1)}):
            sym = str(sym).upper()
            if sym not in R.INDEX_SYMBOLS and str(root).upper() != R.base_root(sym):
                out.add(sym)
    return out


def redo_adjusted(sf: Callable, lo: date, hi: date, *, write_top: Callable | None = None,
                  log: Callable = print) -> tuple[dict[date, int], set[str]]:
    """Re-run [lo, hi] (from the first bank day) for the names hit by the MOD / MOD1 root collision: their
    eod_chain rows are deleted, next-day OI reads of every row of theirs are cleared, then run_range rebuilds them
    from the bank's root-keyed lines. Other names' rows are untouched (insert keeps what is on file)."""
    with sf() as s:
        bank0 = first_bank_day(s)
        if bank0 is None:
            return {}, set()
        lo = max(lo, bank0)
        days = sessions(s, lo, hi)
        before = [d for d in sessions(s, lo - timedelta(days=10), lo) if d < lo]
        syms = chain_symbols(s, lo, hi + timedelta(days=1))
        names: set[str] = set()
        for d in days:
            names |= adjusted_names(s, d, syms)
        if names and days:
            b = {"src": SOURCE_EOD, "lo": lo, "hi": hi, "n": sorted(names)}
            s.execute(text("DELETE FROM tas_unusual_contract WHERE source = :src AND symbol IN :n "
                           "AND trade_date >= :lo AND trade_date <= :hi").bindparams(bindparam("n", expanding=True)), b)
            s.execute(text("UPDATE tas_unusual_contract SET oi_next = NULL, oi_read = NULL WHERE symbol IN :n "
                           "AND trade_date >= :p AND trade_date <= :hi").bindparams(bindparam("n", expanding=True)),
                      {**b, "p": before[-1] if before else lo})
            s.commit()
    log(f"unusual_history.redo_adjusted from={lo} to={hi} names={len(names)} {','.join(sorted(names)[:40])}")
    if not names:
        return {}, names
    return run_range(sf, lo, hi, write_top=write_top, log=log), names


def big_print_sides(s: Session, day: date, roots: list[str]) -> dict[Key, tuple[int, int]]:
    """{key: (bought lots, sold lots)} from the >= $25k prints we kept (tas_prints, from 2026-09-22)."""
    if not roots:
        return {}
    q = text("SELECT root, expiry, strike, cp, side, sum(size) FROM tas_prints WHERE trade_date = :d AND root IN :r "
             "GROUP BY root, expiry, strike, cp, side").bindparams(bindparam("r", expanding=True))
    out: dict[Key, list[int]] = defaultdict(lambda: [0, 0])
    for part in _chunks(sorted(set(roots))):
        for root, e, k, cp, side, n in s.execute(q, {"d": day, "r": part}):
            if e is None or k is None:
                continue
            key = (str(root).upper(), _d(e), float(k), _cp(cp))
            sd = str(side or "").lower()
            if sd == "buy":
                out[key][0] += int(n or 0)
            elif sd == "sell":
                out[key][1] += int(n or 0)
    return {k: (v[0], v[1]) for k, v in out.items()}


class Context:
    """Bulk per-run inputs for the context columns: daily bars, earnings dates, market gate, normal premium."""

    def __init__(self, s: Session, lo: date, hi: date):
        self.s, self.lo, self.hi = s, lo, hi
        self.bars: dict[str, list[tuple]] = {}
        self.earn: dict[str, list[date]] = defaultdict(list)
        for sym, d in s.execute(text("SELECT symbol, date FROM earnings_events WHERE date >= :lo AND date <= :hi"),
                                {"lo": lo - timedelta(days=200), "hi": hi + timedelta(days=200)}).all():
            self.earn[str(sym).upper()].append(_d(d))
        self.gate = sorted((_d(d), c) for d, c in s.execute(text(
            "SELECT date, color FROM equity_gate_daily WHERE date <= :hi"), {"hi": hi}).all())

    def bars_of(self, sym: str) -> list[tuple]:
        if sym not in self.bars:
            self.bars[sym] = [(_d(d), float(c), float(h), float(lo)) for d, c, h, lo in self.s.execute(text(
                "SELECT date, close, high, low FROM equity_bars WHERE symbol = :s AND date >= :lo AND date <= :hi "
                "ORDER BY date"), {"s": sym, "lo": self.lo - timedelta(days=400), "hi": self.hi + timedelta(days=12)})
                if c is not None]
        return self.bars[sym]

    def market(self, day: date) -> str | None:
        col = None
        for d, c in self.gate:
            if d >= day:
                break
            col = c
        return col or None


def compass_base(s: Session, day: date) -> tuple[dict, dict]:
    """(opt_vol20, mean prem_usd of the last 20 rows) per name, from compass_daily before ``day``."""
    vol20 = U.load_vol20(s, day)
    prem = {str(k).upper(): float(v) for k, v in s.execute(text(
        "SELECT symbol, avg(prem_usd) FROM compass_daily WHERE prem_usd > 0 AND date < :d AND date >= :lo "
        "GROUP BY symbol"), {"d": day, "lo": day - timedelta(days=30)}).all() if v}
    return vol20, prem


# ---------------------------------------------------------------- one session
def flag_lines(lines: dict[Key, dict], vol20: dict, own: dict) -> list[tuple[Key, dict, float, float | None, float | None]]:
    """Rule v1 on one session's lines -> [(key, line, x_oi, share, base)]."""
    out = []
    for key, ln in lines.items():
        lots = ln["volume"]
        if lots < U.MIN_LOTS or key[0] in U.INDEX_ROOTS or ln["symbol"] in U.INDEX_ROOTS:
            continue
        sym = ln["symbol"]
        base = vol20.get(sym) or own.get(sym)
        oi = ln["oi"] if ln["oi"] is not None else 0          # the chain lists the line: no OI yet = a new contract
        flag, x_oi, share = U.rule(lots, int(oi), base)
        if flag:
            out.append((key, ln, x_oi, share, base))
    return out


def build_rows(day: date, flags: list, *, prev_flags: set, earlier: list[dict[Key, dict]], nxt: dict[Key, dict] | None,
               sides: dict, ctx: Context, prem20: dict, own_prem: dict, market: str | None) -> list[dict]:
    """Table rows (with every context column) for one session's flags."""
    now = eastern_now().replace(tzinfo=None)
    rows = []
    for key, ln, x_oi, share, base in flags:
        root, exp, strike, cp = key
        sym = ln["symbol"]
        bars = ctx.bars_of(sym)
        before = [b for b in bars if b[0] < day]
        today = next((b for b in bars if b[0] == day), None)
        after = [b[1] for b in bars if b[0] > day]
        spot = today[1] if today else None
        lots = ln["volume"]
        prem = lots * 100.0 * (ln["px"] or 0.0)
        buy, sell = sides.get(key, (0, 0))
        accum = sum(1 for d in earlier[-ACCUM_N:] if (x := d.get(key)) is not None
                    and x["volume"] >= 50 and x["volume"] >= max(int(x["oi"] or 0), 1))
        oi_prev = int(ln["oi"] or 0)
        r = {
            "trade_date": day, "root": root, "expiry": exp, "strike": strike, "cp": cp, "symbol": sym,
            "lots": lots, "buy_lots": buy, "sell_lots": sell, "n_prints": 0,  # unknown (NOT NULL)
            "premium_usd": round(prem, 2),
            "avg_price": round(ln["px"], 4) if ln["px"] else None, "spot": spot, "oi_prev": oi_prev,
            "x_oi": round(x_oi, 2), "name_vol20": base, "pct_name": round(share * 100.0, 2) if share is not None else None,
            "otm_pct": round(v, 2) if (v := U.otm_pct(cp, strike, spot)) is not None else None,
            "dte": (exp - day).days, "spread_lots": None, "bid": ln["bid"], "ask": ln["ask"], "iv": ln["iv"],
            "accum_days": accum, "rule": U.RULE, "source": SOURCE_EOD, "ingested_at": now, "ctx_at": now,
        }
        ma = C.ma_context([b[1] for b in before[-260:]], [b[2] for b in before[-260:]],
                          [b[3] for b in before[-260:]], spot, cp)
        r.update({k: ma.get(k) for k in ("trend", "trend_ok", "ext_atr", "invalid_px")})
        lv = ln.get("_day_lines") or []                                    # this name's strikes that day
        r["gamma_level"], r["vanna_level"] = C.levels(lv, spot)
        ne, est, last = C.next_earnings(ctx.earn.get(sym, []), day)
        r["next_earn"], r["earn_est"] = ne, (est if ne else None)
        p20 = prem20.get(sym) or own_prem.get(sym)
        r["prem_x_name"] = round(prem / p20, 3) if p20 else None
        r["market"] = market
        prev_close = before[-1][1] if before else None
        day_move = (spot / prev_close - 1) * 100 if prev_close and spot else None
        merged = {**r, "last_earn": last, "day_move": day_move}
        score, tags = C.informed(merged, day)
        r["informed"], r["informed_tags"] = score, ",".join(tags)
        r["confluence"] = C.confluence(merged, market)
        r["build"] = key in prev_flags or accum >= 1
        if nxt is not None and (n := nxt.get(key)) is not None and n["oi"] is not None:
            r["oi_next"] = int(n["oi"])
            chg = r["oi_next"] - oi_prev
            r["oi_read"] = "opened" if chg >= 0.5 * lots else "closed" if chg < 0 else "mixed"
        r["close_day"] = spot
        r["move_1d"], r["move_5d"] = C.next_moves(after, spot)
        rows.append(r)
    return rows


def top_table(lines: dict[Key, dict], syms: set[str], prev: dict[Key, dict] | None, sides: dict) -> dict:
    """{symbol: [[expiry, strike, cp, volume, oi, vol/oi, oi change, previous day's volume, bought % or None]...]}"""
    by: dict[str, list] = defaultdict(list)
    for key, ln in lines.items():
        if ln["symbol"] in syms and ln["volume"] > 0:
            by[ln["symbol"]].append((key, ln))
    out = {}
    for sym, items in by.items():
        items.sort(key=lambda kv: -kv[1]["volume"])
        rows = []
        for key, ln in items[:TOP_N]:
            oi = int(ln["oi"] or 0)
            pv = prev.get(key) if prev else None
            b, sl = sides.get(key, (0, 0))
            rows.append([key[1].isoformat(), key[2], key[3], ln["volume"], oi,
                         round(ln["volume"] / max(oi, 1), 2), ln["oi_change"],
                         pv["volume"] if pv else None, round(100 * b / (b + sl)) if (b + sl) else None,
                         key[0] if key[0] != sym else None])
        out[sym] = rows
    return out


def insert_rows(s: Session, rows: list[dict]) -> int:
    """Insert; a row already on file for the same contract and day (live tape or an earlier run) is kept."""
    if not rows:
        return 0
    dialect = s.bind.dialect.name if s.bind is not None else "postgresql"
    ins = sqlite_insert if dialect == "sqlite" else pg_insert
    cols = set(TasUnusualContract.__table__.c.keys())
    n = 0
    for start in range(0, len(rows), 500):
        keys = sorted({k for r in rows[start:start + 500] for k in r if k in cols})
        part = [{k: r.get(k) for k in keys} for r in rows[start:start + 500]]   # one shape for a multi-row insert
        res = s.execute(ins(TasUnusualContract).values(part).on_conflict_do_nothing(index_elements=list(U._KEY)))
        n += res.rowcount or 0
    s.commit()
    return n


def fill_next_from_chain(s: Session, day: date, lines: dict[Key, dict]) -> int:
    """oi_next / opened-closed for ``day``'s rows (any source) from the NEXT session's start-of-day OI."""
    from sqlalchemy import select

    n = 0
    for r in s.execute(select(TasUnusualContract).where(TasUnusualContract.trade_date == day,
                                                         TasUnusualContract.oi_next.is_(None))).scalars():
        ln = lines.get((r.root, r.expiry, float(r.strike), r.cp))
        if ln is None or ln["oi"] is None:
            continue
        r.oi_next = int(ln["oi"])
        chg = r.oi_next - (r.oi_prev or 0)
        r.oi_read = "opened" if chg >= 0.5 * (r.lots or 0) else "closed" if chg < 0 else "mixed"
        n += 1
    s.commit()
    return n


def _table_flags(s: Session, day: date) -> set:
    return {(r, _d(e), float(k), c) for r, e, k, c in s.execute(text(
        "SELECT root, expiry, strike, cp FROM tas_unusual_contract WHERE trade_date = :d"), {"d": day}).all()}


# ---------------------------------------------------------------- driver
def run_range(sf: Callable, lo: date, hi: date, *, write_top: Callable | None = None,
              log: Callable = print) -> dict[date, int]:
    """History for every session in [lo, hi]. ``write_top(day, table)`` receives the per-stock top-contracts table.
    Returns {day: rows inserted}. Sessions with no chain on file are skipped (nothing written)."""
    with sf() as s:
        days_all = sessions(s, lo - timedelta(days=40), hi + timedelta(days=12))
        syms = chain_symbols(s, max(lo - timedelta(days=40), FIRST_DAY - timedelta(days=1)), hi + timedelta(days=12))
        bank0 = first_bank_day(s)
        ctx = Context(s, lo, hi)
    pre = [d for d in days_all if d < lo][-WARMUP:]
    todo = [d for d in days_all if lo <= d <= hi]
    nxt_of = {d: (days_all[i + 1] if i + 1 < len(days_all) else None) for i, d in enumerate(days_all)}
    log(f"unusual_history.start from={lo} to={hi} sessions={len(todo)} chain_names={len(syms)} bank_from={bank0}")
    out: dict[date, int] = {}
    earlier: deque = deque(maxlen=ACCUM_N)
    own_tot: dict[str, deque] = defaultdict(lambda: deque(maxlen=20))
    own_prem: dict[str, deque] = defaultdict(lambda: deque(maxlen=20))
    prev_flags: set = set()
    cache: dict[date, dict] = {}

    def lines_for(s: Session, d: date) -> dict:
        if d not in cache:
            bank = None
            if bank0 is not None and d >= bank0:
                bank = sorted(U.load_vol20(s, d).keys())
            cache[d] = load_day(s, d, syms, bank)
        return cache[d]

    for d in pre + todo:
        with sf() as s:
            lines = lines_for(s, d)
            if not lines:
                log(f"unusual_history.skip day={d} (no chain)")
                continue
            if d in todo:
                fill_next_from_chain(s, _prev_day(days_all, d), lines)     # yesterday's flags: opened or closed?
            vol20, prem20 = compass_base(s, d)
            own = {k: mean(v) for k, v in own_tot.items() if len(v) >= 5}
            ownp = {k: mean(v) for k, v in own_prem.items() if len(v) >= 5}
            flags = flag_lines(lines, vol20, own)
            if d in todo:
                nd = nxt_of.get(d)
                nxt = lines_for(s, nd) if nd is not None and nd <= eastern_now().date() else None
                if nxt is not None and not nxt:
                    nxt = None
                roots = sorted({k[0] for k, *_ in flags})
                sides = big_print_sides(s, d, roots)
                by_sym: dict[str, list] = defaultdict(list)
                for k, ln in lines.items():
                    by_sym[ln["symbol"]].append((k[2], ln["gxoi"], ln["vxoi"]))
                for _k, ln, *_ in flags:
                    ln["_day_lines"] = by_sym[ln["symbol"]]
                rows = build_rows(d, flags, prev_flags=prev_flags | _table_flags(s, _prev_day(days_all, d)),
                                  earlier=list(earlier), nxt=nxt, sides=sides, ctx=ctx, prem20=prem20, own_prem=ownp,
                                  market=ctx.market(d))
                out[d] = insert_rows(s, rows)
                if nxt:
                    fill_next_from_chain(s, d, nxt)
                if write_top is not None:
                    prev = earlier[-1] if earlier else None
                    write_top(d, top_table(lines, {ln["symbol"] for _k, ln, *_ in flags}, prev, sides))
                log(f"unusual_history.day day={d} lines={len(lines)} flagged={len(flags)} inserted={out[d]} "
                    f"modlike={sum(1 for r in rows if (r['informed'] or 0) >= C.INFORMED_MIN)}")
        prev_flags = {k for k, *_ in flags}
        earlier.append({k: v for k, v in lines.items() if v["volume"] > 0})   # traded lines only (memory: the bank
        for k in [k for k in cache if k <= d]:                                 # carries ~500k lines a session)
            cache.pop(k, None)
        tot: dict[str, float] = defaultdict(float)
        prm: dict[str, float] = defaultdict(float)
        for ln in lines.values():
            tot[ln["symbol"]] += ln["volume"]
            prm[ln["symbol"]] += ln["volume"] * 100.0 * (ln["px"] or 0.0)
        for k, v in tot.items():
            own_tot[k].append(v)
            own_prem[k].append(prm[k])
    log(f"unusual_history.done sessions={len(out)} rows={sum(out.values())}")
    return out


def _prev_day(days: list[date], d: date) -> date:
    before = [x for x in days if x < d]
    return before[-1] if before else d - timedelta(days=1)
