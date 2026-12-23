"""exposure_snap_read.py - created 2026-12-20 (Mithil 06:34: "snapshot of this view every 30 min from 10 am to 3:30
with this kind of annotation and whats happening to volatility. posted on discord").

The pure part of the Exposure snapshot (no files, no browser, no network - unit tested):
  * zones()      - A / B (below price), LID / UP (above) on one index's Vanna Net 0DTE bars, the same rule the
                   2026-12-17 14:03 hand markup used
  * agreement()  - does SPY / QQQ show the same zone (in % from its own price) as SPX
  * vol_read()   - what implied vol did: 0DTE ATM now / 30 min ago / open, same-strike moves, skew vs normal
  * story()      - plain words: what happened, what is behind it, why it matters, what to watch

Bars come from the cockpit page's own exGreekCalc (Exposure -> By greek -> Vanna, Net, 0DTE), so the zones sit on
exactly what the tab draws. A description, not a signal - nothing here writes to the signals table.
"""

from __future__ import annotations

import math

BIG = 0.35           # a strike counts toward a zone when its bar is >= 35% of the biggest bar on ITS side of price
PUT_HEAVY = 0.15     # an opposite-sign bar above price (puts outweigh calls there) >= 15% of the biggest = a lid
AGREE_TOL = 0.10     # % of price (~1-2 SPX strikes): two zones agree when their % ranges overlap within this
RICH_Z = 1.5         # skew tab rule (tilt-v0): 1.5 sigma vs normal for this minute = rich / cheap


def _clusters(ks: list[float], step: float) -> list[list[float]]:
    out: list[list[float]] = []
    for k in sorted(ks):
        if out and k - out[-1][-1] <= step * 1.01:
            out[-1].append(k)
        else:
            out.append([k])
    return out


def zones(rows: list[tuple[float, float]], S: float, step: float) -> dict:
    """rows = [(strike, net vanna $)]. Returns {"A","B","LID","UP"}: each {"lo","hi","put"} or None, plus "max"."""
    rows = [(float(k), float(v)) for k, v in rows if v is not None]
    if not rows:
        return {"A": None, "B": None, "LID": None, "UP": None, "max": 0.0}
    mx = max(abs(v) for _, v in rows) or 1e-9
    lo_k, hi_k = S - step * 0.5, S + step * 0.5          # the strike AT price belongs to neither side
    mx_dn = max((abs(v) for k, v in rows if k < lo_k), default=0.0) or 1e-9   # each side on its own scale: one
    mx_up = max((v for k, v in rows if k > hi_k and v > 0), default=0.0) or 1e-9   # giant bar must not hide the other
    below = sorted(_clusters([k for k, v in rows if k < lo_k and abs(v) >= BIG * mx_dn], step), key=lambda c: -c[-1])
    # above price: call-heavy (positive) bars make the clusters; negative bars there are put-heavy lids (below)
    above = sorted(_clusters([k for k, v in rows if k > hi_k and v > 0 and v >= BIG * mx_up], step), key=lambda c: c[0])
    z = lambda c, put=False: {"lo": c[0], "hi": c[-1], "put": put}  # noqa: E731
    out = {"A": z(below[0]) if below else None, "B": z(below[1]) if len(below) > 1 else None,
           "LID": None, "UP": None, "max": mx}
    # above price the vanna kernel is positive: a NEGATIVE bar there means puts outweigh calls (SPY 718 on 12/17)
    puts = sorted(k for k, v in rows if k > hi_k and v < 0 and abs(v) >= PUT_HEAVY * max(mx_up, mx_dn))
    cand = []
    if puts:
        cand.append(([puts[0]], True))
    if above:
        cand.append((above[0], False))
    if cand:
        c, put = min(cand, key=lambda x: x[0][0])
        out["LID"] = z(c, put)
        nxt = [a for a in above if a[0] > c[-1]]
        if nxt:
            out["UP"] = z(nxt[0])
    return out


def pct_range(zn: dict | None, S: float) -> tuple[float, float] | None:
    if not zn or not S:
        return None
    return ((zn["lo"] - S) / S * 100, (zn["hi"] - S) / S * 100)


def agreement(z_by: dict[str, dict], s_by: dict[str, float], role: str) -> int:
    """How many of SPX / SPY / QQQ show a zone on the same side of price overlapping SPX's ``role`` zone, in % from
    each index's own price (SPY / QQQ zones of any role count: they need not rank the same)."""
    ref = pct_range(z_by.get("SPX", {}).get(role), s_by.get("SPX", 0))
    if ref is None:
        return 0
    side = ("A", "B") if role in ("A", "B") else ("LID", "UP")
    n = 1
    for sym in ("SPY", "QQQ"):
        for r2 in side:
            r = pct_range(z_by.get(sym, {}).get(r2), s_by.get(sym, 0))
            if r and r[0] - AGREE_TOL <= ref[1] and ref[0] <= r[1] + AGREE_TOL:
                n += 1
                break
    return n


