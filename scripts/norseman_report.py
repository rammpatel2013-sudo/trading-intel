"""
norseman_report.py - created 2026-11-22. Norseman divergence page (phone-first, every number and chart in the HTML).

Mithil 2026-11-22: "Telegram report weekly and during weekday if its warning means orange. I don't need to know if
it's green. Show me visual because divergence is imp. His theory of using multiple index, their correlation,
breadth divergence and how it fixed in bullish or bearish way is key."
Mithil 2026-11-22 17:34 / 17:45 (monday1 #5): "each peak in price and AD line should be able to see clearly. Gap in
price of index. For ex SPX make high but QQQ not while AD line going up. AD line make new high but index not - this
kind of internal index gap resolution help finding turning point. ... equal weight ... Nasdaq he follow 2-3" + "improve
visual also". Norseman tracks QQEW (equal-weight Nasdaq 100) next to RSP as "both equal-weight benchmarks".

The page:
  1. Status colour - green / orange / red (unchanged rules, see status()).
  2. Who topped when - one small chart per line (S&P 500, Nasdaq 100, all-Nasdaq, average S&P stock, average
     Nasdaq 100 stock, small companies, and three rising-minus-falling lines). Every swing high is a dot, the best
     level in the window is a big dot with its date, the S&P 500's high is a dashed line through every chart, and the
     stretch between a line's own high and the S&P 500 high is shaded (the warning gap).
  3. Gap table - pairs Norseman reads (index vs its average stock, index vs its rising-minus-falling line, S&P 500 vs
     Nasdaq 100, S&P 500 vs small companies): who made the newer high, how many trading days apart, and whether the
     gap is closing or widening over the last 5 days.
  4. Gap clock, together-or-apart (20-day correlation), how it is resolving.

The Nasdaq 100 and small-company rising-minus-falling lines are counted from equity_bars for today's members
(equity_members NDX100 = QQQ holdings, SP600 = IJR holdings): trust the shape, not the level (today's membership).
Telegram: Fridays always; other days only when orange or red. Descriptor only (rule 4).
"""
from __future__ import annotations

import argparse
import html
import math
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# group colours on a white page: index = ink, average stock = blue, small = brown, rising-minus-falling = green
COLORS = {"SPX": "#14181f", "QQQ": "#4a5361", "IXIC": "#6b7482", "RSP": "#1d6fd1", "QQEW": "#5b8fd9",
          "IWM": "#a1661a", "A-D 500": "#0f7b55", "A-D NDX": "#2e9b74", "A-D 600": "#6aa88e"}
NAMES = {"SPX": "S&P 500 (the index)", "QQQ": "Nasdaq 100 (QQQ)", "IXIC": "Nasdaq — all stocks",
         "RSP": "Average S&P stock (RSP)", "QQEW": "Average Nasdaq 100 stock (QQEW)",
         "IWM": "Small companies (IWM)", "A-D 500": "Rising minus falling stocks — S&P 500",
         "A-D NDX": "Rising minus falling stocks — Nasdaq 100",
         "A-D 600": "Rising minus falling stocks — small companies"}
SHORT = {"SPX": "S&P 500", "QQQ": "Nasdaq 100", "IXIC": "All Nasdaq", "RSP": "Avg S&P stock",
         "QQEW": "Avg Nasdaq stock", "IWM": "Small cos", "A-D 500": "Rise−fall S&P",
         "A-D NDX": "Rise−fall Nasdaq", "A-D 600": "Rise−fall small"}
ORDER = ("SPX", "QQQ", "IXIC", "RSP", "QQEW", "IWM", "A-D 500", "A-D NDX", "A-D 600")
# (leader, follower, plain question) - the gaps Norseman reads
PAIRS = (("SPX", "RSP", "Is the average S&P stock keeping up with the S&P 500?"),
         ("SPX", "A-D 500", "Are more S&P stocks rising than falling at the high?"),
         ("QQQ", "QQEW", "Is the average Nasdaq 100 stock keeping up with the Nasdaq 100?"),
         ("QQQ", "A-D NDX", "Are more Nasdaq 100 stocks rising than falling at the high?"),
         ("SPX", "QQQ", "Did the Nasdaq 100 confirm the S&P 500's high?"),
         ("SPX", "IWM", "Are small companies keeping up?"))
