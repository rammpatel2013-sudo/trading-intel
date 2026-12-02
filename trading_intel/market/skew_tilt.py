"""Skew tilt maths for the cockpit Skew tab (2026-11-25, rule tilt-v0). Pure functions, no I/O.

Mithil 11/24 (gexbot / Fredy Sarmiento "SkewBot tilt"): ATM calls rich vs their 30-day normal, dealers re-price,
then price goes where calls are NOT rich. Our version, tested on 19 days 10/28-11/24 (calls rich near the day's
high: SPX lower 30 min later 8 of 12; near the low: 17 of 24):

  * from one minute-log line of a symbol's same-day expiry (t, x = price, k strikes, ci / pi = our solved IVs):
      atm  = average of the call and put IV interpolated at price
      move = atm x sqrt(minutes to 16:00 / 525,600) x price          (one standard move to the close)
      d    = half a move, kept between 2 and 8 strikes                (SPX: 10-40 pts)
      call tilt = (call IV at price + d  - atm) / atm x 2             (up = calls richer)
      put tilt  = (atm - put IV at price - d) / atm x 2               (down = puts richer; gexbot's sign)
    then a 3-minute trailing median (one bad quote can't fire a signal)
  * normal for that minute = mean and spread of the same minute +-7 over the stored days before today
  * z (in standard deviations) = (tilt - normal mean) / normal spread. The page shows "puts rich" as -z_put so
    up = richer on both lines.
  * trade lines: near-the-money buys over the last 10 minutes (vendor buy count, calls and puts apart) / normal for
    that minute -> "x normal"
The cockpit (cvx_cockpit.html, Skew tab "Tilt + flex") does the same maths in JavaScript on the live minute log.
"""

from __future__ import annotations

import math
from statistics import median

RULE = "tilt-v0"
OPEN_MIN, LAST_MIN = 9 * 60 + 31, 16 * 60          # 09:30 carries the pre-open price. 2026-12-02: runs to the close
                                                   # (was 15:45) - the normal is per minute, so the end-of-day swell
                                                   # is compared with other days' same minute (Fredy's 3:50 setup)
WIN = 7                                            # normal pooled over the same minute +-7
SMOOTH = 3
RICH_Z = 1.5
COOLDOWN = 30
EVENT_FROM, EVENT_TO = 9 * 60 + 45, 15 * 60 + 55     # 2026-12-02: to 15:55 (was 15:30)
LATE_FROM = 15 * 60                                  # "calls rich late near the high": 15:00 on, scored to the close
EARLY_FROM = 9 * 60 + 35                             # 2026-12-02 17:05 'calls cheap + puts rich' starts 9:35 (gexbot 12/02 9:37)
CHEAP_Z, RICHP_Z = -1.5, 1.0                         # calls at least 1.5 sigma cheap AND puts at least 1 sigma rich


def tmin(t: str) -> int:
    h, m = str(t)[:5].split(":")
    return int(h) * 60 + int(m)


def interp(ks: list[float], vs: list[float], x: float) -> float | None:
    pts = [(k, v) for k, v in zip(ks, vs) if v is not None and 0.01 < v < 3]
    for (a, b), (c, d) in zip(pts, pts[1:]):
        if a <= x <= c:
            return b if c == a else b + (d - b) * (x - a) / (c - a)
    return None


def tilt_point(line: dict, step: float) -> dict | None:
    """One minute-log line -> {m, S, atm, tc, tp, sig} or None."""
    try:
        m = tmin(line["t"])
        S = float(line["x"])
        ks = [float(k) for k in line["k"]]
    except (KeyError, TypeError, ValueError):
        return None
    if not (OPEN_MIN <= m <= LAST_MIN) or not S:
        return None
    ci, pi = line.get("ci") or [], line.get("pi") or []
    a, b = interp(ks, ci, S), interp(ks, pi, S)
    if a is None or b is None:
        return None
    atm = (a + b) / 2
    sig = atm * math.sqrt(max(16 * 60 - m, 1) / 525600.0) * S
    d = min(max(0.5 * sig, 2 * step), 8 * step)
    c, p = interp(ks, ci, S + d), interp(ks, pi, S - d)
    if c is None or p is None or atm <= 0:
        return None
    return {"m": m, "S": S, "atm": atm, "tc": (c - atm) / atm * 2, "tp": (atm - p) / atm * 2, "sig": sig}


def near_buys(line: dict, S: float, sig: float, step: float) -> tuple[float, float]:
    """Day-cumulative vendor buy counts near the money (|k - S| <= max(move, 3 strikes))."""
    w = max(sig, 3 * step)
    cb = pb = 0.0
    for i, k in enumerate(line.get("k") or []):
        if abs(float(k) - S) <= w:
            cb += float((line.get("cvb") or [0] * (i + 1))[i] or 0)
            pb += float((line.get("pvb") or [0] * (i + 1))[i] or 0)
    return cb, pb


