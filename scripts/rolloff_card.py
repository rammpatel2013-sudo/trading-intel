#!/usr/bin/env python3
"""rolloff_card.py - created 2026-12-19. Nightly gamma + vanna roll-off cards -> Discord "map" channel only.

Mithil 12/19 ("roll off visual is imp. Vanna and gamma both. Discord alert only"), after the Alphatica
"SPY Quarterly OPEX Gamma Decay" chart: what is left of the dealer book after each expiry, for gamma AND vanna,
SPX + SPY + QQQ, from the newest close book. Discord gets TWO cards + ~7 lines (Mithil 12/19: "simple visual easy
to understand n read ... not more than 20-30 sec"): where SPX sits vs the gamma zero line for the next session, what
past days that started there did (walk-forward test, ZONES), where the line moves through the roll-off, and the
SqueezeMetrics trend-day check; card 2 (12/20 "i want 0DTE, min by min") = today's session every minute from
sd_levels: price, the cockpit's 0DTE gamma zero line, the biggest-gamma strike, calm / push at price. The roll-off
bars + zero-line path cards per symbol stay on disk (reports/rolloff).
Maths: ``trading_intel.greeks.rolloff_path`` (spot and IV held, clock
moved to each expiry, naive dealer book - read timing and shape, not size).

Reads only existing tables (oi_chain_eod via ``session_levels.next_book``, greeks_snapshots spot, sd_levels,
squeezemetrics_daily). No table, no new
DSM task: chained on "TI desk brief" 19:00 (after squeezemetrics 18:xx).

Run (NAS):  bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh rolloff_card
Flags: --as-of YYYY-MM-DD  --symbols SPX,SPY,QQQ  --no-push  --fixture PATH (saved books, no DB)  --out DIR
"""
# ruff: noqa: E501, RUF001, ANN401  (PIL draw handles are duck-typed)

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from trading_intel.greeks.rolloff_path import rolloff_path  # noqa: E402

OUT_DIR = REPO / "reports" / "rolloff"
SYMBOLS = ("SPX", "SPY", "QQQ")
W, H = 1080, 1350
BG, PANEL, GRID, TEXT, SUB = (
    (13, 20, 32),
    (22, 31, 48),
    (60, 72, 96),
    (240, 244, 250),
    (190, 200, 218),
)
POS, NEG, VPOS, VNEG, GOLD = (
    (52, 199, 120),
    (235, 87, 87),
    (90, 170, 255),
    (255, 159, 67),
    (255, 200, 60),
)


# ---------------------------------------------------------------- inputs
def load_books(session: Any, symbols: tuple[str, ...], as_of: date | None) -> dict[str, Any]:
    """{SYM: {"ts", "spot", "chain" (DataFrame)}} from the newest chain on/before ``as_of``: the every-expiry chain
    priced the house way (2026-12-21, greeks/session_levels), so "now" IS the stored house flip."""
    from trading_intel.greeks.session_levels import next_book

    got = {sym: next_book(session, sym, as_of) for sym in symbols}
    return {sym: b for sym, b in got.items() if b}


def load_squeeze(session: Any) -> dict[str, Any] | None:
    """Latest SqueezeMetrics row (their dealer-gamma model) - the input of the tested trend-day rule."""
    from sqlalchemy import select

    from trading_intel.memory.models import SqueezeMetricsDaily as Sq

    row = session.execute(select(Sq).order_by(Sq.date.desc()).limit(1)).scalar_one_or_none()
    if row is None or row.gex is None:
        return None
    return {"date": row.date.isoformat(), "gex": float(row.gex)}


MIN_COLS = ("ts", "spot", "line", "edge", "pin", "gex", "em")


def load_minutes(session: Any, sym: str, day: date) -> list[dict[str, Any]]:
    """The cockpit's 0DTE book every minute of ``day`` (sd_levels, written by sd_live.py: house zero line,
    edge flag, biggest-gamma strike, gamma at price), 09:30-16:00."""
    from sqlalchemy import select

    from trading_intel.memory.models import SdLevel

    lo, hi = (
        datetime.combine(day, datetime.min.time()).replace(hour=9, minute=30),
        datetime.combine(day, datetime.min.time()).replace(hour=16),
    )
    rows = session.execute(
        select(
            SdLevel.ts,
            SdLevel.spot,
            SdLevel.gamma_flip,
            SdLevel.flip_edge,
            SdLevel.max_gamma,
            SdLevel.gex_at_spot_bn,
            SdLevel.em,
        )
        .where(SdLevel.symbol == sym, SdLevel.book == "0dte", SdLevel.ts >= lo, SdLevel.ts <= hi)
        .order_by(SdLevel.ts)
    ).all()
    return [dict(zip(MIN_COLS, r, strict=True)) for r in rows if r[1] is not None]