STATUS_COL = {"green": "#0f7b55", "orange": "#c2620a", "red": "#b42318"}
GAP_MARKS = (14, 21, 53)
CONFIRM = 5  # sessions: peaks this close together count as "together"


# ------------------------------------------------------------------ pure helpers
def scaled(series: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """Position of each value inside the series' own min..max (0..100). 100 = its peak."""
    if not series:
        return []
    vals = [v for _, v in series]
    lo, hi = min(vals), max(vals)
    span = hi - lo
    return [(d, 50.0 if span == 0 else (v - lo) / span * 100.0) for d, v in series]


def peak_of(series: list[tuple[date, float]]) -> tuple[date, float] | None:
    return max(series, key=lambda p: (p[1], p[0])) if series else None


def swing_highs(series: list[tuple[date, float]], w: int = 8) -> list[tuple[date, float]]:
    """Local highs: the highest value within +/- w sessions (the right edge may be open, so a fresh high counts)."""
    out = []
    n = len(series)
    for i in range(n):
        lo, hi = max(0, i - w), min(n, i + w + 1)
        v = series[i][1]
        if all(v >= series[j][1] for j in range(lo, hi)) and (not out or (i - out[-1][0]) > w):
            out.append((i, v))
    return [(series[i][0], v) for i, v in out]


def ad_from_closes(closes: dict[str, list[tuple[date, float]]], min_share: float = 0.6) -> list[tuple[date, float]]:
    """Cumulative rising-minus-falling line from each member's daily closes (starts at 0).
    Days where fewer than min_share of the usual member count traded are skipped (holiday / thin data)."""
    net: dict[date, int] = {}
    cnt: dict[date, int] = {}
    for rows in closes.values():
        rows = sorted(rows)
        for (_d0, c0), (d1, c1) in zip(rows, rows[1:]):
            cnt[d1] = cnt.get(d1, 0) + 1
            net[d1] = net.get(d1, 0) + (1 if c1 > c0 else -1 if c1 < c0 else 0)
    if not cnt:
        return []
    usual = sorted(cnt.values())[len(cnt) // 2]
    out, run = [], 0.0
    for d in sorted(cnt):
        if cnt[d] < usual * min_share:
            continue
        run += net[d]
        out.append((d, run))
    return out


def changes(series: list[tuple[date, float]], *, diff: bool = False) -> dict[date, float]:
    """Daily change: % for prices, plain difference for an A-D line (it is a running count and can be <= 0)."""
    out = {}
    for (_d0, v0), (d1, v1) in zip(series, series[1:]):
        out[d1] = v1 - v0 if diff or v0 == 0 else v1 / v0 - 1.0
    return out


def _corr(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 5:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def rolling_corr(rail: list[tuple[date, float]], spx: list[tuple[date, float]], n: int = 20, *,
                 diff: bool = False) -> list[tuple[date, float]]:
    """20-day correlation of the rail's daily change with SPX's daily change, on shared dates."""
    cr, cs = changes(rail, diff=diff), changes(spx)
    days = sorted(set(cr) & set(cs))
    out = []
    for i in range(n - 1, len(days)):
        w = days[i - n + 1:i + 1]
        c = _corr([cr[d] for d in w], [cs[d] for d in w])
        if c is not None:
            out.append((days[i], c))
    return out


def sessions_between(days: list[date], a: date, b: date) -> int:
    """Signed count of sessions from a to b on the SPX calendar."""
    ia = sum(1 for d in days if d <= a)
    ib = sum(1 for d in days if d <= b)
    return ib - ia


def read_rails(series: dict[str, list[tuple[date, float]]], high_date: date, days: list[date],
               confirm: int = CONFIRM) -> list[dict]:
    """Per rail: peak date, gap (sessions its peak came BEFORE the SPX high), % of its range now, diverging."""
    out = []
    for k, s in series.items():
        if k == "SPX" or len(s) < 5:
            continue
        pk = peak_of(s)
        sc = scaled(s)
        gap = sessions_between(days, pk[0], high_date)
        out.append({"key": k, "peak_date": pk[0], "gap": gap, "now_pos": sc[-1][1],
                    "diverging": gap > confirm and s[-1][1] < pk[1],
                    "new_high_after": pk[0] > high_date})
    return out


def pair_gap(lead: list[tuple[date, float]], follow: list[tuple[date, float]], days: list[date],
             confirm: int = CONFIRM, look: int = 5) -> dict | None:
    """Who made the newer high, how far apart (sessions), and is the gap closing or widening (last `look` days).
    gap > 0 = the follower's high came AFTER the leader's (follower leading); < 0 = follower peaked first."""
    if len(lead) < look + 2 or len(follow) < look + 2:
        return None
    pa, pb = peak_of(lead), peak_of(follow)
    gap = sessions_between(days, pa[0], pb[0])
    sa, sb = scaled(lead), scaled(follow)
    move = (sb[-1][1] - sb[-1 - look][1]) - (sa[-1][1] - sa[-1 - look][1])
    if abs(gap) <= confirm:
        state, tone = "Together — both made their high at about the same time", "ok"
    elif gap < 0:
        state, tone = f"Gap open — the second one peaked {-gap} trading days earlier and has not made a new high since", "warn"
    else:
        state, tone = f"Second one leads — it made a newer high {gap} trading days later", "good"
    trend = "closing" if move > 3 else "widening" if move < -3 else "steady"
    return {"lead_peak": pa[0], "follow_peak": pb[0], "gap": gap, "state": state, "tone": tone, "trend": trend,
            "lead_off": _off(lead), "follow_off": _off(follow)}


def _off(s: list[tuple[date, float]]) -> float:
    """How far the last value sits under the window high, as a share of the window's range (0 = at the high)."""
    vals = [v for _, v in s]
    span = max(vals) - min(vals)
    return 0.0 if span == 0 else (max(vals) - vals[-1]) / span


def status(*, below_line: bool, week_close: bool, n_closes: int, dist_to_line: float, tested_recently: bool,
           rails: list[dict]) -> tuple[str, list[str]]:
    core = [r for r in rails if r["key"] in ("RSP", "A-D 500") and r["diverging"]]
    any_div = [r for r in rails if r["diverging"]]
    why = []
    if n_closes >= 2:
        why.append(f"The S&P 500 has closed a week below the Bull/Bear line {n_closes} times in this bull run — "
                   "Norseman: the 2nd time ends the bull run")
    if below_line and week_close and core:
        why.append("A weekly close below the Bull/Bear line while most stocks were already weaker than the index — "
                   "get ready for a down market")
    if why:
        return "red", why
    if any_div:
        why.append("Fewer stocks are keeping up with the index: " + ", ".join(NAMES[r["key"]] for r in any_div))
    if below_line:
        why.append("The S&P 500 is below the Bull/Bear line (its danger line)")
    elif dist_to_line <= 0.05:
        why.append(f"The S&P 500 is only {dist_to_line:.1%} above the Bull/Bear line (its danger line)")
    if tested_recently:
        why.append("The S&P 500 touched the Bull/Bear line in the last 5 trading days")
    return ("orange", why) if why else ("green", ["Most stocks made new highs together with the index, and the index is well above its danger line"])


def resolution(*, below_line: bool, rails: list[dict]) -> tuple[str, str]:
    div = [r for r in rails if r["diverging"]]
    lead = [r for r in rails if r["new_high_after"]]
    if below_line and div:
        return "Turning down", ("The index broke below its danger line while most stocks are still under their highs. "
                                "The warning is playing out to the downside.")
    if div and lead:
        return "Mixed", "Some groups of stocks made new highs after the index did; others are still behind."
    if div:
        g = max(r["gap"] for r in div)
        return "Warning still open", (f"Most stocks peaked {g} trading days before the index. This clears up if they make "
                                      "new highs; it turns bad if the index closes a week below its danger line.")
    if lead:
        return "Fixing itself", "Stocks are making new highs after the index did — the market under the surface is leading. Good sign."
    return "All in step", "Stocks peaked together with the index — nothing to worry about here."


def should_send(color: str, week_close: bool) -> bool:
    return week_close or color in ("orange", "red")


# ------------------------------------------------------------------ drawing
def _x(i: int, n: int, w: float, pad: float) -> float:
    return pad + (w - 2 * pad) * (i / max(1, n - 1))


def _md(d: date) -> str:
    return f"{d.month}/{d.day}"


def panels_svg(series: dict[str, list[tuple[date, float]]], days: list[date], high_date: date) -> str:
    """One small chart per line on a shared time axis. Big dot = best level in the window (with date), small dots =
    swing highs, dashed line = the S&P 500 high, shaded = the gap between this line's high and the S&P 500 high."""
    keys = [k for k in ORDER if k in series and len(series[k]) >= 5]
    W, L, R, RH, PH = 360, 6, 6, 84, 54   # width, left / right pad, row height, plot height
    H = RH * len(keys) + 24
    idx = {d: i for i, d in enumerate(days)}
    n = len(days)
    X = lambda i: L + (W - L - R) * (i / max(1, n - 1))  # noqa: E731
    out = [f"<svg viewBox='0 0 {W} {H}' width='100%' role='img' aria-label='who topped when'>"
           "<style>text{font-family:system-ui,sans-serif}</style>"]
    hx = X(idx[high_date]) if high_date in idx else None
    for r, k in enumerate(keys):
        s = [(d, v) for d, v in series[k] if d in idx]
        if len(s) < 5:
            continue
        top = r * RH + 18
        vals = [v for _, v in s]
        lo, hi = min(vals), max(vals)
        sp = (hi - lo) or 1.0
        Y = lambda v, top=top, lo=lo, sp=sp: top + PH - (v - lo) / sp * PH  # noqa: E731
        col = COLORS[k]
        pk = peak_of(s)
        px = X(idx[pk[0]])
        off = _off(s)
        lab = "at its high" if off < 0.02 else f"{off:.0%} off"
        out.append(f"<text x='{L}' y='{top - 5}' font-size='13.5' font-weight='700' fill='{col}'>{html.escape(SHORT[k])}</text>"
                   f"<text x='{W - R}' y='{top - 5}' font-size='13' font-weight='700' text-anchor='end' fill='{col}'>"
                   f"high {_md(pk[0])} · now {lab}</text>")
        out.append(f"<rect x='{L}' y='{top}' width='{W - L - R}' height='{PH}' fill='#f6f8fa'/>")
        if hx is not None and k != "SPX" and abs(px - hx) > 1:   # the gap between this line's high and the SPX high
            a, b = sorted((px, hx))
            fill = "#fde7d9" if pk[0] < high_date else "#dcf2e8"
            out.append(f"<rect x='{a:.1f}' y='{top}' width='{b - a:.1f}' height='{PH}' fill='{fill}'/>")
        pts = " ".join(f"{X(idx[d]):.1f},{Y(v):.1f}" for d, v in s)
        out.append(f"<polyline fill='none' stroke='{col}' stroke-width='{2.6 if k == 'SPX' else 2}' points='{pts}'/>")
        for d, v in swing_highs(s, w=10):
            if d != pk[0] and v >= lo + 0.6 * sp:
                out.append(f"<circle cx='{X(idx[d]):.1f}' cy='{Y(v):.1f}' r='3.2' fill='#fff' stroke='{col}' stroke-width='1.8'/>")
        out.append(f"<circle cx='{px:.1f}' cy='{Y(pk[1]):.1f}' r='5.5' fill='{col}' stroke='#fff' stroke-width='1.5'/>")
        out.append(f"<circle cx='{X(idx[s[-1][0]]):.1f}' cy='{Y(s[-1][1]):.1f}' r='3' fill='{col}'/>")
    if hx is not None:
        for r in range(len(keys)):   # only inside each chart, so it never crosses a title
            t = r * RH + 18
            out.append(f"<line x1='{hx:.1f}' x2='{hx:.1f}' y1='{t}' y2='{t + PH}' stroke='#b42318' stroke-width='1.4' "
                       f"stroke-dasharray='5 4'/>")
        out.append(f"<text x='{min(max(hx, 70), W - 70):.1f}' y='{H - 6}' font-size='12' font-weight='700' text-anchor='middle' "
                   f"fill='#b42318'>S&amp;P 500 high {_md(high_date)}</text>")
    if days:
        out.append(f"<text x='{L}' y='{H - 6}' font-size='12' fill='#3d4652'>{_md(days[0])}</text>")
        if hx is None or W - R - hx > 75:
            out.append(f"<text x='{W - R}' y='{H - 6}' font-size='12' text-anchor='end' fill='#3d4652'>{_md(days[-1])}</text>")
    out.append("</svg>")
    return "".join(out)


def gap_svg(gap: int) -> str:
    W, H, mx = 360, 64, 60
    g = max(0, min(gap, mx))
    out = [f"<svg viewBox='0 0 {W} {H}' width='100%' role='img' aria-label='gap clock'>",
           f"<rect x='10' y='18' width='340' height='16' rx='8' fill='#eef1f5'/>",
           f"<rect x='10' y='18' width='{340 * g / mx:.1f}' height='16' rx='8' fill='#c2620a'/>"]
    for m in GAP_MARKS:
        x = 10 + 340 * m / mx
        out.append(f"<line x1='{x:.1f}' x2='{x:.1f}' y1='12' y2='40' stroke='#14181f'/>"
                   f"<text x='{x:.1f}' y='56' font-size='13' text-anchor='middle' fill='#14181f'>{m}</text>")
    out.append("</svg>")
    return "".join(out)


def spark_svg(vals: list[float]) -> str:
    W, H = 120, 34
    if len(vals) < 2:
        return ""
    pts = " ".join(f"{4 + (W - 8) * i / (len(vals) - 1):.1f},{H / 2 - v * (H / 2 - 3):.1f}" for i, v in enumerate(vals))
    return (f"<svg viewBox='0 0 {W} {H}' width='{W}' height='{H}'><line x1='0' x2='{W}' y1='{H / 2}' y2='{H / 2}' "
            f"stroke='#d9dee5'/><polyline fill='none' stroke='#1d6fd1' stroke-width='2' points='{pts}'/></svg>")


def gap_rows(series: dict[str, list[tuple[date, float]]], days: list[date]) -> list[tuple[str, str, str, str]]:
    """The pairs Norseman reads as (icon, colour, bold line, small line) for the standard report rows."""
    arrow = {"closing": "gap closing", "widening": "gap widening", "steady": "no change"}
    icon = {"ok": ("◆", "g"), "warn": ("▼", "a"), "good": ("▲", "g")}
    out = []
    for a, b, q in PAIRS:
        if a not in series or b not in series:
            continue
        g = pair_gap(series[a], series[b], days)
        if g is None:
            continue
        state = g["state"].replace("the second one", SHORT[b]).replace("Second one", SHORT[b])
        out.append((*icon[g["tone"]], q, f"{SHORT[a]} high {_md(g['lead_peak'])} · {SHORT[b]} high "
                    f"{_md(g['follow_peak'])} · {state} · {arrow[g['trend']]} (5d)"))
    return out


def page(*, as_of: date, spx_close: float, line: float, dist: float, ath: float, ath_date: date, color: str,
         why: list[str], res: tuple[str, str], rails: list[dict], series: dict, days: list[date],
         corr: dict[str, list[tuple[date, float]]], window_start: date, n_closes: int) -> str:
    """2026-12-04: the standard report look (trading_intel/report_style.py); the charts are the same."""
    from trading_intel import report_style as rs

    word = {"green": "Green - all clear", "orange": "Orange - be careful", "red": "Red - prepare for a down market"}
    tone = {"green": "g", "orange": "a", "red": "r"}[color]
    tiles = [(f"{spx_close:,.0f}", f"S&P 500 · high {ath:,.0f} on {_md(ath_date)}"),
             (f"{line:,.0f}", "Bull/Bear line (90% of high)"),
             (f"{dist:+.1%}", "index vs the line"), (str(n_closes), "weekly closes below it")]
    hero = rs.hero(f"Norseman check · {as_of:%a} {_md(as_of)}", word[color], tiles, (res[0] + " - " + res[1][:90], tone))
    gaps = [r["gap"] for r in rails if r["diverging"]]
    g = max(gaps) if gaps else 0
    rail_kv = []
    for k in [k for k in ORDER if k in series and k != "SPX"]:
        r = next((x for x in rails if x["key"] == k), None)
        if r is None:
            continue
        lag = (f"peaked {r['gap']}d BEFORE the S&P" if r["gap"] > CONFIRM else
               "new high AFTER the S&P" if r["new_high_after"] else "peaked with the S&P")
        rail_kv.append((SHORT[k], f"high {_md(r['peak_date'])} · <b>{rs.esc(lag)}</b> · now {r['now_pos']:.0f}/100"))
    tr = [(SHORT[k], [v for _, v in corr[k][-60:]], f"{corr[k][-1][1]:.2f}",
           "g" if corr[k][-1][1] >= 0.5 else "a" if corr[k][-1][1] >= 0.2 else "r")
          for k in ORDER if k in corr and corr[k]]
    secs = [rs.section("Why", "", rs.rows((("•", tone, w, "") for w in why))),
            rs.section(f"Who topped when? (since {_md(window_start)})",
                       "Big dot = best level; small dots = earlier highs; red dashes = S&P 500 high. Orange shade = "
                       "peaked before the S&P (warning), green = new high after it.",
                       f'<div class="mapbox">{panels_svg(series, days, ath_date)}</div>'),
            rs.section("The gaps Norseman watches", "A top usually starts with the average stock and the "
                       "rising-minus-falling count failing first.", rs.rows(gap_rows(series, days))
                       + rs.details("Each line vs the S&P 500 high", f'<div class="card">{rs.kv(rail_kv)}</div>')),
            rs.section(f"Warning clock: {g} trading days", "Days between the first group's peak and the S&P high. "
                       "History: 14+ before a top; 2018 gave 21, 2024-25 gave 53.",
                       f'<div class="mapbox">{gap_svg(g)}</div>'),
            rs.section("Together or apart?", "20-day correlation with the S&P 500 (1 = lockstep). A falling line = "
                       "that group is going its own way.", rs.trend_rows(tr))]
    foot = ("Rising-minus-falling counts for S&P 500, Nasdaq 100 and S&P 600 stocks (Norseman uses the NYSE); the "
            "Nasdaq 100 and small-company counts use today's members, so trust their shape, not their level. "
            "For information only - not advice.")
    return rs.page(f"Norseman {as_of}", hero, secs, foot)


# ------------------------------------------------------------------ data
def ad_from_members(session, code: str, start: date, as_of: date) -> list[tuple[date, float]]:
    """Rising-minus-falling line for today's members of `code` (equity_members) from equity_bars."""
    from sqlalchemy import select

    from trading_intel.memory.models_equity import EquityBar, EquityMember

    syms = set(session.execute(select(EquityMember.symbol).where(
        EquityMember.index_code == code, EquityMember.end_date.is_(None))).scalars())
    if not syms:
        return []
    closes: dict[str, list[tuple[date, float]]] = {}
    q = select(EquityBar.symbol, EquityBar.date, EquityBar.close).where(
        EquityBar.symbol.in_(sorted(syms)), EquityBar.date >= start - timedelta(days=10), EquityBar.date <= as_of)
    for s, d, c in session.execute(q):
        if c is not None:
            closes.setdefault(s, []).append((d, float(c)))
    return [(d, v) for d, v in ad_from_closes(closes) if d >= start]


def build(session, as_of: date | None = None) -> tuple[str, str, bool]:
    from trading_intel.strategies import norseman_regime as nr
    from trading_intel.timeutils import eastern_today

    as_of = as_of or eastern_today()
    st = nr.read_state(session, as_of=as_of)
    if st is None:
        raise SystemExit("norseman_report: not enough SPX history")
    bars = nr.spx_bars(session, as_of=as_of)
    days_all = [b.d for b in bars]
    start = nr.rail_window_start(nm_episodes(bars), st.ath_date, days_all[0])
    days = [d for d in days_all if d >= start]
    raw = {"SPX": [(b.d, b.close) for b in bars if b.d >= start]}
    for k in ("QQQ", "IXIC", "RSP", "QQEW", "IWM"):
        raw[k] = [(d, v) for d, v in nr._closes(session, k, as_of=as_of) if d >= start]
    raw["A-D 500"] = [(d, v) for d, v in nr._ad_line(session, as_of=as_of) if d >= start]
    raw["A-D NDX"] = ad_from_members(session, "NDX100", start, as_of)
    raw["A-D 600"] = ad_from_members(session, "SP600", start, as_of)
    raw = {k: v for k, v in raw.items() if len(v) >= 5}
    rails = read_rails(raw, st.ath_date, days_all)
    recent = days_all[-5:]
    tested = bool(st.last_test and st.last_test.anchor in recent) or st.tapped_today
    color, why = status(below_line=st.spx_close < st.line, week_close=st.week_close, n_closes=len(st.violations),
                        dist_to_line=st.dist_to_line, tested_recently=tested, rails=rails)
    res = resolution(below_line=st.spx_close < st.line, rails=rails)
    corr = {k: rolling_corr(v, raw["SPX"], diff=k.startswith("A-D")) for k, v in raw.items() if k != "SPX"}
    doc = page(as_of=st.as_of, spx_close=st.spx_close, line=st.line, dist=st.dist_to_line, ath=st.ath,
               ath_date=st.ath_date, color=color, why=why, res=res, rails=rails, series=raw, days=days, corr=corr,
               window_start=start, n_closes=len(st.violations))
    return doc, color, should_send(color, st.week_close)


def nm_episodes(bars):
    from trading_intel.market import norseman as nm

    return nm.test_episodes(bars)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports" / "norseman.html"))
    ap.add_argument("--date")
    ap.add_argument("--telegram", action="store_true", help="send on Fridays, and on weekdays only if orange/red")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    st = get_settings()
    with make_session_factory(st)() as s:
        doc, color, send = build(s, date.fromisoformat(a.date) if a.date else None)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8", newline="\n")
    print("norseman_report", color, "send" if send else "quiet", "->", out)
    if a.telegram and send:
        from trading_intel.clients.telegram import TelegramClient

        cap = {"green": "Norseman weekly: GREEN", "orange": "Norseman: ORANGE warning",
               "red": "Norseman: RED - prepare for a down market"}[color]
        print("telegram_sent=", TelegramClient(st).send_document(out, caption=cap))


if __name__ == "__main__":
    main()
