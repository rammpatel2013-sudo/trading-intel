"""Unusual contracts - context (created 2026-12-05 evening): the checks around a flagged contract.

Mithil 12/05 20:17, after the Flowseidon (@kiantrades) 7-step thread: "Yes" to putting the confirmation steps on each
card, and "some inside info ppl do trade like MOD. MOD option trade was 100% inside info before major news broke. We
need to find that too."

Two read-outs per flagged contract, both from tables we already fill (no vendor calls):

CONFLUENCE 0-5 (Flowseidon steps 2-6): flow (always 1 - it was flagged) + trend agrees with the side (price above a
rising 50-day for calls, below a falling one for puts) + market gate agrees (equity_gate_daily: calls need green /
amber, puts red / amber) + a gamma or vanna level sits between the price and the strike (a magnet in the trade's
direction, from the chain-bank close) + entry not stretched (within 2 ATRs of the 21-day average).

MOD-LIKE PATTERN 0-8 (what pre-news informed buying tends to look like - descriptive, NOT proof of anything):
    otm        >= 10% out of the money
    bought     >= 60% of the signed lots at the ask
    single     <= 20% of the lots are spread legs (a bet, not a structure / hedge)
    no_earn    no earnings in the next 30 days or the last 3 (an earnings bet explains the size)
    calm       the stock moved <= 5% on the day (the news is not out yet)
    worked     busiest minute in >= 5 trades (an order split up) OR the same line traded >= its OI on an earlier day
    horizon    7-150 days to expiry (leverage, not a long-term hedge)
    big        >= 10% of the stock's normal day of contracts OR >= 15% of its normal day of premium
MOD 190 call, Fri 12/04: 8 of 8 (33% OTM, clips at 15:55, Thursday 154 lots vs 34 OI, next earnings ~Feb, -3.7% day).
"what happened next" = the stock's move to the next close and the 5th close (move_1d / move_5d), so the pattern can
be scored against later news / gaps once enough days are banked. Descriptive only (rule 4).
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import mean

from sqlalchemy import text
from sqlalchemy.orm import Session

INFORMED_MIN = 6          # MOD-LIKE badge at this score or more

# PICKS v2 (2026-12-10, Mithil "yes" to tightening MOD-like): the 0-8 score above gave 335 / 542 / 401 MOD-like lines on
# the first live days 12/07-12/09 (live rows almost always earn "single" + "worked"), so the page needs a short list.
# A PICK is the biggest-premium line per stock per session that passes ALL of these (thresholds picked so the real
# MOD 190C of 12/04 still passes - it was only 9.7% of MOD's normal day and its side was not seen):
PICK_X_OI = 5.0           # >= 5x open interest (MOD 6.4x)
PICK_OTM = 15.0           # >= 15% out of the money (MOD 33%)
PICK_DTE = (30, 150)      # 30-150 days to expiry (MOD 105)
PICK_PREM = 250_000.0     # >= $250K premium (MOD ~$585K)
PICK_PXN, PICK_PCT = 0.20, 8.0   # big for the stock: >= 20% of its normal premium day OR >= 8% of its normal contracts
PICK_BOUGHT, PICK_SIGNED = 0.6, 0.5  # live tape only: >= half the lots signed and >= 60% of those bought
# plus no earnings within 30 days / last 3 (the stored no_earn tag). EOD history rows skip the bought test (sides only
# from $25K+ prints). Real data: 7 / 7 / 7 picks on 12/07 / 12/08 / 12/09 (tape + next-morning EOD lines); 42 in
# 6/18-12/04 on 17 sessions (most from late Nov, when the chain covers ~1,550 names).
# Descriptive list, NOT a signal (rule 4): best-20-day move hit >= 15% for ~30% of picks vs ~21% for all OTM 14-150d
# flags, n = 10 - too few to call an edge (doc claude/unusual-picks-v2-20261210.md).


def pick_ok(r: dict) -> bool:
    """One flagged line (table columns) passes the v2 PICK gates (before the one-per-stock cut)."""
    if (r.get("x_oi") or 0) < PICK_X_OI or (r.get("otm_pct") if r.get("otm_pct") is not None else -1) < PICK_OTM:
        return False
    if not PICK_DTE[0] <= (r.get("dte") or 0) <= PICK_DTE[1] or (r.get("premium_usd") or 0) < PICK_PREM:
        return False
    if (r.get("prem_x_name") or 0) < PICK_PXN and (r.get("pct_name") or 0) < PICK_PCT:
        return False
    if "no_earn" not in (r.get("informed_tags") or "").split(","):
        return False
    if r.get("source") != "eod_chain":
        b, sl, lots = r.get("buy_lots") or 0, r.get("sell_lots") or 0, r.get("lots") or 0
        if not lots or b + sl < PICK_SIGNED * lots or b < PICK_BOUGHT * (b + sl):
            return False
    return True


def mark_picks(rows: list[dict]) -> int:
    """Set r["pick"] = True on the biggest-premium passing line per (session, stock); returns how many."""
    best: dict = {}
    for r in rows:
        r["pick"] = False
        if pick_ok(r):
            k = (r.get("trade_date"), r.get("symbol") or r.get("root"))
            if k not in best or (r.get("premium_usd") or 0) > (best[k].get("premium_usd") or 0):
                best[k] = r
    for r in best.values():
        r["pick"] = True
    return len(best)


# 2026-12-14 (cockpit clean-up Part C, Mithil: "my idea is to find stock whale trade not index"): the WHALE tag on a
# flagged single-stock contract. All four: big for the name, repeated, one clear side on the trade tags, and the
# next-day open interest says it OPENED ("pending" until that check lands; "closed" / "mixed" = not a whale).
WHALE_PREM = 250_000.0      # >= $250K premium on the contract
WHALE_BIG_PXN = 0.15        # ... and big for the name: >= 15% of its normal day's $ premium, or >= 10% of its volume
WHALE_BIG_PCT = 10.0
WHALE_SIDE = 0.7            # >= 70% of the signed lots on one side (bought or sold)


def whale_tag(r: dict, same_side_lines: int = 1) -> str | None:
    """'confirmed' | 'pending' | None for one flagged row (table columns). same_side_lines = how many flagged lines the
    same stock had that session on the same side (calls bought + puts sold count as one side, the bullish one)."""
    if (r.get("premium_usd") or 0) < WHALE_PREM:
        return None
    if (r.get("prem_x_name") or 0) < WHALE_BIG_PXN and (r.get("pct_name") or 0) < WHALE_BIG_PCT:
        return None
    b, sl = r.get("buy_lots") or 0, r.get("sell_lots") or 0
    if not (b + sl) or max(b, sl) < WHALE_SIDE * (b + sl):
        return None
    if (r.get("accum_days") or 0) < 1 and (r.get("peak_min_prints") or 0) < 5 and same_side_lines < 2:
        return None   # repeats: built over days, worked over many prints in a minute, or several lines the same way
    rd = r.get("oi_read")
    if rd == "opened":
        return "confirmed"
    return "pending" if rd is None else None


def whale_lean(r: dict) -> str | None:
    """bull / bear for the same-side count: calls bought or puts sold = bull."""
    b, sl = r.get("buy_lots") or 0, r.get("sell_lots") or 0
    if not (b + sl):
        return None
    bought = b >= sl
    return "bull" if (r.get("cp") == "C") == bought else "bear"


def mark_whales(rows: list[dict]) -> int:
    """Set r["whale"] on every row (None when not a whale). Returns how many confirmed + pending."""
    count: dict = {}
    for r in rows:
        k = (r.get("trade_date"), r.get("symbol"), whale_lean(r))
        count[k] = count.get(k, 0) + 1
    n = 0
    for r in rows:
        r["whale"] = whale_tag(r, count.get((r.get("trade_date"), r.get("symbol"), whale_lean(r)), 1))
        n += r["whale"] is not None
    return n


def pick_sql() -> str:
    """The same gates as pick_ok as a SQL predicate on tas_unusual_contract (constants only, no user input)."""
    return (f"(x_oi >= {PICK_X_OI} AND otm_pct >= {PICK_OTM} AND dte BETWEEN {PICK_DTE[0]} AND {PICK_DTE[1]} "
            f"AND premium_usd >= {PICK_PREM} AND (COALESCE(prem_x_name, 0) >= {PICK_PXN} OR "
            f"COALESCE(pct_name, 0) >= {PICK_PCT}) AND (',' || COALESCE(informed_tags, '') || ',') LIKE '%,no_earn,%' "
            f"AND (source = 'eod_chain' OR (lots > 0 AND COALESCE(buy_lots, 0) + COALESCE(sell_lots, 0) >= "
            f"{PICK_SIGNED} * lots AND COALESCE(buy_lots, 0) >= {PICK_BOUGHT} * (COALESCE(buy_lots, 0) + "
            f"COALESCE(sell_lots, 0)))))")


# ---------------------------------------------------------------- pure (tests/flow/test_unusual_context.py)
def _sma(xs: list[float], n: int) -> float | None:
    return mean(xs[-n:]) if len(xs) >= n else None


def ma_context(closes: list[float], highs: list[float], lows: list[float], spot: float | None, cp: str) -> dict:
    """Daily history (oldest first, BEFORE today) + today's price -> trend text, trend_ok, ext_atr, invalid_px."""
    if not closes or not spot:
        return {}
    xs = [*closes, spot]
    out: dict = {}
    mas = {n: _sma(xs, n) for n in (8, 21, 50, 200)}
    above = [str(n) for n, m in mas.items() if m is not None and spot > m]
    below = [str(n) for n, m in mas.items() if m is not None and spot <= m]
    m50, m50_old = mas[50], _sma(xs[:-5], 50) if len(xs) > 55 else None
    slope = None if m50 is None or m50_old is None else ("rising" if m50 > m50_old * 1.002 else
                                                        "falling" if m50 < m50_old * 0.998 else "flat")
    reclaimed = False
    L = len(xs)
    if m50 is not None and spot > m50 and L >= 56:
        for j in range(1, 6):                          # one of the 5 closes before today was under its 50-day
            if xs[L - 1 - j] <= mean(xs[L - j - 50:L - j]):
                reclaimed = True
                break
    parts = []
    if above:
        parts.append("above " + "/".join(above))
    if below:
        parts.append("below " + "/".join(below))
    if slope:
        parts.append(f"50-day {slope}")
    if reclaimed:
        parts.append("reclaimed 50-day")
    out["trend"] = " · ".join(parts)[:80]
    if m50 is not None and slope:
        out["trend_ok"] = (spot > m50 and slope == "rising") if cp == "C" else (spot < m50 and slope == "falling")
    trs = []
    for i in range(1, len(closes)):
        h, lo, pc = highs[i], lows[i], closes[i - 1]
        if h is None or lo is None:
            continue
        trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    atr = mean(trs[-14:]) if len(trs) >= 14 else None
    if atr and mas[21]:
        out["ext_atr"] = round((spot - mas[21]) / atr, 2)
    win_l = [v for v in lows[-20:] if v is not None]
    win_h = [v for v in highs[-20:] if v is not None]
    if cp == "C" and win_l:
        out["invalid_px"] = round(min(win_l), 2)
    elif cp == "P" and win_h:
        out["invalid_px"] = round(max(win_h), 2)
    return out