def day_series(lines: list[dict], step: float) -> list[dict]:
    """A symbol's minute-log lines for one day (time order) -> per-minute points with smoothed tilts and
    10-minute near-money buy counts (c10 / p10)."""
    pts, raw = [], []
    for ln in lines:
        p = tilt_point(ln, step)
        if p is None:
            continue
        p["cb"], p["pb"] = near_buys(ln, p["S"], p["sig"], step)
        raw.append((p["tc"], p["tp"]))
        w = raw[-SMOOTH:]
        p["tc"], p["tp"] = median([x for x, _ in w]), median([y for _, y in w])
        pts.append(p)
    # 10-minute buys: increments of the day-cumulative counters (negative jumps = vendor resets -> 0)
    inc = []
    for i, p in enumerate(pts):
        if i == 0:
            inc.append((0.0, 0.0))
            continue
        inc.append((max(p["cb"] - pts[i - 1]["cb"], 0.0), max(p["pb"] - pts[i - 1]["pb"], 0.0)))
    for i, p in enumerate(pts):
        lo = [j for j in range(max(0, i - 9), i + 1) if pts[i]["m"] - pts[j]["m"] < 10]
        p["c10"] = sum(inc[j][0] for j in lo)
        p["p10"] = sum(inc[j][1] for j in lo)
    return pts


def baseline(days: list[list[dict]]) -> dict[int, dict]:
    """Per minute: mean / spread of tc, tp and mean c10 / p10 over the given days (same minute +-WIN)."""
    by: dict[int, list[dict]] = {}
    for pts in days:
        for p in pts:
            by.setdefault(p["m"], []).append(p)
    out = {}
    for m in range(OPEN_MIN, LAST_MIN + 1):
        pool = [p for k in range(m - WIN, m + WIN + 1) for p in by.get(k, [])]
        if len(pool) < 20:
            continue

        def ms(key: str) -> tuple[float, float]:
            v = [p[key] for p in pool]
            mu = sum(v) / len(v)
            sd = math.sqrt(sum((x - mu) ** 2 for x in v) / len(v))
            return mu, (sd or 1e-9)

        tc, tp = ms("tc"), ms("tp")
        out[m] = {"tc": tc, "tp": tp, "c10": ms("c10")[0], "p10": ms("p10")[0], "n": len(pool),
                  "atm": ms("atm")}   # 2026-12-02 Fuel tile: 0DTE ATM IV normal for this minute
    return out


def score_day(pts: list[dict], base: dict[int, dict]) -> list[dict]:
    """Add z_call, z_put (gexbot sign), puts_rich (= -z_put), pos_in_range, txc / txp (x normal) to each point."""
    hi, lo = -1e18, 1e18
    out = []
    for p in pts:
        b = base.get(p["m"])
        hi, lo = max(hi, p["S"]), min(lo, p["S"])
        if not b:
            continue
        q = dict(p)
        q["zc"] = (p["tc"] - b["tc"][0]) / b["tc"][1]
        q["zp"] = (p["tp"] - b["tp"][0]) / b["tp"][1]
        q["pr"] = -q["zp"]
        q["pos"] = (p["S"] - lo) / (hi - lo) if hi - lo > 3 else 0.5
        q["txc"] = p["c10"] / b["c10"] if b["c10"] > 0 else None
        q["txp"] = p["p10"] / b["p10"] if b["p10"] > 0 else None
        out.append(q)
    return out


def quadrant(zc: float, pr: float, band: float = 1.0) -> str:
    """2x2 map: calls rich / cheap x puts rich / cheap ('normal' inside +-band on either axis)."""
    if abs(zc) < band or abs(pr) < band:
        return "normal"
    return ("calls_rich" if zc > 0 else "calls_cheap") + "_" + ("puts_rich" if pr > 0 else "puts_cheap")


def _where(pos: float) -> str:
    return "high" if pos >= 0.6 else ("low" if pos <= 0.4 else "mid")