# ----------------------------------------------------------------- volatility
def interp(ks: list[float], vs: list[float], x: float) -> float | None:
    pts = [(float(k), v) for k, v in zip(ks, vs) if v is not None and 0.01 < v < 3]
    for (a, b), (c, d) in zip(pts, pts[1:]):
        if a <= x <= c:
            return b if c == a else b + (d - b) * (x - a) / (c - a)
    return None


def interp_any(ks: list[float], vs: list[float], x: float) -> float | None:
    """Straight-line value at x (prices, not IVs: no IV range filter)."""
    pts = [(float(k), float(v)) for k, v in zip(ks, vs) if v is not None]
    for (a, b), (c, d) in zip(pts, pts[1:]):
        if a <= x <= c:
            return b if c == a else b + (d - b) * (x - a) / (c - a)
    return None


def atm_iv(line: dict) -> float | None:
    S, ks = float(line["x"]), [float(k) for k in line["k"]]
    a, b = interp(ks, line.get("ci") or [], S), interp(ks, line.get("pi") or [], S)
    return None if a is None or b is None else (a + b) / 2


def strike_iv(line: dict, k: float, S: float) -> float | None:
    """IV at one fixed strike, from the out-of-the-money side (puts below price, calls at/above)."""
    ks = [float(x) for x in line["k"]]
    side = line.get("pi") if k < S else line.get("ci")
    return interp(ks, side or [], k)


def tilt(line: dict, step: float) -> tuple[float, float] | None:
    """Skew tab (tilt-v0) raw call / put tilt at this minute: wing IV vs ATM, half a move away."""
    S, ks = float(line["x"]), [float(k) for k in line["k"]]
    a = atm_iv(line)
    if not a:
        return None
    h, m = str(line["t"])[:5].split(":")
    mins = max(16 * 60 - (int(h) * 60 + int(m)), 1)
    sig = a * math.sqrt(mins / 525600.0) * S
    d = min(max(0.5 * sig, 2 * step), 8 * step)
    c, p = interp(ks, line.get("ci") or [], S + d), interp(ks, line.get("pi") or [], S - d)
    if c is None or p is None:
        return None
    return (c - a) / a * 2, (a - p) / a * 2


def skew_z(line: dict, step: float, norm: dict | None) -> tuple[float | None, float | None]:
    """(calls z, puts z) vs the skew tab's normal for this minute (skew_norm.json sym block). Up = richer."""
    t = tilt(line, step)
    if t is None or not norm or norm.get("m0") is None:
        return None, None
    h, m = str(line["t"])[:5].split(":")
    q = int(h) * 60 + int(m) - int(norm["m0"])

    def at(key):
        a = norm.get(key) or []
        return a[q] if 0 <= q < len(a) else None

    mc, sc, mp, sp = at("tc_mu"), at("tc_sd"), at("tp_mu"), at("tp_sd")
    zc = (t[0] - mc) / sc if mc is not None and sc else None
    zp = -(t[1] - mp) / sp if mp is not None and sp else None
    return zc, zp


def vol_read(now: dict, ago: dict | None, first: dict | None, step: float, straddle: float | None,
             norm: dict | None) -> dict:
    """Minute-log lines (now / 30 min ago / first after the open) for ONE index -> the vol numbers."""
    S = float(now["x"])
    a_now = atm_iv(now)
    a_ago = atm_iv(ago) if ago else None
    a_open = atm_iv(first) if first else None
    move = max(straddle or (a_now or 0.2) * math.sqrt(120 / 525600.0) * S, 3 * step)   # at least 3 strikes out
    ks = [round((S - move) / step) * step, round(S / step) * step, round((S + move) / step) * step]
    fixed = []
    for k in ks:
        n, o = strike_iv(now, k, S), (strike_iv(ago, k, S) if ago else None)
        fixed.append({"k": k, "now": n, "chg": None if n is None or o is None else n - o})
    zc, zp = skew_z(now, step, norm)
    return {"S": S, "atm": a_now, "atm_chg30": None if a_now is None or a_ago is None else a_now - a_ago,
            "atm_chg_open": None if a_now is None or a_open is None else a_now - a_open,
            "fixed": fixed, "calls_z": zc, "puts_z": zp,
            "t_ago": ago.get("t") if ago else None, "S_ago": float(ago["x"]) if ago else None, "S_open": float(first["x"]) if first else None}


def _pts(x: float | None) -> str:
    return "–" if x is None else "%+.1f" % (x * 100)


def skew_words(zc: float | None, zp: float | None) -> str:
    if zc is None or zp is None:
        return "skew vs normal: not enough history"
    c = "calls rich" if zc >= RICH_Z else "calls cheap" if zc <= -RICH_Z else "calls normal"
    p = "puts rich" if zp >= RICH_Z else "puts cheap" if zp <= -RICH_Z else "puts normal"
    return "%s (%+.1fσ), %s (%+.1fσ) vs normal for this time" % (c, zc, p, zp)