def levels(rows: list[tuple], spot: float | None, span: float = 0.4) -> tuple[float | None, float | None]:
    """(gamma_level, vanna_level): strikes with the largest total |gamma| / |vanna| exposure within +-40% of price.
    rows = (strike, gxoi, vxoi) per contract from one chain-bank close."""
    if not rows or not spot:
        return None, None
    g, v = {}, {}
    for k, gx, vx in rows:
        if k is None or abs(k / spot - 1) > span:
            continue
        g[k] = g.get(k, 0.0) + abs(gx or 0.0)
        v[k] = v.get(k, 0.0) + abs(vx or 0.0)
    gl = max(g, key=g.get) if g and max(g.values()) > 0 else None
    vl = max(v, key=v.get) if v and max(v.values()) > 0 else None
    return gl, vl


def next_earnings(dates: list[date], day: date) -> tuple[date | None, bool, date | None]:
    """(next date, is_estimate, last date) from the stored earnings dates. No future row -> last + 91-day steps."""
    past = [d for d in dates if d < day]
    fut = sorted(d for d in dates if d >= day)
    last = max(past) if past else None
    if fut:
        return fut[0], False, last
    if last is None:
        return None, True, None
    nxt = last
    while nxt < day:
        nxt += timedelta(days=91)
    return nxt, True, last


