"""Rarity flow (created 2026-11-28, build-queue 0m; from the Rhodie House "live-rarity-flow" channel).

How unusual is a contract's flow for THAT name, not in raw dollars? Per contract traded on day D (from the tape):

* ``vs_oi``      contracts traded / open interest of that contract before the session (chain bank, greeks_chain).
                 >= 1 means more traded today than existed - the classic "size over OI".
* ``vs_root``    the contract's premium / the name's normal day of tape premium (median over clean sessions,
                 a session with no print counts as 0). 0.5 = this one contract is half a normal day for the name.
* ``root_day``   the name's whole tape today / its normal day (busy day for the name).
* ``new_contract`` the exact contract never printed in the lookback; ``new_strike`` no expiry ever printed that
                 strike + call/put in the lookback.

Score 0-100 = points (table POINTS below), capped. Labels: >= 70 "very rare", >= 50 "rare". Descriptor only
(rule 4) - nothing here says buy or sell. Financing-tagged notional is taken out first.

Clean sessions: the tape history is uneven (Sep-Oct banked $250k+ prints only; capture was off 10/28-11/04 and
11/06-11/11). A session counts as clean when the number of names on the tape that day is >= CLEAN_FRAC of the
80th-percentile name count of the lookback. Baselines use clean sessions only; ``baseline_ok`` is False until a
name has MIN_CLEAN clean sessions behind it (first trustworthy read ~20 clean sessions after the 11/12 full tape).

Owner tables only: tas_prints (target day, when still inside the raw retention), tas_daily_contract (history and
fallback for the target day), greeks_chain source cvforge_bank (the chain bank: whole chains for ~1,600 names, root filled; OI = prior close). Nothing stored - computed on read (DB rule: one truth).
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

INDEX_ROOTS = frozenset({"SPX", "SPXW", "SPXO", "SPY", "QQQ", "IWM", "NDX", "NDXP", "RUT", "RUTW", "XSP", "VIX",
                         "VIXW", "DIA"})
LOOKBACK = 60          # sessions of history
CLEAN_FRAC = 0.5       # a clean session carries >= half the usual number of names
MIN_CLEAN = 20         # clean sessions behind a name before its baseline is trusted
MIN_NOTIONAL = 250_000.0

# (threshold, points) - highest matching threshold wins in each group
POINTS = {
    "vs_oi": ((1.0, 30), (0.5, 20), (0.25, 10)),
    "vs_root": ((1.0, 25), (0.5, 15), (0.25, 8)),
    "root_day": ((3.0, 20), (2.0, 10)),
}
NEW_CONTRACT_PTS = 15
NEW_STRIKE_PTS = 10


def _pts(group: str, x: float | None) -> int:
    if x is None:
        return 0
    for thr, p in POINTS[group]:
        if x >= thr:
            return p
    return 0


def score(c: dict) -> tuple[int, list[str]]:
    """Points + the reasons, from one contract dict (vs_oi, vs_root, root_day, new_contract, new_strike)."""
    why: list[str] = []
    s = 0
    for g, txt in (("vs_oi", "size {:.1f}x OI"), ("vs_root", "{:.2f}x a normal day for the name"),
                   ("root_day", "name {:.1f}x its normal tape")):
        p = _pts(g, c.get(g))
        if p:
            s += p
            why.append(txt.format(c[g]))
    if c.get("new_contract"):
        s += NEW_CONTRACT_PTS
        why.append("first print in this contract")
    if c.get("new_strike"):
        s += NEW_STRIKE_PTS
        why.append("new strike for the name")
    return min(100, s), why


def label(s: int) -> str:
    return "very rare" if s >= 70 else "rare" if s >= 50 else "usual"


def clean_sessions(names_per_day: dict[date, int]) -> set[date]:
    """Sessions whose name count is >= CLEAN_FRAC of the 80th-percentile count."""
    if not names_per_day:
        return set()
    counts = sorted(names_per_day.values())
    ref = counts[min(len(counts) - 1, int(0.8 * (len(counts) - 1) + 0.5))]
    return {d for d, n in names_per_day.items() if n >= CLEAN_FRAC * ref}


def root_baseline(day_notional: dict[date, float], clean: set[date]) -> float | None:
    """Median daily tape premium over clean sessions (missing session = 0)."""
    if not clean:
        return None
    return statistics.median(day_notional.get(d, 0.0) for d in clean)


def rank(contracts: list[dict], history: list[dict], oi: dict[tuple, float], day: date, *,
         min_notional: float = MIN_NOTIONAL, include_index: bool = False, top: int = 25) -> dict:
    """Pure core. ``contracts``: the target day's per-contract rows (root, expiry, strike, cp, notional, size,
    buy_notional, sell_notional, avg_delta, spot, financing_notional). ``history``: prior per-contract rows
    (trade_date, root, expiry, strike, cp, notional). ``oi``: {(root, expiry, strike, cp): open interest}."""
    names_per_day: dict[date, set] = defaultdict(set)
    root_day: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    seen_contract: set[tuple] = set()
    seen_strike: set[tuple] = set()
    for h in history:
        d = h["trade_date"]
        names_per_day[d].add(h["root"])
        root_day[h["root"]][d] += float(h.get("notional") or 0.0)
        seen_contract.add((h["root"], h["expiry"], float(h["strike"] or 0), h["cp"]))
        seen_strike.add((h["root"], float(h["strike"] or 0), h["cp"]))
    clean = clean_sessions({d: len(v) for d, v in names_per_day.items()})
    hist_roots = set(root_day)

    today_root: dict[str, float] = defaultdict(float)
    for c in contracts:
        today_root[c["root"]] += max(0.0, float(c.get("notional") or 0) - float(c.get("financing_notional") or 0))

    base_cache: dict[str, tuple[float | None, int]] = {}
    out = []
    for c in contracts:
        r = c["root"]
        if not include_index and r in INDEX_ROOTS:
            continue
        usd = max(0.0, float(c.get("notional") or 0) - float(c.get("financing_notional") or 0))
        if usd < min_notional:
            continue
        if r not in base_cache:
            n_clean = sum(1 for d in clean if root_day[r].get(d, 0.0) > 0)
            base_cache[r] = (root_baseline(root_day[r], clean), n_clean)
        base, n_clean = base_cache[r]
        key = (r, c["expiry"], float(c["strike"] or 0), c["cp"])
        o = oi.get(key)
        size = float(c.get("size") or 0)
        row = {
            "root": r, "expiry": c["expiry"].isoformat() if c.get("expiry") else None,
            "strike": float(c["strike"] or 0), "cp": c["cp"],
            "dte": (c["expiry"] - day).days if c.get("expiry") else None,
            "notional": round(usd), "size": int(size),
            "side": _side(c), "buy_notional": round(float(c.get("buy_notional") or 0)),
            "sell_notional": round(float(c.get("sell_notional") or 0)),
            "delta": c.get("avg_delta"), "spot": c.get("spot"),
            "otm_pct": _otm(c),
            "oi": int(o) if o else None,
            "vs_oi": round(size / o, 2) if o else None,
            "vs_root": round(usd / base, 2) if base else None,
            "root_day": round(today_root[r] / base, 2) if base else None,
            "new_contract": key not in seen_contract,
            "new_strike": (r, key[2], c["cp"]) not in seen_strike,
            "baseline_ok": n_clean >= MIN_CLEAN,
            "clean_sessions": n_clean,
        }
        if r not in hist_roots:
            row["new_contract"] = row["new_strike"] = False   # no history for the name: "new" means nothing
        row["score"], row["why"] = score(row)
        row["label"] = label(row["score"])
        out.append(row)
    out.sort(key=lambda x: (-x["score"], -x["notional"]))
    return {"day": day.isoformat(), "clean_sessions": len(clean), "lookback_sessions": len(names_per_day),
            "trusted": len(clean) >= MIN_CLEAN, "n_scored": len(out),
            "n_rare": sum(1 for x in out if x["score"] >= 50), "rows": out[:top]}


def _side(c: dict) -> str:
    b, s = float(c.get("buy_notional") or 0), float(c.get("sell_notional") or 0)
    if b + s <= 0:
        return "unsigned"
    return "bought" if b >= 1.5 * s else "sold" if s >= 1.5 * b else "mixed"


def _otm(c: dict) -> float | None:
    k, s = c.get("strike"), c.get("spot")
    if not k or not s:
        return None
    x = (float(k) / float(s) - 1) * 100
    return round(x if c["cp"] == "C" else -x, 1)


# ---------------------------------------------------------------- DB read
DAY_PRINTS_SQL = text("""
SELECT root, expiry, strike, cp,
       sum(notional) AS notional, sum(size) AS size,
       sum(CASE WHEN side = 'buy' THEN notional ELSE 0 END) AS buy_notional,
       sum(CASE WHEN side = 'sell' THEN notional ELSE 0 END) AS sell_notional,
       sum(CASE WHEN is_financing THEN notional ELSE 0 END) AS financing_notional,
       avg(delta) AS avg_delta, avg(spot) AS spot
  FROM tas_prints WHERE trade_date = :d AND root IS NOT NULL AND strike IS NOT NULL
 GROUP BY root, expiry, strike, cp""")

DAY_ROLLUP_SQL = text("""
SELECT root, expiry, strike, cp, total_notional AS notional, total_size AS size, buy_notional, sell_notional,
       financing_notional, avg_delta, spot
  FROM tas_daily_contract WHERE trade_date = :d""")

HIST_SQL = text("""
SELECT trade_date, root, expiry, strike, cp, total_notional AS notional
  FROM tas_daily_contract
 WHERE trade_date IN (SELECT DISTINCT trade_date FROM tas_daily_contract WHERE trade_date < :d
                      ORDER BY trade_date DESC LIMIT :n)""")

OI_SQL = text("""
SELECT DISTINCT ON (root, expiry, strike, cp) root, expiry, strike, cp, oi
  FROM greeks_chain
 WHERE source = 'cvforge_bank' AND symbol IN :roots AND root IN :roots AND ts < :d1 AND ts >= :d0
   AND oi IS NOT NULL
 ORDER BY root, expiry, strike, cp, ts DESC""").bindparams(bindparam("roots", expanding=True))


def _rows(session: Session, sql, **kw) -> list[dict]:
    return [dict(r._mapping) for r in session.execute(sql, kw)]


def load_oi(session: Session, roots: list[str], day: date) -> dict[tuple, float]:
    """Latest OI per contract filed before the end of ``day`` (the chain bank's first run carries last close's OI)."""
    from datetime import timedelta

    if not roots:
        return {}
    try:
        rows = _rows(session, OI_SQL, roots=sorted(set(roots)), d0=day - timedelta(days=5),
                     d1=day + timedelta(days=1))
    except Exception:          # SQLite in tests has no DISTINCT ON
        session.rollback()
        rows = []
    return {(r["root"], r["expiry"], float(r["strike"]), r["cp"]): float(r["oi"]) for r in rows if r["oi"]}


def rare_flow(session: Session, day: date | None = None, *, top: int = 25, min_notional: float = MIN_NOTIONAL,
              include_index: bool = False, lookback: int = LOOKBACK) -> dict:
    """Rank the day's contracts by rarity. Target day from tas_prints (raw) when present, else tas_daily_contract."""
    if day is None:
        r = session.execute(text("SELECT max(trade_date) FROM tas_prints")).scalar()
        day = r if isinstance(r, date) else date.fromisoformat(str(r)) if r else None
        if day is None:
            return {"day": None, "rows": [], "note": "no tape"}
    contracts = _rows(session, DAY_PRINTS_SQL, d=day)
    src = "tas_prints"
    if not contracts:
        contracts, src = _rows(session, DAY_ROLLUP_SQL, d=day), "tas_daily_contract"
    for c in contracts:
        for k in ("expiry",):
            if isinstance(c.get(k), str):
                c[k] = date.fromisoformat(c[k])
    hist = _rows(session, HIST_SQL, d=day, n=lookback)
    for h in hist:
        for k in ("trade_date", "expiry"):
            if isinstance(h.get(k), str):
                h[k] = date.fromisoformat(h[k])
    big = [c["root"] for c in contracts if float(c.get("notional") or 0) >= min_notional]
    oi = load_oi(session, big, day)
    res = rank(contracts, hist, oi, day, min_notional=min_notional, include_index=include_index, top=top)
    res["source"] = src
    return res