def events(scored: list[dict], spikes: list[tuple[int, float]] | None = None) -> list[dict]:
    """tilt-v0 events with SPX change 15 / 30 minutes later. spikes = [(minute, x normal)] from the re-price feed."""
    by_m = {p["m"]: p for p in scored}

    def fwd(m: int, k: int, S: float) -> float | None:
        f = by_m.get(m + k)
        return round(f["S"] - S, 2) if f else None

    last_S = scored[-1]["S"] if scored else None
    last_m = scored[-1]["m"] if scored else 0

    def to_close(S: float) -> float | None:   # SPX at the day's last scored minute (the close once the day is done)
        return round(last_S - S, 2) if last_S is not None and last_m >= LAST_MIN - 5 else None

    out, last = [], {"calls": -999, "puts": -999}
    for p in scored:
        if not (EVENT_FROM <= p["m"] <= EVENT_TO):
            continue
        for side, z in (("calls", p["zc"]), ("puts", p["pr"])):
            if z >= RICH_Z and p["m"] - last[side] >= COOLDOWN:
                last[side] = p["m"]
                out.append({"minute": p["m"], "kind": f"{side}_rich_{_where(p['pos'])}", "z_call": round(p["zc"], 2),
                            "z_put": round(p["zp"], 2), "pos_in_range": round(p["pos"], 2), "spot": p["S"],
                            "chg_15m": fwd(p["m"], 15, p["S"]), "chg_30m": fwd(p["m"], 30, p["S"]),
                            "chg_close": to_close(p["S"]), "strength": None})
    # 2026-12-02 (Fredy Sarmiento 12/01): calls rich after 15:00 with price near the day's high -> calls dumped into
    # the close. Once a day, scored by SPX at the close (tally uses chg_close for *_late kinds).
    for p in scored:
        if LATE_FROM <= p["m"] <= EVENT_TO and p["zc"] >= RICH_Z and p["pos"] >= 0.6:
            out.append({"minute": p["m"], "kind": "calls_rich_late", "z_call": round(p["zc"], 2), "z_put": round(p["zp"], 2),
                        "pos_in_range": round(p["pos"], 2), "spot": p["S"], "chg_15m": fwd(p["m"], 15, p["S"]),
                        "chg_30m": fwd(p["m"], 30, p["S"]), "chg_close": to_close(p["S"]), "strength": None})
            break
    # 2026-12-02 17:05 calls cheap + puts rich (protection bid, upside unwanted) from 9:35, once per 30 min, tagged
    # low / mid / high. 11/03-12/02 (27): higher 30 min later low 9/11, mid 5/6, high 4/10; before 9:45 3/3.
    last_cc = -999
    for p in scored:
        if not (EARLY_FROM <= p["m"] <= EVENT_TO) or p["zc"] > CHEAP_Z or p["pr"] < RICHP_Z or p["m"] - last_cc < COOLDOWN:
            continue
        last_cc = p["m"]
        out.append({"minute": p["m"], "kind": f"cheap_calls_rich_puts_{_where(p['pos'])}", "z_call": round(p["zc"], 2),
                    "z_put": round(p["zp"], 2), "pos_in_range": round(p["pos"], 2), "spot": p["S"],
                    "chg_15m": fwd(p["m"], 15, p["S"]), "chg_30m": fwd(p["m"], 30, p["S"]),
                    "chg_close": to_close(p["S"]), "strength": None})
    # quadrant changes that hold 5 minutes
    run_q, run_start = None, None
    for p in scored:
        q = quadrant(p["zc"], p["pr"])
        if q != run_q:
            run_q, run_start = q, p
            continue
        if run_start is not None and p["m"] - run_start["m"] == 5 and q != "normal" and EVENT_FROM <= run_start["m"] <= EVENT_TO:
            s = run_start
            out.append({"minute": s["m"], "kind": "quad_" + q, "z_call": round(s["zc"], 2), "z_put": round(s["zp"], 2),
                        "pos_in_range": round(s["pos"], 2), "spot": s["S"], "chg_15m": fwd(s["m"], 15, s["S"]),
                        "chg_30m": fwd(s["m"], 30, s["S"]), "chg_close": to_close(s["S"]), "strength": None})
    last_sp = -999
    for m, x in sorted(spikes or []):
        p = by_m.get(m)
        if p is None or m - last_sp < 2 or not (EVENT_FROM <= m <= EVENT_TO):
            continue
        last_sp = m
        out.append({"minute": m, "kind": "spike", "z_call": round(p["zc"], 2), "z_put": round(p["zp"], 2),
                    "pos_in_range": round(p["pos"], 2), "spot": p["S"], "chg_15m": fwd(m, 15, p["S"]),
                    "chg_30m": fwd(m, 30, p["S"]), "chg_close": to_close(p["S"]), "strength": round(x, 2)})
    return out


def tally(rows: list[dict]) -> dict[str, dict]:
    """Past events by kind: how often SPX was lower 30 min later (for *_late kinds: at the close) and the average."""
    out: dict[str, dict] = {}
    for r in rows:
        c = r.get("chg_close") if str(r.get("kind", "")).endswith("_late") else r.get("chg_30m")
        if c is None:
            continue
        t = out.setdefault(r["kind"], {"n": 0, "down": 0, "up": 0, "sum": 0.0})
        t["n"] += 1
        t["down"] += 1 if c < 0 else 0
        t["up"] += 1 if c > 0 else 0      # 2026-12-02 lean-up alerts report "higher"
        t["sum"] += c
    for t in out.values():
        t["avg"] = round(t.pop("sum") / t["n"], 1) if t["n"] else None
    return out
