"""NYSE + Nasdaq breadth from our own daily bars (2026-11-22, monday1 #6).

Replaces the "needs NYSE+Nasdaq new-high/new-low counts (not collected)" gaps on the bottom checklist.
Universe = every actively-trading NYSE / Nasdaq common stock FMP lists (company-screener, no ETFs / funds),
about 1,900 + 3,400 names. Per session and per group (nyse / nasdaq / nyse_nasdaq):

    advancers / decliners      close vs the prior close
    up_volume / down_volume    the session volume of advancing / declining stocks
    points_gained / points_lost  dollars gained by the rising / lost by the falling stocks (Lowry's second half,
                               2026-12-21); prices of $5,000+ and 60%+ jumps left out, one name would drown the rest
    up4 / down4                stocks up / down 4%+ on the day
    new_highs / new_lows       high >= the highest high of the prior 251 sessions (low <= lowest low);
                               names with fewer than 200 prior sessions are not counted (no 52-week history)
    pct_above_50 / _200        close above its 50 / 200-session average
    n_constituents             names with a bar that day and the day before

These are COMMON STOCKS on the two exchanges, not the exchanges' official all-issue counts (which include
ETFs, preferreds and units) — about 15-25% fewer names, so thresholds are stated as a share of issues too.
Pure functions; the job (scheduler/jobs/exchange_breadth.py) fetches and banks.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Iterable

GROUPS = ("nyse", "nasdaq", "nyse_nasdaq")
LOOKBACK = 251      # prior sessions for a 52-week high / low
MAX_PX, MAX_JUMP = 5000.0, 0.60     # points only: BRK-A-size prices and split glitches
MIN_HISTORY = 200   # prior sessions needed before a name counts for highs / lows


def per_symbol(bars: list[dict], days: Iterable[date]) -> dict[date, dict[str, Any]]:
    """One stock: {day: {chg, vol, hi52, lo52, a50, a200}} for each wanted day that has a bar and a prior bar.
    ``bars`` = [{date, high, low, close, volume}] in any order. Rolling windows (pandas) so a one-year
    back-fill of ~5,300 names stays fast."""
    import pandas as pd

    b = sorted((x for x in bars if x.get("close")), key=lambda x: x["date"])
    if len(b) < 2:
        return {}
    df = pd.DataFrame(b)
    c = df["close"].astype(float)
    h = df["high"].fillna(df["close"]).astype(float) if "high" in df else c
    lo = df["low"].fillna(df["close"]).astype(float) if "low" in df else c
    v = df["volume"].fillna(0).astype(float) if "volume" in df else c * 0
    prior_hi = h.shift(1).rolling(LOOKBACK, min_periods=MIN_HISTORY).max()
    prior_lo = lo.shift(1).rolling(LOOKBACK, min_periods=MIN_HISTORY).min()
    ma50 = c.rolling(50).mean()
    ma200 = c.rolling(200).mean()
    chg = c / c.shift(1) - 1
    want = set(days)
    out: dict[date, dict[str, Any]] = {}
    for i, d in enumerate(df["date"]):
        if i == 0 or d not in want or pd.isna(chg.iat[i]):
            continue
        row: dict[str, Any] = {"chg": float(chg.iat[i]), "vol": float(v.iat[i])}
        if c.iat[i] < MAX_PX and abs(chg.iat[i]) < MAX_JUMP:
            row["pts"] = float(c.iat[i] - c.iat[i - 1])
        if not pd.isna(prior_hi.iat[i]):
            row["hi52"] = bool(h.iat[i] >= prior_hi.iat[i])
            row["lo52"] = bool(lo.iat[i] <= prior_lo.iat[i])
        if not pd.isna(ma50.iat[i]):
            row["a50"] = bool(c.iat[i] > ma50.iat[i])
        if not pd.isna(ma200.iat[i]):
            row["a200"] = bool(c.iat[i] > ma200.iat[i])
        out[d] = row
    return out


def new_acc() -> dict:
    return {g: defaultdict(lambda: defaultdict(float)) for g in GROUPS}


def fold(acc: dict, by_day: dict[date, dict[str, Any]], ex: str | None) -> None:
    """Add one stock's per-day rows into the running totals (streaming: bars need not stay in memory)."""
    if ex not in ("nyse", "nasdaq"):
        return
    for d, r in by_day.items():
        for g in (ex, "nyse_nasdaq"):
            a = acc[g][d]
            a["n"] += 1
            if r["chg"] > 0:
                a["adv"] += 1
                a["upv"] += r["vol"]
            elif r["chg"] < 0:
                a["dec"] += 1
                a["downv"] += r["vol"]
            p = r.get("pts", 0.0)
            a["ptsup"] += max(p, 0.0)
            a["ptsdn"] += max(-p, 0.0)
            a["up4"] += r["chg"] >= 0.04
            a["down4"] += r["chg"] <= -0.04
            if "hi52" in r:
                a["nh"] += bool(r["hi52"])
                a["nl"] += bool(r["lo52"])
            if "a50" in r:
                a["n50"] += 1
                a["a50"] += bool(r["a50"])
            if "a200" in r:
                a["n200"] += 1
                a["a200"] += bool(r["a200"])