def minutes_from_fixture(raw: dict[str, Any], sym: str, day: str) -> list[dict[str, Any]]:
    """Saved sd_levels rows [ts, spot, line, edge, pin, gex, em, ...] -> the same dicts, 09:30-16:00."""
    out = []
    for r in (raw.get("minutes") or {}).get(sym, []):
        ts = datetime.fromisoformat(r[0])
        if (
            ts.date().isoformat() == day
            and "09:30" <= ts.strftime("%H:%M") <= "16:00"
            and r[1] is not None
        ):
            out.append(dict(zip(MIN_COLS, [ts, *r[1:7]], strict=True)))
    return out


def books_from_fixture(path: Path, symbols: tuple[str, ...]) -> dict[str, Any]:
    """Saved books {SYM: {"ts", "spot", "rows": [[strike, cp, iv, oi, expiry, source], ...]}} with the
    same filters ``tenor_data.load_book`` applies."""
    import pandas as pd

    from trading_intel.market.expiry_floor import first_live_expiry, is_dead_am

    raw = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    for sym in symbols:
        b = raw.get(sym)
        if not b:
            continue
        ts = datetime.fromisoformat(b["ts"])
        rows = [
            r
            for r in b["rows"]
            if date.fromisoformat(r[4]) >= first_live_expiry(ts)
            and not is_dead_am(r[5], date.fromisoformat(r[4]), ts)
        ]
        out[sym] = {
            "ts": ts,
            "spot": float(b["spot"]),
            "chain": pd.DataFrame(
                [r[:5] for r in rows], columns=["strike", "cp", "iv", "oi", "expiry"]
            ),
        }
    return out


def _day(ts: Any) -> date:
    return ts.date() if isinstance(ts, datetime) else ts


def build(books: dict[str, Any]) -> dict[str, Any]:
    paths = {}
    for sym, b in books.items():
        day = b["ts"].date() if isinstance(b["ts"], datetime) else b["ts"]
        r = rolloff_path(b["chain"], b["spot"], day)
        if r.get("found"):
            paths[sym] = r
    return paths


# ---------------------------------------------------------------- words
def _d(iso: str | None) -> str:
    if not iso or iso == "now":
        return "now"
    d = date.fromisoformat(iso)
    return f"{d.strftime('%a')} {d.month}/{d.day}"


def _n(x: float | None) -> str:
    if x is None:
        return "-"
    return f"{x:+.1f}" if abs(x) >= 1 else f"{x:+.2f}"


def gamma_line(s: dict[str, Any]) -> str:
    now, lo = s["now"], s["lowest"]
    if now > 0 and s["flip_after"]:
        return f"Gamma turns SHORT after {_d(s['flip_after'])}"
    if now <= 0 and not s["flip_after"]:
        if lo < now and now:
            return f"Gamma short; shortest after {_d(s['lowest_after'])} ({lo / now:.1f}x now)"
        return "Gamma short; shrinks from here"
    if now < 0 and s["flip_after"]:
        return f"Gamma turns LONG after {_d(s['flip_after'])}"
    return f"Gamma stays long; thinnest after {_d(s['lowest_after'])}"


def vanna_line(s: dict[str, Any], last: str | None = None) -> str:
    now, end = s["now"], s["end"]
    if s["flip_after"]:
        return f"Vanna flips {'negative' if now > 0 else 'positive'} after {_d(s['flip_after'])}"
    if now and end is not None:
        return f"Vanna {'support' if now > 0 else 'drag'} down to {100 * end / now:.0f}% of now by {_d(last)}"
    return "Vanna flat"


ODDS_KEY = {"SPX": "SPX", "SPY": "SPX", "QQQ": "NDX"}


def next_session(day: date) -> date:
    from trading_intel.timeutils import is_trading_session

    d = day + timedelta(days=1)
    while not is_trading_session(d):
        d += timedelta(days=1)
    return d


def _p(x: float | None, spot: float) -> str:
    if x is None:
        return "-"
    return f"{x:,.0f}" if spot >= 1000 else f"{x:,.1f}"


# Where price opened vs the gamma zero line made before the open, and what the session did.
# Walk-forward test, re-run 2026-12-21 with each expiry on its own forward (the line sits ~12 pts lower; before:
# 11/26, 8/45, 20/0): SPX 08:35 books 2026-07-28 -> 12-18, 100 sessions; "normal move" = one day's expected move; trend day = next_day_call.trend_day (TTWD strict, base 11%).
ZONES = {
    "above": {
        "head": "No clear edge",
        "trend": 11,
        "tag": 33,
        "n": 45,
        "say": "above the line: no edge seen - trend day 11%, line re-tested 33% of days",
    },
    "near": {
        "head": "Quieter day more likely",
        "trend": 6,
        "tag": 53,
        "n": 34,
        "say": "within 1 normal move under the line: trend day 6%, price tagged the line 53% of days",
    },
    "far": {
        "head": "Trend day risk x2",
        "trend": 21,
        "tag": 0,
        "n": 20,
        "say": "more than 1 normal move under the line: trend day 21%, the line was never reached",
    },
    "none": {
        "head": "One side all the way",
        "trend": None,
        "tag": None,
        "n": 1,
        "say": "no zero line within 3 normal moves: dealers one way at every nearby price (no history yet)",
    },
}
TEST_NOTE = "test 7/28-12/18, 100 days"