def informed(r: dict, day: date) -> tuple[int, list[str]]:
    """MOD-like pattern score (0-8) and the checks met, for one flagged row (dict with the table's columns)."""
    tags = []
    if (r.get("otm_pct") or -1) >= 10:
        tags.append("otm")
    signed = (r.get("buy_lots") or 0) + (r.get("sell_lots") or 0)
    if signed and (r.get("buy_lots") or 0) >= 0.6 * signed:
        tags.append("bought")
    if (r.get("lots") or 0) and r.get("spread_lots") is not None and r["spread_lots"] <= 0.2 * r["lots"]:  # unknown: no point
        tags.append("single")
    ne, last = r.get("next_earn"), r.get("last_earn")
    if (ne is None or ne > day + timedelta(days=30)) and (last is None or last < day - timedelta(days=3)):
        tags.append("no_earn")
    if r.get("day_move") is not None and abs(r["day_move"]) <= 5.0:
        tags.append("calm")
    if (r.get("peak_min_prints") or 0) >= 5 or (r.get("accum_days") or 0) >= 1:
        tags.append("worked")
    if 7 <= (r.get("dte") or 0) <= 150:
        tags.append("horizon")
    if (r.get("pct_name") or 0) >= 10 or (r.get("prem_x_name") or 0) >= 0.15:
        tags.append("big")
    return len(tags), tags


