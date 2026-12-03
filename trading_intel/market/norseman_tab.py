"""Norseman tab data (2026-12-03): the indexes and leveraged ETFs Norseman Market Timing follows, from OUR
end-of-day bars (equity_bars), plus his published rules measured on our data (Bull/Bear Line, Nasdaq distribution
days, rally-day count). Computed on read each run into data/norseman.json - nothing is stored (hard rule 8).

His own words (Discord #daily-updates + letters) are the source of the rules; our numbers are ours.
Nasdaq stand-in = QQQ (our NDX / IXIC / COMP series are stale or not an index level).
Descriptor math only - not a signal.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.market import norseman as nm

INDEXES = [  # (symbol, label, what he uses it for)
    ("SPX", "S&P 500", "The timer. Bull/Bear Line, weekly close, new highs."),
    ("QQQ", "Nasdaq (QQQ)", "Distribution days and the follow-through day (Nasdaq stand-in)."),
    ("RSP", "Equal-weight S&P (RSP)", "The average stock. Must confirm a new SPX high."),
    ("QQQE", "Equal-weight Nasdaq (QQQE)", "Breadth inside the Nasdaq."),
    ("DIA", "Dow (DIA)", "Streaks of up days; cyclical confirmation."),
    ("IWM", "Small caps (IWM)", "Risk appetite; a rail that must confirm."),
    ("KRE", "Regional banks (KRE)", "Credit-stress canary - 'KRE gap down new lows'."),
]
LETFS = [  # (symbol, label, underlying/direction)
    ("SPXL", "SPXL", "S&P 500 x3 long"), ("UPRO", "UPRO", "S&P 500 x3 long"), ("SSO", "SSO", "S&P 500 x2 long"),
    ("SPXS", "SPXS", "S&P 500 x3 short"), ("TQQQ", "TQQQ", "Nasdaq 100 x3 long"), ("SQQQ", "SQQQ", "Nasdaq 100 x3 short"),
    ("UWM", "UWM", "Russell 2000 x2 long"), ("TNA", "TNA", "Russell 2000 x3 long"),
]
DIST_DROP = -0.002  # his rule: Nasdaq down 0.20% or more on volume above the prior day
DIST_WINDOW = 25  # sessions a distribution day counts
FTD_MIN_DAY, FTD_GAIN = 4, 0.0125  # follow-through: rally day 4+, up 1.25%+ on higher volume
SHOW = 130  # sessions charted


def _bars(session: Session, sym: str, asof: date, n: int) -> list[tuple]:
    rows = session.execute(
        text("select date, close, high, low, volume from equity_bars where symbol=:s and date<=:d "
             "order by date desc limit :n"), {"s": sym, "d": asof, "n": n},
    ).all()
    return [(d, float(c), float(h or c), float(lo or c), float(v or 0)) for d, c, h, lo, v in reversed(rows) if c]


def _sma(vals: list[float], w: int) -> list[float | None]:
    out: list[float | None] = []
    for i in range(len(vals)):
        out.append(sum(vals[i - w + 1:i + 1]) / w if i + 1 >= w else None)
    return out


def _chg(closes: list[float], n: int) -> float | None:
    return round((closes[-1] / closes[-1 - n] - 1) * 100, 2) if len(closes) > n and closes[-1 - n] else None


def series(session: Session, sym: str, asof: date, n: int = SHOW) -> dict | None:
    rows = _bars(session, sym, asof, n + 60)
    if len(rows) < 6:
        return None
    closes = [r[1] for r in rows]
    s5, s50 = _sma(closes, 5), _sma(closes, 50)
    cut = max(0, len(rows) - n)
    pts = [{"d": rows[i][0].isoformat(), "c": round(closes[i], 2),
            "m5": None if s5[i] is None else round(s5[i], 2), "m50": None if s50[i] is None else round(s50[i], 2)}
           for i in range(cut, len(rows))]
    hi = max(closes[-252:]) if closes else None
    return {"sym": sym, "last": round(closes[-1], 2), "asof": rows[-1][0].isoformat(),
            "d1": _chg(closes, 1), "d5": _chg(closes, 5), "d21": _chg(closes, 21),
            "off_high": round((closes[-1] / hi - 1) * 100, 2) if hi else None, "pts": pts}


def nasdaq_tracker(session: Session, asof: date) -> dict:
    """Distribution days (last 25 sessions) and the rally-day count from the latest low, on QQQ."""
    rows = _bars(session, "QQQ", asof, 90)
    out: dict = {"proxy": "QQQ", "dist_days": [], "dist_count": 0, "rally": None, "ftd": None}
    if len(rows) < 30:
        return out
    flags = []
    for i in range(1, len(rows)):
        d, c, _, _, v = rows[i]
        pc, pv = rows[i - 1][1], rows[i - 1][4]
        ch = c / pc - 1
        flags.append({"d": d.isoformat(), "chg": round(ch * 100, 2), "vol_up": v > pv > 0,
                      "dist": bool(ch <= DIST_DROP and v > pv > 0)})
    recent = flags[-DIST_WINDOW:]
    out["dist_days"] = recent
    out["dist_count"] = sum(1 for f in recent if f["dist"])
    # rally attempt: lowest close in the last 30 sessions, day 1 = first up-close after it
    win = rows[-30:]
    lo_i = min(range(len(win)), key=lambda i: win[i][1])
    day, ftd = 0, None
    for j in range(lo_i + 1, len(win)):
        ch = win[j][1] / win[j - 1][1] - 1
        if ch > 0 and day == 0:
            day = 1
        elif day > 0:
            if win[j][1] < win[lo_i][1]:  # undercut the low: attempt dead
                day, ftd = 0, None
                continue
            day += 1
        if day >= FTD_MIN_DAY and ftd is None and ch >= FTD_GAIN and win[j][4] > win[j - 1][4]:
            ftd = {"date": win[j][0].isoformat(), "day": day, "gain": round(ch * 100, 2)}
    out["rally"] = {"low_date": win[lo_i][0].isoformat(), "low": round(win[lo_i][1], 2), "day": day}
    out["ftd"] = ftd
    return out


def regime(session: Session, asof: date) -> dict | None:
    try:
        from trading_intel.strategies import norseman_regime as nr
        st = nr.read_state(session, as_of=asof)
        if st is None:
            return None
        p = nr.state_payload(st)
        keep = ("as_of", "spx_close", "ath", "ath_date", "line", "dist_to_line", "session", "violations",
                "last_test", "dials", "events_now")
        return {k: p.get(k) for k in keep}
    except Exception:  # never break the tab for the regime card
        return None


def line_for_spx(session: Session, asof: date, n: int = SHOW) -> list[dict]:
    from trading_intel.strategies.norseman_regime import spx_bars
    days = nm.line_series(spx_bars(session, as_of=asof))
    return [{"d": x.d.isoformat(), "line": round(x.line, 2), "ath": round(x.ath, 2)} for x in days[-n:]]


# His published levels - "The Timer, Live" (Discord #daily-updates, Tue 12/1/26 11:20 AM). HIS numbers, dated and
# attributed on the page; they go stale when he republishes. (price, label, kind)
AUTHOR_ASOF = "2026-12-01 (The Timer, Live)"
AUTHOR_LEVELS = [
    (7477.00, "Stall line - achieve: week 4 close through it (by 12/11)", "goal"),
    (7297.49, "Week 2 close = FTD floor - week 3 close must hold above (12/4)", "hold"),
    (7201.00, "Rule 6 warning line", "warn"),
    (7136.93, "11/24 low - a close under = lower low", "warn"),
    (7060.07, "Bull/Bear Line - weekly closes 12/4 and 12/11 must hold", "line"),
    (6970.11, "The W's higher low - no undercut", "hold"),
    (6882.66, "Rule 1 - any print under = Muninn sells", "stop"),
    (6589.40, "-16% target on a fail", "fail"),
]
# "Two Lines. Two Paths." (same 12/1 post): his schematic HOLDS / BREAKS paths, read off the image by eye (approximate,
# clipped at 12/15) - drawn as a sketch, not a forecast.
AUTHOR_PATHS = {
    "holds": [("2026-12-01", 7395), ("2026-12-03", 7340), ("2026-12-04", 7345), ("2026-12-07", 7330), ("2026-12-08", 7530), ("2026-12-15", 7565)],
    "breaks": [("2026-12-01", 7395), ("2026-12-03", 6970), ("2026-12-09", 6880), ("2026-12-15", 6630)],
}
AUTHOR_WEEKS = [("Week 3", "2026-11-30", "2026-12-04"), ("Week 4", "2026-12-07", "2026-12-11")]
AUTHOR_BOXES = {
    "Must hold (11/30 to 12/11)": ["No print under 6,882.66", "No undercut of 6,970.11",
                                   "Weekly closes 12/4, 12/11 over 7,060.07", "VIX: no close over 28.29"],
    "Must achieve (by 12/11)": ["Week 3 close over 7,297.49", "Week 4 close through 7,477",
                                "Thrust by 12/2 or 80% pair", "RSP over 223.33; A-D new highs; HY OAS under 3.50",
                                "FTD: Nasdaq 11/30 (done)"],
    "The odds (since 1927)": ["First close -11% or deeper: 1 of 4 held. New highs makes it 2 of 5",
                              "Deep + a 2nd weekly close under: 0 recovered", "Green is the narrow path"],
    "Nasdaq FTD guardrail": ["FTD 11/30 close 24,479.21 (day 5, +1.45% on volume above Wed)",
                             "Close under 24,238.25 (FTD low of day) = fail: 30 of 34 failed",
                             "Close under 24,129.50 = full violation", "Distribution days 1-2 (12/1-12/2) = 95% fail"],
}


def timer(session: Session, asof: date) -> dict:
    """S&P daily since 10/1 + his levels + a few of his 'must hold' tests measured on our bars."""
    rows = _bars(session, "SPX", asof, 80)
    pts = [{"d": d.isoformat(), "c": round(c, 2), "h": round(h, 2), "l": round(lo, 2)}
           for d, c, h, lo, _ in rows if d >= date(2026, 10, 1)]
    since = [r for r in rows if r[0] >= date(2026, 11, 21)]
    low_since = min((r[3] for r in since), default=None)
    vix = _bars(session, "VIX", asof, 30)
    vmax = max((r[1] for r in vix if r[0] >= date(2026, 11, 24)), default=None)
    checks = [
        {"t": "No print under 6,882.66 since the 11/20 low", "ok": low_since is not None and low_since >= 6882.66,
         "v": None if low_since is None else round(low_since, 2)},
        {"t": "No undercut of 6,970.11 since 11/21", "ok": low_since is not None and low_since >= 6970.11,
         "v": None if low_since is None else round(low_since, 2)},
        {"t": "VIX: no close over 28.29 since 11/24", "ok": vmax is not None and vmax <= 28.29,
         "v": None if vmax is None else round(vmax, 2), "note": f"VIX data to {vix[-1][0]}" if vix else ""},
        {"t": "Last close over the Bull/Bear Line 7,060.07", "ok": bool(pts) and pts[-1]["c"] > 7060.07,
         "v": pts[-1]["c"] if pts else None},
        {"t": "Last close over week-2 close 7,297.49", "ok": bool(pts) and pts[-1]["c"] > 7297.49,
         "v": pts[-1]["c"] if pts else None},
    ]
    return {"asof_author": AUTHOR_ASOF, "pts": pts, "weeks": AUTHOR_WEEKS, "boxes": AUTHOR_BOXES, "checks": checks, "paths": AUTHOR_PATHS,
            "levels": [{"p": p, "t": t, "k": k} for p, t, k in AUTHOR_LEVELS]}


REBASE_DATE = date(2026, 10, 6)  # the S&P all-time high - every index rebased to 100 here to show the gaps
REL_SYMS = [("SPX", "S&P 500", "#F2F6FC"), ("RSP", "Equal-weight S&P (RSP)", "#2ECC71"), ("QQQ", "Nasdaq (QQQ)", "#5AA9FF"),
            ("QQQE", "Equal-weight Nasdaq (QQQE)", "#B266FF"), ("IXIC", "Nasdaq Composite (data ends 11/30)", "#FFB547"),
            ("IWM", "Small caps (IWM)", "#FF5A5F")]
AD_SOURCES = [("nyse", "NYSE A-D line"), ("nasdaq", "Nasdaq A-D line"), ("fmp_sp500", "S&P 500 A-D line")]


def _ema(vals: list[float], span: int) -> list[float]:
    k, out = 2 / (span + 1), []
    for v in vals:
        out.append(v if not out else out[-1] + k * (v - out[-1]))
    return out


def breadth(session: Session, asof: date) -> dict:
    """A-D lines (NYSE / Nasdaq / S&P 500), up-volume share + McClellan, indexes rebased to the S&P high, gaps to highs."""
    out: dict = {"ad": [], "rel": [], "ratios": [], "gaps": [], "tape": []}
    for src, label in AD_SOURCES:
        rows = session.execute(
            text("select ts, ad_line from breadth_snapshots where source=:s and ts<=:d and ad_line is not null "
                 "order by ts desc limit 260"), {"s": src, "d": asof}).all()
        rows = [(d, float(v)) for d, v in reversed(rows)]
        if len(rows) < 20:
            continue
        pk = max(range(len(rows)), key=lambda i: rows[i][1])
        out["ad"].append({"key": src, "label": label, "pts": [{"d": d.isoformat(), "v": round(v, 0)} for d, v in rows],
                          "peak_d": rows[pk][0].isoformat(), "peak": round(rows[pk][1], 0), "last": round(rows[-1][1], 0),
                          "off_peak": round(rows[-1][1] - rows[pk][1], 0), "since_peak": len(rows) - 1 - pk,
                          "asof": rows[-1][0].isoformat()})
    # tape: NYSE up-volume share + NYSE net advances + our McClellan (19/39 EMA of net advances; scale may differ from his NYMO)
    tr = session.execute(
        text("select ts, net_adv, up_volume, down_volume, advancers, decliners from breadth_snapshots "
             "where source='nyse' and ts<=:d order by ts"), {"d": asof}).all()
    if tr:
        nets = [float(r[1] or 0) for r in tr]
        mc = [a - b for a, b in zip(_ema(nets, 19), _ema(nets, 39))]
        for i in range(max(0, len(tr) - 30), len(tr)):
            d, net, uv, dv, adv, dec = tr[i]
            tot = float((uv or 0) + (dv or 0))
            out["tape"].append({"d": d.isoformat(), "uvol": round(float(uv or 0) / tot * 100, 1) if tot else None,
                                "add": int(adv or 0) - int(dec or 0), "mc": round(mc[i], 1)})
    # rebased index lines + gaps to the closing high
    base: dict[str, float] = {}
    for sym, label, color in REL_SYMS:
        rows = _bars(session, sym, asof, 130)
        if len(rows) < 20:
            continue
        b = next((r[1] for r in rows if r[0] >= REBASE_DATE), None)
        if not b:
            continue
        base[sym] = b
        pts = [{"d": r[0].isoformat(), "v": round(r[1] / b * 100, 2)} for r in rows if r[0] >= REBASE_DATE]
        out["rel"].append({"sym": sym, "label": label, "color": color, "pts": pts, "asof": rows[-1][0].isoformat()})
    for sym, label in [("SPX", "S&P 500"), ("RSP", "RSP"), ("QQQ", "QQQ"), ("QQQE", "QQQE"), ("IXIC", "Nasdaq Comp (to 11/30)"),
                       ("DIA", "Dow"), ("IWM", "IWM"), ("KRE", "KRE")]:
        rows = _bars(session, sym, asof, 252)
        if len(rows) < 20:
            continue
        hi = max(range(len(rows)), key=lambda i: rows[i][1])
        out["gaps"].append({"sym": sym, "label": label, "off_high": round((rows[-1][1] / rows[hi][1] - 1) * 100, 2),
                            "high_d": rows[hi][0].isoformat(), "asof": rows[-1][0].isoformat()})
    # equal-weight vs cap-weight ratios (rising = the average stock is leading)
    for a, b, label in [("RSP", "SPX", "RSP / S&P 500 (average stock vs index)"), ("QQQE", "QQQ", "QQQE / QQQ (average Nasdaq stock vs index)")]:
        ra, rb = {r[0]: r[1] for r in _bars(session, a, asof, 130)}, {r[0]: r[1] for r in _bars(session, b, asof, 130)}
        ds = sorted(d for d in ra if d in rb and d >= REBASE_DATE)
        if len(ds) > 5:
            r0 = ra[ds[0]] / rb[ds[0]]
            out["ratios"].append({"label": label, "pts": [{"d": d.isoformat(), "v": round(ra[d] / rb[d] / r0 * 100, 2)} for d in ds]})
    return out


DIV_PAIRS = [  # (price symbol, price label, A-D source, A-D label)
    ("SPX", "S&P 500", "nyse", "NYSE A-D line"), ("SPX", "S&P 500", "fmp_sp500", "S&P 500 A-D line"),
    ("RSP", "RSP (average stock)", "nyse", "NYSE A-D line"), ("QQQ", "Nasdaq (QQQ)", "nasdaq", "Nasdaq A-D line"),
]
CONFIRM_GAP = 5  # his rule: rail peak 5+ sessions before the price peak and still under it = divergence


def divergence(session: Session, asof: date) -> list[dict]:
    """Index closing peak vs the A-D line's peak: the date of each, the gap in sessions, how far each is off its peak."""
    out = []
    for sym, plabel, src, alabel in DIV_PAIRS:
        ad = session.execute(
            text("select ts, ad_line from breadth_snapshots where source=:s and ts<=:d and ad_line is not null order by ts"),
            {"s": src, "d": asof}).all()
        px = {r[0]: r[1] for r in _bars(session, sym, asof, 400)}
        rows = [(d, px[d], float(v)) for d, v in ad if d in px][-250:]
        if len(rows) < 30:
            continue
        pi = max(range(len(rows)), key=lambda i: rows[i][1])
        ai = max(range(len(rows)), key=lambda i: rows[i][2])
        gap = pi - ai  # + = the A-D line peaked BEFORE the price did
        a_off = rows[-1][2] - rows[ai][2]
        diverging = gap >= CONFIRM_GAP and a_off < 0
        out.append({"label": f"{plabel} vs {alabel}", "psym": sym, "plabel": plabel, "alabel": alabel,
                    "pts": [{"d": d.isoformat(), "p": round(p, 2), "a": round(a, 0)} for d, p, a in rows],
                    "p_peak_d": rows[pi][0].isoformat(), "p_peak": round(rows[pi][1], 2),
                    "a_peak_d": rows[ai][0].isoformat(), "a_peak": round(rows[ai][2], 0),
                    "gap": gap, "p_off_pct": round((rows[-1][1] / rows[pi][1] - 1) * 100, 2),
                    "a_off": round(a_off, 0), "a_last": round(rows[-1][2], 0),
                    "a_peak_at_start": ai < 8, "diverging": diverging, "asof": rows[-1][0].isoformat()})
    return out


def build(session: Session, asof: date) -> dict:
    idx = []
    for sym, label, role in INDEXES:
        s = series(session, sym, asof)
        if s:
            s.update(label=label, role=role)
            idx.append(s)
    lev = []
    for sym, label, what in LETFS:
        s = series(session, sym, asof, 60)
        if s:
            s.update(label=label, what=what)
            lev.append(s)
    try:
        bbl = line_for_spx(session, asof)
    except Exception:
        bbl = []
    return {"asof": asof.isoformat(), "regime": regime(session, asof), "bbl": bbl, "indexes": idx,
            "nasdaq": nasdaq_tracker(session, asof), "letfs": lev, "timer": timer(session, asof), "breadth": breadth(session, asof), "divergence": divergence(session, asof)}