def zone(st: dict[str, Any], spot: float) -> str:
    z, em = st.get("zero_line"), st.get("em") or 0.0
    if z is None or not em:
        return "none"
    gap = (spot - z) / em
    if gap >= 0:
        return "above"
    return "near" if gap > -1 else "far"


def squeeze_line(sq: dict[str, Any] | None, book_day: str, sym: str = "SPX") -> str:
    """Second check: the tested SqueezeMetrics rule (next_day_call.TREND_ODDS)."""
    from trading_intel.strategies.next_day_call import TREND_ODDS

    o = TREND_ODDS[ODDS_KEY.get(sym, "SPX")]
    if not sq:
        return "2nd check: no SqueezeMetrics reading tonight."
    late = "" if sq["date"] == book_day else f" (from {_d(sq['date'])})"
    if sq["gex"] < 0:
        return f"2nd check: SqueezeMetrics gamma below zero{late} -> trend day {o['neg']}% vs {o['pos']}% normal."
    return f"2nd check: SqueezeMetrics gamma above zero{late} -> no trend warning."


def line_path(p: dict[str, Any]) -> list[tuple[str, float]]:
    """(date label, zero line) for the next week-end and the last bar, where they exist (roll-off, price held)."""
    st = p["steps"]
    out: list[tuple[str, float]] = []
    zs = [x for x in st[1:] if x.get("zero_line") is not None]
    if zs:
        wk = zs[min(len(zs) - 1, 3)]
        out.append((_d(wk["date"]), wk["zero_line"]))
        if zs[-1] is not wk:
            out.append((_d(zs[-1]["date"]), zs[-1]["zero_line"]))
    return out


