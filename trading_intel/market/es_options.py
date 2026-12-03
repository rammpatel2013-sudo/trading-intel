"""ES (E-mini S&P 500) futures-option gamma map maths (2026-12-03). Pure functions - no network, no DB.

Schwab serves ES option quotes (bid / ask / mark / open interest / volume / strike / expiry) but no IV or greeks, so IV is
solved here from the mark with Black-76 (underlying = the ES future the option settles into) and gamma follows.
Sign convention (as SpotGamma-style maps): calls +, puts -, i.e. dealers assumed long customer-sold calls / short customer
puts. Dollar gamma = gamma x OI x 50 x F^2 x 1% = $ of delta dealers rebalance for a 1% move. Open interest is the
PRIOR day's (the exchange updates it overnight); price / IV are live. This is a model of the book, not of dealer flow.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
MONTH = "FGHJKMNQUVXZ"  # Jan..Dec
QUARTERS = (3, 6, 9, 12)
MULT = 50.0
RATE = 0.04
MAX_WEEKLY_DAYS = 45
MAX_QUARTER_DAYS = 200


def third_friday(y: int, m: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(4 - d.weekday()) % 7)
    return d + timedelta(days=14)


def month_code(y: int, m: int) -> str:
    return f"{MONTH[m - 1]}{y % 100:02d}"


def add_months(y: int, m: int, n: int) -> tuple[int, int]:
    k = y * 12 + (m - 1) + n
    return k // 12, k % 12 + 1


def future_symbols(today: date, n: int = 3) -> list[tuple[str, date]]:
    """Next n quarterly ES futures that have not expired: [('/ESZ26', expiry date)]."""
    out: list[tuple[str, date]] = []
    y, m = today.year, today.month
    for i in range(0, 12):
        yy, mm = add_months(y, m, i)
        if mm in QUARTERS:
            exp = third_friday(yy, mm)
            if exp >= today:
                out.append((f"/ES{month_code(yy, mm)}", exp))
            if len(out) == n:
                break
    return out


def weekly_roots() -> list[str]:
    """Schwab roots for ES weeklies (Mon E1A-E5A, Tue ..B, Wed ..C, Thu ..D, Fri EW1-EW4) plus the monthly/quarterly ES."""
    roots = [f"E{w}{c}" for c in "ABCD" for w in range(1, 6)]
    roots += [f"EW{w}" for w in range(1, 5)]
    roots.append("ES")
    return roots


def option_symbol(root: str, mcode: str, cp: str, strike: float) -> str:
    k = int(strike) if float(strike).is_integer() else strike
    return f"./{root}{mcode}{cp}{k}"


def discovery_symbols(today: date, fut: float) -> list[str]:
    """One call symbol per (root, month) near spot - a valid row means that expiry exists."""
    k = int(round(fut / 25.0) * 25)
    codes = []
    for i in range(0, 4):
        yy, mm = add_months(today.year, today.month, i)
        codes.append(month_code(yy, mm))
    out = []
    for root in weekly_roots():
        for c in codes:
            out.append(option_symbol(root, c, "C", k))
    return out


def ladder(fut: float, dte: int) -> list[int]:
    """Strikes worth asking for: every 5 pts near the money, every 25 pts further out."""
    near = 250 if dte <= 7 else 150
    far = 300 if dte <= 7 else (700 if dte <= 45 else 1200)
    lo, hi = fut - far, fut + far
    ks = set()
    k = int(math.floor(lo / 25.0) * 25)
    while k <= hi:
        ks.add(k)
        k += 25
    k = int(math.floor((fut - near) / 5.0) * 5)
    while k <= fut + near:
        ks.add(k)
        k += 5
    return sorted(ks)


def expiry_date(ms: float) -> date:
    return datetime.fromtimestamp(ms / 1000.0, timezone.utc).astimezone(ET).date()


# ---- Black-76 ----------------------------------------------------------------------------------------------------
def _n(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _phi(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def b76_price(f: float, k: float, t: float, v: float, cp: str, r: float = RATE) -> float:
    if t <= 0 or v <= 0:
        return max(0.0, (f - k) if cp == "C" else (k - f)) * math.exp(-r * max(t, 0))
    s = v * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * s * s) / s
    d2 = d1 - s
    df = math.exp(-r * t)
    return df * ((f * _n(d1) - k * _n(d2)) if cp == "C" else (k * _n(-d2) - f * _n(-d1)))


def b76_gamma(f: float, k: float, t: float, v: float, r: float = RATE) -> float:
    if t <= 0 or v <= 0 or f <= 0 or k <= 0:
        return 0.0
    s = v * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * s * s) / s
    return math.exp(-r * t) * _phi(d1) / (f * s)


def implied_vol(price: float, f: float, k: float, t: float, cp: str, r: float = RATE) -> float | None:
    """Bisection on Black-76; None when the price is below intrinsic / above the cap or t is gone."""
    if t <= 0 or price <= 0 or f <= 0 or k <= 0:
        return None
    df = math.exp(-r * t)
    intrinsic = df * max(0.0, (f - k) if cp == "C" else (k - f))
    if price < intrinsic + 0.01:
        return None
    lo, hi = 0.01, 3.0
    if b76_price(f, k, t, hi, cp, r) < price:
        return None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if b76_price(f, k, t, mid, cp, r) < price:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def years_to(exp: date, now: datetime) -> float:
    end = datetime.combine(exp, time(16, 0), tzinfo=ET)
    sec = max((end - now.astimezone(ET)).total_seconds(), 300.0)  # floor 5 min so 0DTE gamma stays finite
    return sec / (365.0 * 86400.0)


def _px(row: dict) -> float | None:
    b, a, m, last = row.get("bid"), row.get("ask"), row.get("mark"), row.get("last")
    if b and a and b > 0 and a >= b and (a - b) <= max(2.0, 0.6 * (a + b) / 2):
        return (a + b) / 2.0
    if m and m > 0:
        return float(m)
    return float(last) if last and last > 0 else None


# ---- the map -----------------------------------------------------------------------------------------------------
def build_book(rows: list[dict], fut_for: dict[date, float], now: datetime) -> dict:
    """rows: parsed option quotes {exp: date, strike, cp, bid, ask, mark, last, oi, vol}. Returns per-contract records."""
    by_leg: dict[tuple[date, float], dict[str, dict]] = {}
    for r in rows:
        by_leg.setdefault((r["exp"], float(r["strike"])), {})[r["cp"]] = r
    contracts, skipped = [], 0
    for (exp, k), legs in by_leg.items():
        f = fut_for.get(exp)
        if not f:
            continue
        t = years_to(exp, now)
        order = ("C", "P") if k >= f else ("P", "C")  # IV from the out-of-the-money leg
        iv = None
        for cp in order:
            leg = legs.get(cp)
            px = _px(leg) if leg else None
            iv = implied_vol(px, f, k, t, cp) if px else None
            if iv:
                break
        for cp, leg in legs.items():
            oi = float(leg.get("oi") or 0)
            if oi <= 0:
                continue
            if not iv:
                skipped += 1
                continue
            contracts.append({"exp": exp, "k": k, "cp": cp, "oi": oi, "vol": float(leg.get("vol") or 0), "iv": iv, "t": t, "f": f})
    return {"contracts": contracts, "skipped": skipped}


def dollar_gamma(c: dict, shift: float = 0.0) -> float:
    """$ delta change per 1% ES move for one strike-expiry-side, signed (calls +, puts -), with ES moved `shift` points."""
    f = c["f"] + shift
    g = b76_gamma(f, c["k"], c["t"], c["iv"])
    sign = 1.0 if c["cp"] == "C" else -1.0
    return sign * g * c["oi"] * MULT * f * f * 0.01


def summarize(contracts: list[dict], spot: float, window: float = 0.05) -> dict:
    """Strike table + levels (call wall, put wall, flip) + net-gamma curve for one book."""
    strikes: dict[float, dict] = {}
    for c in contracts:
        row = strikes.setdefault(c["k"], {"k": c["k"], "call_oi": 0.0, "put_oi": 0.0, "call_gex": 0.0, "put_gex": 0.0, "vol": 0.0,
                                          "call_vol": 0.0, "put_vol": 0.0, "call_van": 0.0, "put_van": 0.0})
        g = dollar_gamma(c)
        van = b76_vanna(c["f"], c["k"], c["t"], c["iv"]) * c["oi"] * MULT * c["f"] * 0.01
        if c["cp"] == "C":
            row["call_oi"] += c["oi"]
            row["call_gex"] += g
            row["call_vol"] += c["vol"]
            row["call_van"] += van
        else:
            row["put_oi"] += c["oi"]
            row["put_gex"] += g
            row["put_vol"] += c["vol"]
            row["put_van"] -= van  # puts negative, as for gamma
        row["vol"] += c["vol"]
    table = sorted(strikes.values(), key=lambda r: r["k"])
    for r in table:
        r["net"] = r["call_gex"] + r["put_gex"]
    near = [r for r in table if abs(r["k"] - spot) <= spot * window]
    above = [r for r in near if r["k"] >= spot and r["call_gex"] > 0]
    below = [r for r in near if r["k"] <= spot and r["put_gex"] < 0]
    call_wall = max(above, key=lambda r: r["call_gex"])["k"] if above else None
    put_wall = min(below, key=lambda r: r["put_gex"])["k"] if below else None
    curve = []
    steps = 41
    for i in range(steps):
        s = spot * (1 - 0.03 + 0.06 * i / (steps - 1))
        tot = 0.0
        for c in contracts:
            tot += dollar_gamma(c, s - spot)
        curve.append({"s": round(s, 2), "net": tot})
    flip = None
    for a, b in zip(curve, curve[1:]):
        if a["net"] == 0 or (a["net"] < 0) != (b["net"] < 0):
            w = abs(a["net"]) / (abs(a["net"]) + abs(b["net"])) if (a["net"] or b["net"]) else 0
            cand = a["s"] + (b["s"] - a["s"]) * w
            if flip is None or abs(cand - spot) < abs(flip - spot):
                flip = round(cand, 2)
    total = sum(r["net"] for r in table)
    return {
        "strikes": [{k: (round(v, 1) if isinstance(v, float) else v) for k, v in r.items()} for r in near],
        "call_wall": call_wall, "put_wall": put_wall, "flip": flip, "net_gex": round(total, 1),
        "curve": [{"s": c["s"], "net": round(c["net"], 1)} for c in curve],
        "contracts": len(contracts),
    }


def grid_gamma(contracts: list[dict], prices: list[float], spot: float, minutes_ahead: float = 0.0) -> list[float]:
    """Net dollar gamma ($ per 1% move) at each ES price in `prices`, optionally `minutes_ahead` later (time decay;
    contracts already expired by then drop out). Same book / sign convention as summarize()."""
    out = []
    dt = minutes_ahead / (365.0 * 1440.0)
    for p in prices:
        tot = 0.0
        for c in contracts:
            t = c["t"] - dt
            if t <= 0 or c["t"] * 365.0 * 1440.0 <= minutes_ahead:
                continue
            tot += dollar_gamma({**c, "t": max(t, 300.0 / (365.0 * 86400.0))}, p - spot)
        out.append(tot)
    return out


def b76_vanna(f: float, k: float, t: float, v: float, r: float = RATE) -> float:
    """d(delta)/d(vol) for a Black-76 option (same for calls and puts): -e^{-rT} phi(d1) d2 / sigma."""
    if t <= 0 or v <= 0 or f <= 0 or k <= 0:
        return 0.0
    s = v * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * s * s) / s
    return -math.exp(-r * t) * _phi(d1) * (d1 - s) / v


def grid_vanna(contracts: list[dict], prices: list[float], spot: float) -> list[float]:
    """Net dollar vanna at each ES price: $ of delta dealers rebalance per 1 vol point (calls +, puts -, as for gamma)."""
    out = []
    for p in prices:
        tot = 0.0
        for c in contracts:
            f = c["f"] + (p - spot)
            sign = 1.0 if c["cp"] == "C" else -1.0
            tot += sign * b76_vanna(f, c["k"], c["t"], c["iv"]) * c["oi"] * MULT * f * 0.01
        out.append(tot)
    return out


def zero_cross(prices: list[float], vals: list[float], spot: float) -> float | None:
    """Zero crossing of vals(prices) nearest to spot (linear), or None."""
    best = None
    for (p0, v0), (p1, v1) in zip(zip(prices, vals), zip(prices[1:], vals[1:])):
        if v0 == 0 or (v0 < 0) != (v1 < 0):
            w = abs(v0) / (abs(v0) + abs(v1)) if (v0 or v1) else 0.0
            x = p0 + (p1 - p0) * w
            if best is None or abs(x - spot) < abs(best - spot):
                best = x
    return round(best, 2) if best is not None else None