def confluence(r: dict, market: str | None) -> int:
    n = 1                                                                   # flow: it was flagged
    n += bool(r.get("trend_ok"))
    if market:
        n += (market in ("green", "amber")) if r["cp"] == "C" else (market in ("red", "amber"))
    spot, k = r.get("spot"), r.get("strike")
    if spot and k:
        lo, hi = sorted((spot, k))
        n += any(lv is not None and lo < lv <= hi for lv in (r.get("gamma_level"), r.get("vanna_level")))
    n += r.get("ext_atr") is not None and abs(r["ext_atr"]) <= 2.0
    return n


# ---------------------------------------------------------------- loaders (owner tables, read only)
class NameCache:
    """Per-day cache of the per-stock inputs (bars, levels, earnings, normal premium), one load per name per day."""

    def __init__(self, day: date):
        self.day, self.names, self.lines, self.gate = day, {}, {}, None

    def market(self, s: Session) -> str | None:
        if self.gate is None:
            self.gate = s.execute(text("SELECT color FROM equity_gate_daily WHERE date < :d ORDER BY date DESC "
                                       "LIMIT 1"), {"d": self.day}).scalar() or ""
        return self.gate or None

    def name(self, s: Session, sym: str) -> dict:
        if sym in self.names:
            return self.names[sym]
        d = self.day
        bars = s.execute(text("SELECT close, high, low FROM equity_bars WHERE symbol = :s AND date < :d "
                              "ORDER BY date DESC LIMIT 260"), {"s": sym, "d": d}).all()[::-1]
        earn = [x if isinstance(x, date) else date.fromisoformat(str(x)) for (x,) in s.execute(text(
            "SELECT date FROM earnings_events WHERE symbol = :s AND date >= :lo"),
            {"s": sym, "lo": d - timedelta(days=200)}).all()]
        prem = [float(x) for (x,) in s.execute(text(
            "SELECT prem_usd FROM compass_daily WHERE symbol = :s AND date < :d AND prem_usd > 0 "
            "ORDER BY date DESC LIMIT 20"), {"s": sym, "d": d}).all()]
        last_ts = s.execute(text("SELECT max(ts) FROM greeks_chain WHERE symbol = :s AND source = 'cvforge_bank' "
                                 "AND ts >= :lo AND ts < :hi"), {"s": sym, "lo": d - timedelta(days=10), "hi": d}).scalar()
        lv = [] if last_ts is None else [(float(k), g, v) for k, g, v in s.execute(text(
            "SELECT strike, gxoi, vxoi FROM greeks_chain WHERE symbol = :s AND source = 'cvforge_bank' AND ts = :t"),
            {"s": sym, "t": last_ts}).all()]
        ne, est, last = next_earnings(earn, d)
        out = {"closes": [float(c) for c, _, _ in bars], "highs": [h for _, h, _ in bars], "lows": [lo for _, _, lo in bars],
               "earn": (ne, est, last), "prem20": mean(prem) if prem else None, "bank": lv}
        self.names[sym] = out
        return out

    def accum(self, s: Session, sym: str, root: str, expiry: date, strike: float, cp: str) -> int:
        """Earlier sessions (of the last 5 chain-bank closes) when this line traded at least its open interest."""
        key = (root, expiry, strike, cp)
        if key not in self.lines:
            rows = s.execute(text(
                "SELECT ts, volume, oi FROM greeks_chain WHERE symbol = :s AND source = 'cvforge_bank' AND ts >= :lo "
                "AND ts < :hi AND root = :r AND expiry = :e AND strike = :k AND cp = :c ORDER BY ts DESC LIMIT 5"),
                {"s": sym, "lo": self.day - timedelta(days=10), "hi": self.day, "r": root, "e": expiry, "k": strike,
                 "c": cp}).all()
            self.lines[key] = sum(1 for _, v, oi in rows if (v or 0) >= 50 and (v or 0) >= max(oi or 0, 1))
        return self.lines[key]