def minute_summary(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Today's 0DTE minutes in numbers: share of minutes calm at price, times price crossed the line,
    where the line opened / closed, the closing biggest-gamma strike (pin)."""
    if not rows:
        return None
    calm = sum(1 for r in rows if (r["gex"] or 0) > 0)
    lined = [r for r in rows if r["line"] is not None]
    crosses = 0
    for a, b in pairwise(lined):
        if (a["spot"] - a["line"]) * (b["spot"] - b["line"]) < 0:
            crosses += 1
    pins = [r["pin"] for r in rows if r["pin"] is not None]
    return {
        "n": len(rows),
        "calm_pct": round(100 * calm / len(rows)),
        "crosses": crosses,
        "line_open": lined[0]["line"] if lined else None,
        "line_close": lined[-1]["line"] if lined else None,
        "pin_close": pins[-1] if pins else None,
        "spot_open": rows[0]["spot"],
        "spot_close": rows[-1]["spot"],
        "day": rows[0]["ts"].date().isoformat(),
    }


def minutes_headline(m: dict[str, Any]) -> str:
    pct = m["calm_pct"]
    if pct >= 85:
        side = f"Calm day: price ABOVE the 0DTE line {pct}% of minutes"
    elif pct <= 15:
        side = f"Push day: price UNDER the 0DTE line {100 - pct}% of minutes"
    else:
        side = f"Mixed: calm {pct}% of minutes"
    return side + (f", crossed {m['crosses']}x" if m["crosses"] else "")


def minutes_line(m: dict[str, Any] | None, sym: str) -> str:
    if not m:
        return ""
    sp = m["spot_close"]
    parts = [f"{_d(m['day'])} 0DTE min by min ({sym}): {minutes_headline(m).split(': ', 1)[-1]}"]
    if m["line_open"] is not None:
        parts.append(f"line {_p(m['line_open'], sp)} -> {_p(m['line_close'], sp)}")
    if m["pin_close"] is not None:
        parts.append(f"pin {_p(m['pin_close'], sp)} at the close")
    return " · ".join(parts) + "."


def story(
    paths: dict[str, Any], sq: dict[str, Any] | None = None, minutes: dict[str, Any] | None = None
) -> str:
    """Short Discord text, readable in ~20 s (Mithil 12/19: 'simple visual easy to understand n read')."""
    if not paths:
        return ""
    sym = "SPX" if "SPX" in paths else next(iter(paths))
    p = paths[sym]
    st, spot = p["steps"][0], p["spot"]
    nxt = _d(next_session(date.fromisoformat(p["book_day"])).isoformat())
    zn = zone(st, spot)
    z = st.get("zero_line")
    lines = [f"**{nxt} · {sym}: {ZONES[zn]['head']}**"]
    if z is not None:
        side = "above" if spot >= z else "under"
        lines.append(
            f"{_p(spot, spot)} is {_p(abs(spot - z), spot)} pts {side} the gamma line {_p(z, spot)} - "
            f"past days here: {ZONES[zn]['say'].split(': ', 1)[1]}."
        )
        lines.append(
            f"Watch: a 15-min close through {_p(z, spot)} after 10:30 that holds = trend that way."
        )
    path = line_path(p)
    if path and z is not None:
        way = "up" if path[-1][1] > z else "down"
        lines.append(
            "Line moves " + way + ": " + " · ".join(f"{d} {_p(v, spot)}" for d, v in path) + "."
        )
    ml = minutes_line(minutes, sym)
    if ml:
        lines.append(ml)
    lines.append(squeeze_line(sq, p["book_day"], sym))
    others = []
    for o, q in paths.items():
        if o == sym or q["steps"][0].get("zero_line") is None:
            continue
        oz = q["steps"][0]["zero_line"]
        others.append(f"{o} {'above' if q['spot'] >= oz else 'under'} {_p(oz, q['spot'])}")
    if others:
        lines.append("Also: " + " · ".join(others) + ".")
    return "\n".join(lines)[:1990]


# ---------------------------------------------------------------- picture
def _font(size: int, bold: bool = True):  # noqa: ANN202
    """DejaVu, else Liberation / FreeSans (the image's Playwright fonts), else Pillow's own scalable font."""
    from PIL import ImageFont

    if bold:
        names = (
            "DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "arialbd.ttf",
        )
    else:
        names = (
            "DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
            "arial.ttf",
        )
    for f in names:
        try:
            return ImageFont.truetype(f, size)
        except Exception:  # noqa: S112
            continue
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _center(dr: Any, x: float, y: float, s: str, f: Any, fill: tuple) -> None:
    w = dr.textlength(s, font=f)
    dr.text((x - w / 2, y), s, font=f, fill=fill)


def _panel(
    dr: Any,
    box: tuple[int, int, int, int],
    steps: list[dict],
    key: str,
    title: str,
    meaning: str,
    pos: tuple,
    neg: tuple,
    headline: str,
) -> None:
    x0, y0, x1, y1 = box
    dr.rounded_rectangle(box, radius=22, fill=PANEL)
    dr.text((x0 + 28, y0 + 18), title, font=_font(34), fill=TEXT)
    dr.text((x0 + 28, y0 + 62), headline, font=_font(32), fill=GOLD)
    dr.text((x0 + 28, y0 + 104), meaning, font=_font(24, bold=False), fill=SUB)
    vals = [s[key] for s in steps]
    vmax, vmin = max(max(vals), 0.0), min(min(vals), 0.0)
    axis = y1 - 92  # date labels start here
    top = y0 + 175 + (34 if vmax > 0 else 0)  # room for the value over the tallest bar
    bot = axis - (40 if vmin < 0 else 6)  # room for the value under the deepest bar
    span = (vmax - vmin) or 1.0
    zero = top + (bot - top) * vmax / span
    dr.line((x0 + 20, zero, x1 - 20, zero), fill=GRID, width=3)
    n = len(vals)
    slot = (x1 - x0 - 40) / n
    fv = _font(22)
    fl, fw = _font(22), _font(20, bold=False)
    for i, (s, v) in enumerate(zip(steps, vals, strict=True)):
        cx = x0 + 20 + slot * (i + 0.5)
        bw = slot * 0.66
        yv = top + (bot - top) * (vmax - v) / span
        col = pos if v >= 0 else neg
        dr.rectangle(
            (cx - bw / 2, min(yv, zero), cx + bw / 2, max(yv, zero) + (1 if yv == zero else 0)),
            fill=col,
        )
        lab = _n(v)
        ly = yv - 30 if v >= 0 else yv + 6
        _center(dr, cx, ly, lab, fv, TEXT)
        if s["label"] == "now":
            l1, l2 = "Now", ""
        else:
            d = date.fromisoformat(s["date"])
            l1, l2 = f"{d.month}/{d.day}", d.strftime("%a")
        hot = s.get("is_monthly")
        _center(dr, cx, axis + 18, l1, fl, GOLD if hot else TEXT)
        _center(dr, cx, axis + 46, l2 + (" M" if hot else ""), fw, GOLD if hot else SUB)


def render_card(sym: str, p: dict[str, Any], path: Path) -> Path:
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (W, H), BG)
    dr = ImageDraw.Draw(im)
    dr.text((44, 34), f"{sym}  ·  what's left after each expiry", font=_font(46), fill=TEXT)
    dr.text(
        (44, 98),
        f"{_d(p['book_day'])} close book · {sym} {p['spot']:,.2f} · price and IV held",
        font=_font(27, bold=False),
        fill=SUB,
    )
    _panel(
        dr,
        (30, 150, W - 30, 735),
        p["steps"],
        "gamma",
        "Gamma  ($bn per 1% move)",
        "+ = dealers calm moves    − = dealers add to moves",
        POS,
        NEG,
        gamma_line(p["gamma"]),
    )
    _panel(
        dr,
        (30, 755, W - 30, 1270),
        p["steps"],
        "vanna",
        "Vanna  ($bn per vol point)",
        "+ = dealers buy when vol falls    − = they sell when vol falls",
        VPOS,
        VNEG,
        vanna_line(p["vanna"], p["steps"][-1]["date"]),
    )
    dr.text(
        (44, 1290),
        "Naive dealer book (long calls, short puts): read timing + shape, not size.  M = monthly",
        font=_font(22, bold=False),
        fill=SUB,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


def levels_headline(p: dict[str, Any]) -> str:
    st, spot = p["steps"], p["spot"]
    z0 = st[0].get("zero_line")
    zs = [x for x in st if x.get("zero_line") is not None]
    if z0 is None or not zs:
        return "No zero line near price - one side all the way"
    now = "ABOVE the line now" if spot >= z0 else "UNDER the line now"
    last = zs[-1]
    return f"Price {now}; line at {_p(last['zero_line'], spot)} by {_d(last['date'])}"


def render_levels(sym: str, p: dict[str, Any], path: Path) -> Path:
    """Card 2: where the gamma zero line and the push / calm points sit after each expiry (price held)."""
    from PIL import Image, ImageDraw

    h2 = 1200
    im = Image.new("RGB", (W, h2), BG)
    dr = ImageDraw.Draw(im)
    st, spot = p["steps"], p["spot"]
    dr.text((44, 34), f"{sym}  ·  where the gamma line moves", font=_font(46), fill=TEXT)
    dr.text(
        (44, 98),
        f"price held at {_p(spot, spot)} · each bar = the book left after that day",
        font=_font(27, bold=False),
        fill=SUB,
    )
    box = (30, 150, W - 30, h2 - 190)
    x0, y0, x1, y1 = box
    dr.rounded_rectangle(box, radius=22, fill=PANEL)
    dr.text((x0 + 28, y0 + 18), levels_headline(p), font=_font(32), fill=GOLD)
    vals = [spot] + [
        x[k] for x in st for k in ("zero_line", "most_short", "most_long") if x.get(k) is not None
    ]
    em = st[0].get("em") or spot * 0.01
    lo, hi = min(vals) - 0.4 * em, max(vals) + 0.4 * em
    top, axis = y0 + 80, y1 - 92
    bot = axis - 10

    def y(v: float) -> float:
        return top + (bot - top) * (hi - v) / (hi - lo)

    n = len(st)
    slot = (x1 - x0 - 150) / n
    left = x0 + 130
    calm, push = (24, 58, 44), (66, 30, 36)
    for i, x in enumerate(st):
        a, b = left + slot * i, left + slot * (i + 1)
        z = x.get("zero_line")
        if z is None:
            dr.rectangle((a, top, b, bot), fill=push if x["gamma"] < 0 else calm)
        else:
            zz = min(max(y(z), top), bot)
            dr.rectangle((a, top, b, zz), fill=calm)
            dr.rectangle((a, zz, b, bot), fill=push)
    fy = _font(22, bold=False)
    for k in range(5):  # price grid
        v = lo + (hi - lo) * k / 4
        dr.line((left, y(v), x1 - 20, y(v)), fill=GRID, width=1)
        dr.text((x0 + 14, y(v) - 12), _p(v, spot), font=fy, fill=SUB)
    py = y(spot)
    for xx in range(int(left), int(x1 - 20), 18):
        dr.line((xx, py, xx + 10, py), fill=TEXT, width=3)
    dr.text((x1 - 200, py - 34), f"price {_p(spot, spot)}", font=_font(24), fill=TEXT)
    pts = []
    fv = _font(21)
    for i, x in enumerate(st):
        cx = left + slot * (i + 0.5)
        for k, col in (("most_short", NEG), ("most_long", POS)):
            if x.get(k) is not None:
                v = y(x[k])
                dr.ellipse((cx - 9, v - 9, cx + 9, v + 9), fill=col)
        z = x.get("zero_line")
        if z is not None:
            pts.append((cx, y(z)))
        if x["label"] == "now":
            l1, l2 = "Now", ""
        else:
            d = date.fromisoformat(x["date"])
            l1, l2 = f"{d.month}/{d.day}", d.strftime("%a")
        hot = x.get("is_monthly")
        _center(dr, cx, axis + 18, l1, _font(22), GOLD if hot else TEXT)
        _center(
            dr,
            cx,
            axis + 46,
            l2 + (" M" if hot else ""),
            _font(20, bold=False),
            GOLD if hot else SUB,
        )
    if len(pts) >= 2:
        dr.line(pts, fill=GOLD, width=5)
    for i, (cx, v) in enumerate(pts):
        dr.ellipse((cx - 8, v - 8, cx + 8, v + 8), fill=GOLD)
        if i in (0, len(pts) - 1) or i == len(pts) // 2:
            zv = lo + (hi - lo) * (bot - v) / (bot - top)
            _center(dr, cx, v - 34, _p(zv, spot), fv, GOLD)
    fl = _font(25)
    dr.text((44, h2 - 172), "gold line = gamma zero line", font=fl, fill=GOLD)
    dr.text((44, h2 - 136), "green zone (above it) = dealers calm moves", font=fl, fill=POS)
    dr.text((44, h2 - 100), "red zone (below it) = dealers push moves", font=fl, fill=NEG)
    dr.text(
        (44, h2 - 60),
        "dots: red = push hardest · green = calm strongest",
        font=_font(24, bold=False),
        fill=SUB,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


def render_minutes(sym: str, rows: list[dict[str, Any]], path: Path) -> Path:
    """Card 2 (Mithil 12/20 "i want 0DTE, min by min"): today's session, every minute - price, the 0DTE
    gamma zero line, the biggest-gamma strike (pin), and whether dealers were calming or pushing at price."""
    from PIL import Image, ImageDraw

    m = minute_summary(rows) or {}
    h2 = 1200
    im = Image.new("RGB", (W, h2), BG)
    dr = ImageDraw.Draw(im)
    d = date.fromisoformat(m["day"])
    sp = m["spot_close"]
    dr.text((44, 34), f"{sym}  ·  0DTE gamma line, minute by minute", font=_font(40), fill=TEXT)
    dr.text(
        (44, 94),
        f"{d.strftime('%a')} {d.month}/{d.day} · cockpit 0DTE book (open interest + today's trades)",
        font=_font(25, bold=False),
        fill=SUB,
    )
    x0, y0, x1, y1 = 30, 146, W - 30, h2 - 200
    dr.rounded_rectangle((x0, y0, x1, y1), radius=22, fill=PANEL)
    dr.text((x0 + 28, y0 + 16), minutes_headline(m), font=_font(30), fill=GOLD)
    vals = [r["spot"] for r in rows] + [r["line"] for r in rows if r["line"] is not None]
    vals += [r["pin"] for r in rows if r["pin"] is not None]
    rng = max(vals) - min(vals) or 1.0
    lo, hi = min(vals) - 0.06 * rng, max(vals) + 0.06 * rng
    left, right, top, bot = x0 + 120, x1 - 24, y0 + 74, y1 - 70

    def x(ts: datetime) -> float:
        mins = (ts.hour * 60 + ts.minute) - 570
        return left + (right - left) * min(max(mins, 0), 390) / 390

    def y(v: float) -> float:
        return top + (bot - top) * (hi - v) / (hi - lo)

    calm, push = (24, 58, 44), (66, 30, 36)
    for a, b in zip(rows, [*rows[1:], None], strict=True):
        xa = x(a["ts"])
        xb = x(b["ts"]) if b else xa + (right - left) / 390
        dr.rectangle((xa, top, max(xb, xa + 1), bot), fill=calm if (a["gex"] or 0) > 0 else push)
    fy = _font(22, bold=False)
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        dr.line((left, y(v), right, y(v)), fill=GRID, width=1)
        dr.text((x0 + 12, y(v) - 12), _p(v, sp), font=fy, fill=SUB)
    for hh in (10, 11, 12, 13, 14, 15, 16):
        xx = x(datetime.combine(d, datetime.min.time()).replace(hour=hh))
        dr.line((xx, top, xx, bot), fill=GRID, width=1)
        _center(
            dr,
            xx,
            bot + 14,
            f"{hh if hh <= 12 else hh - 12}{'am' if hh < 12 else 'pm'}",
            _font(22),
            SUB,
        )
    pin = [(x(r["ts"]), y(r["pin"])) for r in rows if r["pin"] is not None]
    for i in range(0, len(pin) - 1, 2):
        dr.line((pin[i], pin[i + 1]), fill=POS, width=3)
    seg: list[
        tuple[float, float]
    ] = []  # 5-minute rolling median so the line reads, gaps where none
    for i, r in enumerate([*rows, {"line": None, "ts": rows[-1]["ts"]}]):
        if r["line"] is None:
            if len(seg) > 1:
                dr.line(seg, fill=GOLD, width=5)
            seg = []
            continue
        win = [q["line"] for q in rows[max(0, i - 2) : i + 3] if q["line"] is not None]
        seg.append((x(r["ts"]), y(sorted(win)[len(win) // 2])))
    dr.line([(x(r["ts"]), y(r["spot"])) for r in rows], fill=TEXT, width=4)
    if m.get("line_close") is not None:
        dr.text(
            (right - 170, y(m["line_close"]) + 8),
            f"line {_p(m['line_close'], sp)}",
            font=_font(24),
            fill=GOLD,
        )
    dr.text((right - 170, y(sp) - 34), f"price {_p(sp, sp)}", font=_font(24), fill=TEXT)
    fl = _font(25)
    dr.text((44, h2 - 180), "white = price   gold = 0DTE gamma zero line", font=fl, fill=TEXT)
    dr.text(
        (44, h2 - 144),
        "green dashes = biggest-gamma strike (where price tends to pin)",
        font=fl,
        fill=POS,
    )
    dr.text((44, h2 - 108), "green background = dealers calm moves at price", font=fl, fill=POS)
    dr.text((44, h2 - 72), "red background = dealers push moves at price", font=fl, fill=NEG)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


def render_watch(sym: str, p: dict[str, Any], path: Path, sq: dict[str, Any] | None = None) -> Path:
    """THE Discord card: next session in one look - where price sits vs the gamma line, what past days did."""
    from PIL import Image, ImageDraw

    side = 1080
    im = Image.new("RGB", (side, side), BG)
    dr = ImageDraw.Draw(im)
    st, spot = p["steps"][0], p["spot"]
    z, em = st.get("zero_line"), st.get("em") or spot * 0.006
    zn = zone(st, spot)
    info = ZONES[zn]
    nxt = next_session(date.fromisoformat(p["book_day"]))
    col = {"above": TEXT, "near": POS, "far": NEG, "none": GOLD}[zn]
    dr.text(
        (44, 30), f"{sym}  ·  {nxt.strftime('%a')} {nxt.month}/{nxt.day}", font=_font(44), fill=SUB
    )
    dr.text((44, 88), info["head"], font=_font(64), fill=col)
    sub = (
        f"{_p(spot, spot)} is {_p(abs(spot - z), spot)} pts {'ABOVE' if spot >= z else 'UNDER'} the gamma line"
        if z is not None
        else "no gamma line near price"
    )
    dr.text((44, 172), sub, font=_font(32), fill=TEXT)

    # ladder: price scale, green above the line (dealers calm moves), red below (dealers push moves)
    x0, y0, x1, y1 = 44, 236, side - 44, 700
    dr.rounded_rectangle((x0, y0, x1, y1), radius=22, fill=PANEL)
    marks = [v for v in (spot, z, st.get("most_short"), st.get("most_long")) if v is not None]
    lo = min(*marks, spot - 1.2 * em) - 0.2 * em
    hi = max(*marks, spot + 1.2 * em) + 0.2 * em
    lo, hi = max(lo, spot - 4 * em), min(hi, spot + 4 * em)

    def y(v: float) -> float:
        return y0 + 20 + (y1 - y0 - 40) * (hi - v) / (hi - lo)

    bx0, bx1 = x0 + 30, x0 + 560
    if z is not None and lo < z < hi:
        dr.rectangle((bx0, y0 + 20, bx1, y(z)), fill=(24, 58, 44))
        dr.rectangle((bx0, y(z), bx1, y1 - 20), fill=(66, 30, 36))
    else:
        dr.rectangle(
            (bx0, y0 + 20, bx1, y1 - 20), fill=(66, 30, 36) if st["gamma"] < 0 else (24, 58, 44)
        )
    dr.rectangle(
        (bx0 + 150, y(spot + em), bx1 - 150, y(spot - em)), outline=SUB, width=3
    )  # +-1 normal move
    dr.text((bx0 + 160, y(spot + em) + 4), "1 normal day", font=_font(20, bold=False), fill=SUB)
    lab = _font(30)

    def mark(v: float | None, color: tuple, text: str, width: int = 5) -> None:
        if v is None or not (lo <= v <= hi):
            return
        dr.line((bx0, y(v), bx1, y(v)), fill=color, width=width)
        dr.text((bx1 + 20, y(v) - 18), f"{text} {_p(v, spot)}", font=lab, fill=color)

    mark(st.get("most_long"), POS, "calm strongest", 3)
    mark(st.get("most_short"), NEG, "push hardest", 3)
    mark(z, GOLD, "gamma line", 7)
    py = y(spot)
    dr.polygon([(bx0 - 22, py - 16), (bx0 - 22, py + 16), (bx0 + 4, py)], fill=TEXT)
    dr.line((bx0, py, bx1, py), fill=TEXT, width=4)
    ly = py  # the price label moves off the gamma line's label when the two are close
    if z is not None and abs(y(z) - py) < 38:
        ly = y(z) + (38 if py > y(z) else -38)
    dr.text(
        (bx1 + 20, ly - 18),
        f"price {_p(spot, spot)}",
        font=lab,
        fill=TEXT,
    )
    dr.text((bx0 + 12, y0 + 26), "dealers calm moves", font=_font(22), fill=POS)
    dr.text((bx0 + 12, y1 - 62), "dealers push moves", font=_font(22), fill=NEG)

    # past days that started here
    yb = 726
    dr.text(
        (44, yb),
        f"Past days that started here ({TEST_NOTE}):",
        font=_font(26, bold=False),
        fill=SUB,
    )
    if info["trend"] is not None:
        dr.text((44, yb + 40), f"trend day {info['trend']}%", font=_font(46), fill=col)
        dr.text((520, yb + 40), f"tagged the line {info['tag']}%", font=_font(46), fill=GOLD)
    else:
        dr.text((44, yb + 40), "no history yet", font=_font(46), fill=GOLD)
    lp = line_path(p)
    yr = yb + 120
    if lp and z is not None:
        txt = "Line next:  " + "   ".join(f"{d} {_p(v, spot)}" for d, v in lp)
        dr.text((44, yr), txt + ("  ↑" if lp[-1][1] > z else "  ↓"), font=_font(32), fill=GOLD)
    if z is not None:
        dr.text(
            (44, yr + 52),
            f"Trend signal: 15-min close through {_p(z, spot)} after 10:30 that holds",
            font=_font(28, bold=False),
            fill=TEXT,
        )
    dr.text(
        (44, side - 44),
        squeeze_line(sq, p["book_day"], sym) + "  ·  naive dealer book",
        font=_font(21, bold=False),
        fill=SUB,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


def run(args: argparse.Namespace) -> dict[str, Any]:
    symbols = tuple(s.strip().upper() for s in args.symbols.split(",") if s.strip())
    settings = None
    if args.fixture:
        books = books_from_fixture(Path(args.fixture), symbols)
    else:
        from trading_intel.config import get_settings
        from trading_intel.memory.db import make_session_factory

        settings = get_settings()
        with make_session_factory(settings)() as s:
            books = load_books(s, symbols, date.fromisoformat(args.as_of) if args.as_of else None)
            sq = load_squeeze(s)
            main_sym = "SPX" if "SPX" in books else next(iter(books), "SPX")
            mins = (
                load_minutes(s, main_sym, _day(books[main_sym]["ts"])) if main_sym in books else []
            )
    if args.fixture:
        raw = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
        sq = raw.get("squeeze")
        main_sym = "SPX" if "SPX" in books else next(iter(books), "SPX")
        mins = (
            minutes_from_fixture(raw, main_sym, _day(books[main_sym]["ts"]).isoformat())
            if main_sym in books
            else []
        )
    paths = build(books)
    msum = minute_summary(mins)
    text = story(paths, sq, msum)
    print(text or "no books - nothing to post")
    if not paths:
        return {"found": False}
    out = Path(args.out) if args.out else OUT_DIR
    tag = next(iter(paths.values()))["book_day"].replace("-", "")
    pngs = [
        render_watch(main_sym, paths[main_sym], out / f"rolloff_{tag}_{main_sym}_watch.png", sq)
    ]
    if len(mins) >= 30:  # 12/20: today's 0DTE line minute by minute
        pngs.append(render_minutes(main_sym, mins, out / f"rolloff_{tag}_{main_sym}_0dte_min.png"))
    detail = []  # kept on disk (reports/rolloff), not posted: Discord gets the two cards only
    for sym, p in paths.items():
        detail.append(render_card(sym, p, out / f"rolloff_{tag}_{sym}.png"))
        detail.append(render_levels(sym, p, out / f"rolloff_{tag}_{sym}_levels.png"))
    (out / f"rolloff_{tag}.json").write_text(json.dumps(paths, indent=1), encoding="utf-8")
    print("pngs:", [str(p) for p in pngs])
    sent = False
    if not args.no_push and settings is not None:
        from trading_intel.posts.deliver import send

        sent = send("rolloff_card", text, pngs, settings=settings)
        print("discord_sent=", sent)
    return {
        "found": True,
        "paths": paths,
        "pngs": pngs,
        "detail": detail,
        "text": text,
        "sent": sent,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--as-of")
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--fixture")
    ap.add_argument("--out")
    run(ap.parse_args())
    return 0


if __name__ == "__main__":
    sys.exit(main())
