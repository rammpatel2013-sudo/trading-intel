"""Market repair checklist - created 2026-12-10. Pure (no DB): the safety page's 16-row "is the market healed?" list.

Mithil 12/10: rebuild an outside checklist (screenshot) on our own data and fix its gaps - every row dated (old data
turns grey), a clear PASS / FAIL on every row (the NASI "hook" is a note, not a pass), "what it needs to pass",
an arrow vs the last session, rows grouped, one plain line each. T1+T2 (a TC2000 custom index, no list) -> RSP.

Groups and rows (thresholds v1, not tested as a signal - descriptor only, rule 4):
  Breadth     Stockbee columns on the S&P 1500 (4% day with volume up, 5-day + 10-day 4% ratios, 25% up vs down in a
              quarter = 65 sessions and a month = 21 sessions): PASS = no red column (red = down side bigger).
              52-week highs vs lows: PASS = day >= 1.0x and 10-day >= 0.75x.
              NYMO = our NYSE McClellan oscillator > 0; NASI = our Nasdaq McClellan summation > its 10-session average
              (ratio-adjusted, 19/39 EMA, from the exchange_breadth NYSE / Nasdaq common-stock counts; 12/10).
              Titanic (12/10, info row - NOT in the score): every NYSE common stock (exchange_breadth "nyse"). Warning
              confirmed when all 3 hold over the last 5 sessions: new lows beat new highs on 4+ days, new highs under
              1.5% of NYSE stocks today, SPX down on 4+ days. Note: SPX's last 52-week closing high and whether lows
              beat highs within 7 sessions either side of it (the early Titanic warning). Common stocks only, so the
              share differs a little from StockCharts' all-issue count.
  Fear        VIX, VXN, RVX each below its 50-day average. VIX / VIX3M below 1.
  Trend       SPX, Nasdaq (IXIC), small caps (IWM), NYSE Composite (NYA), equal-weight S&P (RSP): 10-day EMA above the
              21-day EMA. Nasdaq: both lines rising.
  Leadership  Nasdaq vs S&P (IXIC / SPX) and semis vs S&P (SMH / SPY): both lines of the ratio rising.
Slopes are % per day over 5 sessions (degrees depend on chart scale and mean nothing).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from trading_intel.market.bottom_math import ema

GREEN_SHARE, RED_SHARE = 0.75, 0.35
QUARTER, MONTH, YEAR = 65, 21, 252
TREND = (("SPX", "S&P 500"), ("IXIC", "Nasdaq (all)"), ("IWM", "Small caps (IWM)"), ("NYA", "NYSE Composite"),
         ("RSP", "Average S&P stock (RSP)"))
VOLS = (("VIX", "S&P 500"), ("VXN", "Nasdaq 100"), ("RVX", "Russell 2000"))
GROUPS = ("Breadth", "Fear", "Trend", "Leadership")
TITANIC_DAYS, TITANIC_NEED, TITANIC_HI_SHARE, TITANIC_WINDOW = 5, 4, 0.015, 7


# ── math ─────────────────────────────────────────────────────────────────────
def _ratio(a: float, b: float) -> float | None:
    return a / b if b else (None if not a else float("inf"))


def slope_pct(v: Sequence[float], n: int = 5) -> float | None:
    """% change per session of a line over the last ``n`` sessions."""
    return (v[-1] / v[-1 - n] - 1) * 100 / n if len(v) > n and v[-1 - n] else None


def cross_price(e10: float, e21: float) -> float:
    """Close that puts the 10-day EMA on the 21-day EMA tomorrow."""
    a10, a21 = 2 / 11, 2 / 22
    return (e21 * (1 - a21) - e10 * (1 - a10)) / (a10 - a21)


def days_to_cross(p: float, e10: float, e21: float, cap: int = 60) -> int | None:
    """Sessions until the 10-day EMA crosses the 21-day if price stays at ``p``; None = never within ``cap``."""
    up = e10 < e21
    for n in range(1, cap + 1):
        e10 += 2 / 11 * (p - e10)
        e21 += 2 / 22 * (p - e21)
        if (e10 >= e21) == up:
            return n
    return None


def daily_counts(panel: Mapping[str, Sequence[tuple]], dates: Sequence[str]) -> dict[str, dict[str, int]]:
    """Stockbee + 52-week counts per date. ``panel[sym]`` = [(date, high, low, close, volume), ...] oldest first."""
    want = set(dates)
    out = {d: dict.fromkeys(("n", "up4", "dn4", "upq", "dnq", "upm", "dnm", "nh", "nl"), 0) for d in dates}
    for rows in panel.values():
        c = [r[3] for r in rows]
        for i, r in enumerate(rows):
            d = str(r[0])
            if d not in want or i < 1 or not c[i - 1]:
                continue
            o = out[d]
            o["n"] += 1
            ret = c[i] / c[i - 1] - 1
            vol_up = (r[4] or 0) > (rows[i - 1][4] or 0)
            o["up4"] += ret >= 0.04 and vol_up
            o["dn4"] += ret <= -0.04 and vol_up
            if i >= QUARTER and c[i - QUARTER]:
                q = c[i] / c[i - QUARTER]
                o["upq"] += q >= 1.25
                o["dnq"] += q <= 0.75
            if i >= MONTH and c[i - MONTH]:
                m = c[i] / c[i - MONTH]
                o["upm"] += m >= 1.25
                o["dnm"] += m <= 0.75
            if i >= YEAR - 1:
                hi = [(x[1] if x[1] is not None else x[3]) for x in rows[i - YEAR + 1:i]]
                lo = [(x[2] if x[2] is not None else x[3]) for x in rows[i - YEAR + 1:i]]
                o["nh"] += (r[1] if r[1] is not None else c[i]) > max(hi)
                o["nl"] += (r[2] if r[2] is not None else c[i]) < min(lo)
    return out


def adv_dec(panel: Mapping[str, Sequence[tuple]]) -> list[tuple[str, int, int]]:
    """Rising / falling member counts per date from closes (``panel[sym]`` rows as in daily_counts)."""
    agg: dict[str, list[int]] = {}
    for rows in panel.values():
        for i in range(1, len(rows)):
            a, b = rows[i - 1][3], rows[i][3]
            if a and b and a != b:
                agg.setdefault(str(rows[i][0]), [0, 0])[0 if b > a else 1] += 1
    return [(d, x[0], x[1]) for d, x in sorted(agg.items())]


def mcclellan(ad: Sequence[tuple[str, int, int]]) -> list[tuple[str, float, float]]:
    """Ratio-adjusted McClellan: (date, oscillator, summation). Summation starts at 0 on the first day we hold."""
    if not ad:
        return []
    rana = [((a - d) / (a + d) * 1000 if a + d else 0.0) for _, a, d in ad]
    osc = [x - y for x, y in zip(ema(rana, 19), ema(rana, 39), strict=True)]
    out, tot = [], 0.0
    for (dt, _, _), o in zip(ad, osc, strict=True):
        tot += o
        out.append((dt, o, tot))
    return out


# ── rows ─────────────────────────────────────────────────────────────────────
def _arrow(now: float | None, prev: float | None) -> str | None:
    if now is None or prev is None:
        return None
    return "up" if now > prev + 1e-9 else "down" if now < prev - 1e-9 else "flat"


def _row(group: str, name: str, val: str, ok: bool | None, need: str, plain: str, asof: str | None,
         now: float | None = None, prev: float | None = None, note: str = "") -> dict[str, Any]:
    return {"group": group, "name": name, "val": val, "ok": ok, "need": need, "plain": plain, "asof": asof,
            "arrow": _arrow(now, prev), "note": note}


def _fmt(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:,.2f}"


def _md(d: str | None) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}" if d and len(d) >= 10 else "?"


def stockbee_rows(sb: Mapping[str, Mapping[str, int]]) -> list[dict]:
    ds = sorted(d for d, x in sb.items() if x.get("n"))
    if len(ds) < 11:
        return [_row("Breadth", "Stockbee: no red columns (S&P 1500)", "no data", None, "", "", None),
                _row("Breadth", "52-week highs vs lows", "no data", None, "", "", None)]

    def cols(i: int) -> list[tuple[str, float | None, str]]:
        t = sb[ds[i]]
        u5 = sum(sb[d]["up4"] for d in ds[i - 4:i + 1])
        d5 = sum(sb[d]["dn4"] for d in ds[i - 4:i + 1])
        u10 = sum(sb[d]["up4"] for d in ds[i - 9:i + 1])
        d10 = sum(sb[d]["dn4"] for d in ds[i - 9:i + 1])
        return [("4% day", _ratio(t["up4"], t["dn4"]), f'{t["up4"]} up vs {t["dn4"]} down'),
                ("5-day 4% ratio", _ratio(u5, d5), f"{u5} vs {d5}"),
                ("10-day 4% ratio", _ratio(u10, d10), f"{u10} vs {d10}"),
                ("25% quarter", _ratio(t["upq"], t["dnq"]), f'{t["upq"]} up vs {t["dnq"]} down'),
                ("25% month", _ratio(t["upm"], t["dnm"]), f'{t["upm"]} up vs {t["dnm"]} down')]

    now, prev = cols(len(ds) - 1), cols(len(ds) - 2)
    red = [c for c in now if c[1] is not None and c[1] < 1]
    red_prev = [c for c in prev if c[1] is not None and c[1] < 1]
    sb_row = _row("Breadth", "Stockbee: no red columns (S&P 1500)",
                  f"{len(red)} of 5 red" + (": " + ", ".join(c[0] for c in red) if red else ""), not red,
                  "; ".join(f"{c[0]} {c[2]}" for c in red),
                  "Red = more stocks breaking down than breaking out on that time frame.", ds[-1],
                  -len(red), -len(red_prev))

    def hl(i: int) -> tuple[float | None, float | None, float | None, str]:
        t = sb[ds[i]]
        h5 = sum(sb[d]["nh"] for d in ds[i - 4:i + 1])
        l5 = sum(sb[d]["nl"] for d in ds[i - 4:i + 1])
        h10 = sum(sb[d]["nh"] for d in ds[i - 9:i + 1])
        l10 = sum(sb[d]["nl"] for d in ds[i - 9:i + 1])
        r1, r5, r10 = _ratio(t["nh"], t["nl"]), _ratio(h5, l5), _ratio(h10, l10)
        txt = " · ".join(f"{lab} {r:.2f}x ({a:,} vs {b:,})" if r is not None and r != float("inf") else f"{lab} -"
                         for lab, r, a, b in (("day", r1, t["nh"], t["nl"]), ("5-day", r5, h5, l5),
                                              ("10-day", r10, h10, l10)))
        return r1, r5, r10, txt

    d1, _, d10, txt = hl(len(ds) - 1)
    _, _, p10, _ = hl(len(ds) - 2)
    ok = d1 is not None and d10 is not None and d1 >= 1.0 and d10 >= 0.75
    need = []
    if d1 is not None and d1 < 1.0:
        need.append(f"day 1.0x (now {d1:.2f}x)")
    if d10 is not None and d10 < 0.75:
        need.append(f"10-day 0.75x (now {d10:.2f}x)")
    hl_row = _row("Breadth", "52-week highs vs lows", txt, ok, "; ".join(need),
                  "More stocks at 1-year highs than lows = buyers in charge.", ds[-1],
                  min(d10, 9.0) if d10 is not None else None, min(p10, 9.0) if p10 is not None else None)
    return [sb_row, hl_row]


def osc_rows(nymo: Sequence[tuple[str, float]], nasi: Sequence[tuple[str, float, float]],
             nymo_src: str = "NYSE", nasi_src: str = "Nasdaq") -> list[dict]:
    out = []
    n1 = f"NYMO > 0 (our {nymo_src} McClellan)"
    n2 = f"NASI above its 10-day average (our {nasi_src})"
    if nymo:
        d, v = nymo[-1]
        pv = nymo[-2][1] if len(nymo) > 1 else None
        out.append(_row("Breadth", n1, f"{v:+.1f}", v > 0,
                        "" if v > 0 else f"+{-v:.1f} to reach 0",
                        "Above 0 = more stocks rising than falling lately.", d, v, pv))
    else:
        out.append(_row("Breadth", n1, "no data", None, "", "", None))
    if len(nasi) >= 12:
        s = [x[2] for x in nasi]
        sma, psma = sum(s[-10:]) / 10, sum(s[-11:-1]) / 10
        gap, pgap = s[-1] - sma, s[-2] - psma
        ok = gap > 0
        up = 0
        for i in range(len(s) - 1, 0, -1):
            if s[i] <= s[i - 1]:
                break
            up += 1
        note = f"turning up, day {up}" if (not ok and up >= 1) else ("turning down" if ok and s[-1] < s[-2] else "")
        out.append(_row("Breadth", n2,
                        f"{s[-1]:,.0f} vs {sma:,.0f} (gap {gap:+,.0f})", ok,
                        "" if ok else f"+{-gap:,.0f} pts to reach its average", "Nasdaq breadth trend: above its average = improving.",
                        nasi[-1][0], gap, pgap, note))
    else:
        out.append(_row("Breadth", n2, "no data", None, "", "", None))
    return out


def titanic_row(nyse: Sequence[tuple[str, int, int, int]], spx: Sequence[tuple[str, float]]) -> dict[str, Any]:
    """Titanic warning (info row). ``nyse`` = [(date, new_highs, new_lows, n_stocks)] oldest first;
    ``spx`` = [(date, close)] oldest first, about a year for the 52-week-high note."""
    name = "No Titanic warning (NYSE highs vs lows)"
    plain = ("Crash-risk warning: over 5 days new lows beat new highs 4 times, new highs are under 1.5% of NYSE "
             "stocks, and SPX falls 4 times. Only all three together count. Not part of the score above.")
    close = dict(spx)
    sd = [d for d, _ in spx]
    pos = {d: i for i, d in enumerate(sd)}

    def rules(rows: Sequence[tuple[str, int, int, int]]) -> tuple[int, int, float, int, int] | None:
        last = list(rows[-TITANIC_DAYS:])
        if len(last) < TITANIC_DAYS or not last[-1][3]:
            return None
        k1 = sum(1 for _, nh, nl, _ in last if nl > nh)
        downs = [close[d] < close[sd[pos[d] - 1]] for d, *_ in last if d in pos and pos[d] > 0]
        if len(downs) < TITANIC_DAYS:
            return None
        _, nh, _, n = last[-1]
        return k1, sum(downs), nh / n, nh, n

    now = rules(nyse)
    if now is None:
        r = _row("Breadth", name, "no data", None, "", plain, nyse[-1][0] if nyse else None)
        r.update(info=True, lights=[])
        return r
    k1, k3, share, nh, n = now
    on1, on2, on3 = k1 >= TITANIC_NEED, share < TITANIC_HI_SHARE, k3 >= TITANIC_NEED
    n_on = on1 + on2 + on3
    prev = rules(nyse[:-1])
    p_on = None if prev is None else (prev[0] >= TITANIC_NEED) + (prev[2] < TITANIC_HI_SHARE) + (prev[1] >= TITANIC_NEED)
    confirmed = n_on == 3
    val = (f"{n_on} of 3 rules on · lows beat highs {k1} of 5 days · new highs {100 * share:.1f}% "
           f"({nh} of {n:,}) · SPX down {k3} of 5 days")
    need = ("lows beating highs on fewer than 4 of 5 days, or new highs back above 1.5%, or SPX up on 2+ of 5 days"
            if confirmed else "")
    # early warning: lows beat highs within 7 sessions either side of SPX's last 52-week closing high
    note = ""
    hi = None
    for i in range(len(sd) - 1, 199, -1):
        if close[sd[i]] >= max(close[d] for d in sd[max(0, i - 251):i]):
            hi = i
            break
    if hi is not None:
        ago = len(sd) - 1 - hi
        win = set(sd[max(0, hi - TITANIC_WINDOW):hi + TITANIC_WINDOW + 1])
        hit = [d for d, h_, l_, _ in nyse if d in win and l_ > h_]
        if ago <= TITANIC_WINDOW and hit:
            note = f"early warning: lows beat highs {_md(hit[-1])}, near the {_md(sd[hi])} SPX high"
        else:
            note = f"SPX 1-year high {_md(sd[hi])}, {ago} days ago"
    r = _row("Breadth", name, val, not confirmed, need, plain, nyse[-1][0], -n_on,
             None if p_on is None else -p_on, note)
    r.update(info=True, lights=[{"k": "lows beat highs 4 of 5 days", "on": on1},
                                {"k": "new highs under 1.5%", "on": on2},
                                {"k": "SPX down 4 of 5 days", "on": on3}])
    return r


def vol_rows(vol: Mapping[str, Sequence[tuple[str, float]]]) -> list[dict]:
    out = []
    for sym, what in VOLS:
        s = vol.get(sym) or []
        name = f"{sym} below its 50-day average"
        if len(s) < 51:
            out.append(_row("Fear", name, "no data", None, "", "", s[-1][0] if s else None))
            continue
        v = [x[1] for x in s]
        sma, psma = sum(v[-50:]) / 50, sum(v[-51:-1]) / 50
        gap, pgap = (v[-1] / sma - 1) * 100, (v[-2] / psma - 1) * 100
        ok = v[-1] < sma
        out.append(_row("Fear", name, f"{v[-1]:.2f} vs {sma:.2f} ({gap:+.1f}%)", ok,
                        "" if ok else f"a {gap:.1f}% drop (to {sma:.2f})",
                        f"Fear in the {what} back under normal.", s[-1][0], -gap, -pgap))
    v, v3 = dict(vol.get("VIX") or []), dict(vol.get("VIX3M") or [])
    ds = sorted(set(v) & set(v3))
    if ds:
        r = v[ds[-1]] / v3[ds[-1]]
        pr = v[ds[-2]] / v3[ds[-2]] if len(ds) > 1 else None
        out.append(_row("Fear", "VIX below VIX3M (no panic curve)", f"{r:.2f}", r < 1,
                        "" if r < 1 else f"ratio under 1.00 (VIX {v[ds[-1]]:.2f} vs VIX3M {v3[ds[-1]]:.2f})",
                        "Near-term fear below 3-month fear = normal shape.", ds[-1], -r, -pr if pr else None,
                        "thin cushion" if 0.95 <= r < 1 else ""))
    else:
        out.append(_row("Fear", "VIX below VIX3M (no panic curve)", "no data", None, "", "", None))
    return out


def trend_rows(idx: Mapping[str, Sequence[tuple[str, float]]]) -> list[dict]:
    out = []
    for sym, lab in TREND:
        s = idx.get(sym) or []
        name = f"{lab}: 10-day above 21-day"
        if len(s) < 30:
            out.append(_row("Trend", name, "no data", None, "", "", s[-1][0] if s else None))
            continue
        c = [x[1] for x in s]
        e10, e21 = ema(c, 10), ema(c, 21)
        gap, pgap = (e10[-1] / e21[-1] - 1) * 100, (e10[-2] / e21[-2] - 1) * 100
        ok = gap > 0
        need = ""
        if not ok:
            n = days_to_cross(c[-1], e10[-1], e21[-1])
            cp = cross_price(e10[-1], e21[-1])
            flat = (f"lines cross in ~{n} sessions if price holds" if n
                    else "price is under the 21-day line, so it needs a rally")
            need = f"{flat}; to cross by tomorrow a close of {_fmt(cp)} ({(cp / c[-1] - 1) * 100:+.1f}%)"
        out.append(_row("Trend", name, f"close {_fmt(c[-1])} · 10d {_fmt(e10[-1])} · 21d {_fmt(e21[-1])} ({gap:+.2f}%)",
                        ok, need, "Short trend above the medium trend = uptrend.", s[-1][0], gap, pgap,
                        "price above both lines" if not ok and c[-1] > max(e10[-1], e21[-1]) else ""))
    s = idx.get("IXIC") or []
    if len(s) >= 30:
        c = [x[1] for x in s]
        a, b = slope_pct(ema(c, 10)), slope_pct(ema(c, 21))
        pa, pb = slope_pct(ema(c[:-1], 10)), slope_pct(ema(c[:-1], 21))
        out.append(_slope_row("Trend", "Nasdaq: both trend lines rising", a, b, pa, pb, s[-1][0],
                              "Nasdaq trend pointing up on both time frames."))
    else:
        out.append(_row("Trend", "Nasdaq: both trend lines rising", "no data", None, "", "", None))
    return out


def _slope_row(group: str, name: str, a: float | None, b: float | None, pa: float | None, pb: float | None,
               asof: str, plain: str) -> dict:
    if a is None or b is None:
        return _row(group, name, "no data", None, "", "", asof)
    ok = a > 0 and b > 0
    down = [lab for lab, x in (("10-day", a), ("21-day", b)) if x <= 0]
    need = (f"the {' and '.join(down)} line{'s' if len(down) > 1 else ''} to turn up" if down else "")
    return _row(group, name, f"10-day {a:+.2f}%/day · 21-day {b:+.2f}%/day", ok, need, plain, asof,
                min(a, b), min(pa, pb) if pa is not None and pb is not None else None)


def lead_rows(idx: Mapping[str, Sequence[tuple[str, float]]]) -> list[dict]:
    out = []
    for num, den, name, plain in (("IXIC", "SPX", "Nasdaq beating the S&P", "Growth/tech leading = healthy risk appetite."),
                                  ("SMH", "SPY", "Semis beating the S&P", "Chips leading = the market's engine is on.")):
        a, b = dict(idx.get(num) or []), dict(idx.get(den) or [])
        ds = sorted(set(a) & set(b))
        if len(ds) < 30:
            out.append(_row("Leadership", name, "no data", None, "", "", ds[-1] if ds else None))
            continue
        r = [a[d] / b[d] for d in ds]
        x, y = slope_pct(ema(r, 10)), slope_pct(ema(r, 21))
        px, py = slope_pct(ema(r[:-1], 10)), slope_pct(ema(r[:-1], 21))
        out.append(_slope_row("Leadership", f"{name} ({num}/{den} lines rising)", x, y, px, py, ds[-1], plain))
    return out


def build(h: Mapping[str, Any]) -> dict[str, Any]:
    """The checklist block for the safety page / MCP. ``h`` = heal_data.collect output."""
    rows = (stockbee_rows(h.get("sb") or {}) + osc_rows(h.get("nymo") or [], h.get("nasi") or [],
                                                                      h.get("nymo_src") or "NYSE", h.get("nasi_src") or "Nasdaq")
            + [titanic_row(h.get("nyse_hl") or [], h.get("spx_year") or [])]
            + vol_rows(h.get("vol") or {}) + trend_rows(h.get("idx") or {}) + lead_rows(h.get("idx") or {}))
    ref = h.get("ref_date")
    for r in rows:
        r["stale"] = bool(ref and r["asof"] and r["asof"] < ref)
        r["when"] = _md(r["asof"]) if r["asof"] else ""
    live = [r for r in rows if r["ok"] is not None and not r["stale"] and not r.get("info")]
    npass = sum(1 for r in live if r["ok"])
    share = npass / len(live) if live else 0
    color = "n" if not live else "g" if share >= GREEN_SHARE else "r" if share <= RED_SHARE else "a"
    head = {"g": "Healed", "a": "Healing, not healed", "r": "Not healed", "n": "No data"}[color]
    groups = []
    for g in GROUPS:
        gr = [r for r in rows if r["group"] == g]
        gl = [r for r in gr if r["ok"] is not None and not r["stale"] and not r.get("info")]
        groups.append({"name": g, "rows": gr, "pass": sum(1 for r in gl if r["ok"]), "n": len(gl)})
    four = [r for r in rows if r["group"] == "Trend" and r["name"].split(":")[0] in {lab for s, lab in TREND[:4]}]
    return {"color": color, "head": head, "pass": npass, "n": len(live), "rows": rows, "groups": groups,
            "stale": [r["name"] for r in rows if r["stale"]], "ref_date": ref,
            "four_index": sum(1 for r in four if r["ok"]), "turning": [r["name"] for r in rows if r["arrow"] == "up"]}