def fixed_words(fixed: list[dict]) -> str:
    """Same-strike moves -> what people did: put below price, ATM, call above."""
    dn, at, up = (fixed + [{}, {}, {}])[:3]
    dc, uc = dn.get("chg"), up.get("chg")
    if dc is None or uc is None:
        return "same-strike vol: not enough data yet"
    if dc < -0.005 and uc > 0.005:
        return "protection being sold while upside calls get bid"
    if dc > 0.005 and uc < -0.005:
        return "people paying up for protection; upside calls offered"
    if dc > 0.005 and uc > 0.005:
        return "vol bid on both sides - someone wants movement"
    if dc < -0.005 and uc < -0.005:
        return "vol sold on both sides - calm, time decay"
    return "same-strike vol little changed"


# ----------------------------------------------------------------- story
def _fmt_z(zn: dict | None, dp: int) -> str:
    if not zn:
        return "none"
    f = "%." + str(dp) + "f"
    lo, hi = f % zn["lo"], f % zn["hi"]
    return (lo if lo == hi else lo + "-" + hi) + (" (put-heavy)" if zn.get("put") else "")


def head(T: str, S: float, v: dict, long_gamma: bool | None, prior_close: float | None) -> str:
    """Price against YESTERDAY'S CLOSE, then the last 30 minutes (from 09:35 when 30 minutes ago was before the open:
    the minute log repeats yesterday's price until 09:31 - the 12/21 and 12/22 10:00 posts read it as a move)."""
    out = "%s ET · SPX %s" % (T, format(int(round(S)), ","))
    if prior_close:
        out += " · %+.0f vs yesterday's close" % (S - prior_close)
    if v.get("S_ago") is not None:
        out += " · %+.0f %s" % (S - v["S_ago"], span(T, v.get("t_ago")))
    g = "dealers long gamma (moves get damped)" if long_gamma else "dealers short gamma (moves can speed up)" \
        if long_gamma is not None else "gamma side unknown"
    return out + " · " + g


def span(T: str, t_ago: str | None) -> str:
    """'in 30 min', or 'since 9:35' when the window is shorter."""
    if not t_ago:
        return "in 30 min"
    m = [int(x[:2]) * 60 + int(x[3:5]) for x in (T, t_ago)]
    return "in 30 min" if m[0] - m[1] >= 28 else "since %d:%s" % (int(t_ago[:2]), t_ago[3:5])


def story(T: str, S: float, v: dict, z: dict, agree: dict[str, int], long_gamma: bool | None, vz_close: float | None,
          vix: float | None, prior_close: float | None = None, plan_lines: list[str] | None = None) -> list[str]:
    """Plain lines, SPX first: header, the if / then lines (exposure_snap_plan), vol, what is behind it, why."""
    out = [head(T, S, v, long_gamma, prior_close)] + list(plan_lines or [])
    a = v.get("atm")
    iv = "Vol: 0DTE IV %.1f%% (%s pts %s, %s since 9:35)" % (a * 100, _pts(v.get("atm_chg30")), span(T, v.get("t_ago")),
                                                             _pts(v.get("atm_chg_open"))) if a else "Vol: no ATM IV"
    late = " Last hour: 0DTE IV jumps around as time runs out - read it with care." if T >= "15:00" else ""
    out.append(iv + ("; VIX %.1f" % vix if vix else "") + "." + late)
    out.append("Behind it: " + fixed_words(v.get("fixed") or []) + "; " + skew_words(v.get("calls_z"), v.get("puts_z")) + ".")
    if vz_close is not None and long_gamma is not None:
        if long_gamma and vz_close > S:
            out.append("Vanna: long gamma + vanna zero ABOVE price at %.0f = the cap into the close "
                       "(your rule: long gamma, vanna works the top)." % vz_close)
        elif long_gamma:
            out.append("Vanna: the vanna zero (%.0f) is BELOW price - no vanna cap above right now (your rule "
                       "reads it in long gamma only when it sits above price)." % vz_close)
        elif vz_close < S:
            out.append("Vanna: short gamma + vanna zero BELOW price at %.0f = the floor to watch "
                       "(your rule: short gamma, vanna works the bottom)." % vz_close)
        else:
            out.append("Vanna: short gamma and the vanna zero (%.0f) is ABOVE price - no vanna floor under "
                       "us (your rule reads it in short gamma only when it sits below price)." % vz_close)
    if not plan_lines:                                             # no day plan this time: the vanna zones, as before
        out.append("Watch (vanna zones, the day plan could not be read): down %s (%d/3 agree) then %s · up %s (%d/3) then "
                   "%s. A break counts when all 3 move through together."
                   % (_fmt_z(z.get("A"), 0), agree.get("A", 0), _fmt_z(z.get("B"), 0), _fmt_z(z.get("LID"), 0),
                      agree.get("LID", 0), _fmt_z(z.get("UP"), 0)))
    return out