def finalize(acc: dict) -> dict[str, dict[date, dict[str, Any]]]:
    out: dict[str, dict[date, dict[str, Any]]] = {}
    for g in GROUPS:
        out[g] = {}
        for d, a in sorted(acc[g].items()):
            adv, dec = int(a["adv"]), int(a["dec"])
            out[g][d] = {
                "advancers": adv, "decliners": dec, "net_adv": adv - dec,
                "up_volume": int(a["upv"]), "down_volume": int(a["downv"]),
                "points_gained": round(a["ptsup"], 2), "points_lost": round(a["ptsdn"], 2),
                "up4": int(a["up4"]), "down4": int(a["down4"]),
                "new_highs": int(a["nh"]), "new_lows": int(a["nl"]),
                "pct_above_50": round(100 * a["a50"] / a["n50"]) if a["n50"] else None,
                "pct_above_200": round(100 * a["a200"] / a["n200"]) if a["n200"] else None,
                "n_constituents": int(a["n"]),
            }
    return out


def aggregate(rows_by_sym: dict[str, dict[date, dict[str, Any]]], exch_by_sym: dict[str, str]
              ) -> dict[str, dict[date, dict[str, Any]]]:
    """Sum the per-stock rows into {group: {day: breadth columns}}."""
    acc = new_acc()
    for sym, by_day in rows_by_sym.items():
        fold(acc, by_day, exch_by_sym.get(sym))
    return finalize(acc)


def with_ad_line(rows: dict[date, dict[str, Any]], start_level: float | None) -> dict[date, dict[str, Any]]:
    """Cumulative A-D line through the window, starting from the banked level before it (0 if none)."""
    level = float(start_level or 0.0)
    for d in sorted(rows):
        level += rows[d]["net_adv"]
        rows[d]["ad_line"] = level
    return rows


# ── checklist reads (used by synthesis/brief_tape) ─────────────────────────────
SPIKE_SHARE, SUPER_SHARE = 0.10, 0.20     # new lows as a share of issues
SPIKE_COUNT, SUPER_COUNT = 500, 1000      # the classic NYSE+Nasdaq counts, kept as an OR


def spike_reads(days: list[date], new_lows: list[int | None], n: list[int | None],
                spx: dict[date, float]) -> dict[str, Any]:
    """Last 10 sessions of combined NYSE+Nasdaq breadth (oldest first).

    spike       = a day with new lows >= 500 or >= 10% of issues
    super spike = a day with new lows >= 1,000 or >= 20% of issues
    bounce      = after that day, new lows at or below half of the spike AND SPX closed above the spike-day close
    """
    out: dict[str, Any] = {"spike_day": None, "super_day": None, "bounce": False, "super_bounce": False,
                           "latest_lows": new_lows[-1] if new_lows else None, "peak_lows": None}
    pts = [(d, lo, k) for d, lo, k in zip(days, new_lows, n) if lo is not None and k]
    if not pts:
        return out
    pk = max(pts, key=lambda p: p[1])
    out["peak_lows"], out["peak_day"] = pk[1], pk[0]
    spikes = [p for p in pts if p[1] >= SPIKE_COUNT or p[1] >= SPIKE_SHARE * p[2]]
    supers = [p for p in pts if p[1] >= SUPER_COUNT or p[1] >= SUPER_SHARE * p[2]]

    def bounced(p) -> bool:
        after = [q for q in pts if q[0] > p[0]]
        if not after or p[0] not in spx:
            return False
        last = after[-1]
        return last[1] <= 0.5 * p[1] and spx.get(last[0], 0) > spx[p[0]]
    if spikes:
        s = max(spikes, key=lambda p: p[1])
        out["spike_day"], out["spike_lows"] = s[0], s[1]
        out["bounce"] = bounced(s)
    if supers:
        s = max(supers, key=lambda p: p[1])
        out["super_day"], out["super_lows"] = s[0], s[1]
        out["super_bounce"] = bounced(s)
    return out