def enrich_row(s: Session, cache: NameCache, r: dict) -> dict:
    """All context columns for one flagged row (dict of the table's columns). Returns the columns to write."""
    nm = cache.name(s, r["symbol"])
    out = ma_context(nm["closes"], nm["highs"], nm["lows"], r.get("spot"), r["cp"])
    out.setdefault("trend", None)
    out.setdefault("trend_ok", None)
    out.setdefault("ext_atr", None)
    out.setdefault("invalid_px", None)
    out["gamma_level"], out["vanna_level"] = levels(nm["bank"], r.get("spot"))
    ne, est, last = nm["earn"]
    out["next_earn"], out["earn_est"] = ne, est if ne else None
    out["prem_x_name"] = round((r.get("premium_usd") or 0) / nm["prem20"], 3) if nm["prem20"] else None
    out["accum_days"] = cache.accum(s, r["symbol"], r["root"], r["expiry"], float(r["strike"]), r["cp"])
    out["market"] = cache.market(s)
    prev = nm["closes"][-1] if nm["closes"] else None
    day_move = (r["spot"] / prev - 1) * 100 if prev and r.get("spot") else None
    merged = {**r, **out, "last_earn": last, "day_move": day_move}
    score, tags = informed(merged, cache.day)
    out["informed"], out["informed_tags"] = score, ",".join(tags)
    out["confluence"] = confluence(merged, out["market"])
    out["build"] = bool(r.get("build")) or out["accum_days"] >= 1
    return out


def next_moves(closes_after: list[float], close_day: float | None) -> tuple[float | None, float | None]:
    """(% to the next close, % to the 5th close) - None until those closes exist."""
    if not close_day:
        return None, None
    m1 = round((closes_after[0] / close_day - 1) * 100, 2) if len(closes_after) >= 1 else None
    m5 = round((closes_after[4] / close_day - 1) * 100, 2) if len(closes_after) >= 5 else None
    return m1, m5


def enrich_day(s: Session, day: date, cache: NameCache, now, every_min: int = 15) -> int:  # noqa: ANN001
    """Fill / refresh the context columns of ``day``'s flagged rows (each row at most every ``every_min``)."""
    from sqlalchemy import select

    from trading_intel.memory.models import TasUnusualContract

    cols = TasUnusualContract.__table__.c.keys()
    n = 0
    for row in s.execute(select(TasUnusualContract).where(TasUnusualContract.trade_date == day)).scalars():
        if row.ctx_at is not None and (now - row.ctx_at).total_seconds() < every_min * 60:
            continue
        r = {k: getattr(row, k) for k in cols}
        try:
            for k, v in enrich_row(s, cache, r).items():
                setattr(row, k, v)
        except Exception:  # noqa: BLE001 - one bad name must not stop the rest
            continue
        row.ctx_at = now
        n += 1
    s.commit()
    return n


def fill_moves(s: Session, day: date) -> int:
    """What happened next: the stock's close that day and its move to the next / 5th close (equity_bars)."""
    from sqlalchemy import select

    from trading_intel.memory.models import TasUnusualContract

    rows = list(s.execute(select(TasUnusualContract).where(TasUnusualContract.trade_date == day,
                                                           TasUnusualContract.move_5d.is_(None))).scalars())
    n, cache = 0, {}
    for r in rows:
        if r.symbol not in cache:
            bars = s.execute(text("SELECT date, close FROM equity_bars WHERE symbol = :s AND date >= :d "
                                  "ORDER BY date LIMIT 6"), {"s": r.symbol, "d": day}).all()
            cache[r.symbol] = [(d if isinstance(d, date) else date.fromisoformat(str(d)), float(c)) for d, c in bars]
        bars = cache[r.symbol]
        c0 = next((c for d, c in bars if d == day), None)
        if c0 is None:
            continue
        r.close_day = c0
        r.move_1d, r.move_5d = next_moves([c for d, c in bars if d > day], c0)
        n += 1
    s.commit()
    return n
