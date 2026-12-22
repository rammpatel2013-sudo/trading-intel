"""next_day_call - created 2026-12-15. Evening call for the next SPX and NDX cash session + the grade of the last one.

Order each night (chained on DSM "TI desk brief" 19:00, after vix_snapshot 16:xx and squeezemetrics 18:xx):
  1. grade: every stored NEXT_DAY_CALL with no NEXT_DAY_GRADE yet is scored against the cash session it was made for
     (bars_15m SPX / NDX, 09:30-16:00) -> signals row NEXT_DAY_GRADE (payload = the grade + call id).
  2. make: features from the DB (equity_bars view desk_bars, vix_data, squeezemetrics_daily, Cboe SKEW), today's
     ES / NQ auction rows + tells (bars_15m) and the auction levels (same code as get_auction_read) -> one
     NEXT_DAY_CALL signals row per symbol (payload = the call), page scripts/cvxmap/data/next_day.html
     (:8899/next_day.html, phone-first, readable with scripts off) and Telegram (unless muted "next_day_call").
Maths in trading_intel/strategies/next_day_call.py. No new table: the signals table is the owner (one row per call).
    python -m trading_intel.scheduler.jobs.next_day_call [--no-telegram] [--grade-only] [--date 2026-12-15]
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog

from trading_intel.strategies import next_day_call as nd
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
DATA = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"
MARKET = {"SPX": "ES", "NDX": "NQ"}
IV_KEY = {"SPX": "vix", "NDX": "vxn"}


# ---------------------------------------------------------------- DB reads
def history(session: Any, sym: str, upto: date, skew: dict | None = None) -> list[dict]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import SqueezeMetricsDaily as SQ
    from trading_intel.memory.models import VixData as V
    from trading_intel.memory.models_desk import DeskBar as B

    since = upto - timedelta(days=560)
    bars = {d: (h, lo, c) for d, h, lo, c in session.execute(
        select(B.date, B.high, B.low, B.close).where(B.symbol == sym, B.date >= since, B.date <= upto)).all()
        if c is not None}
    from trading_intel.timeutils import is_trading_session, session_close

    for k in range(12):  # equity_bars can lag a few sessions for index rows: fill them from the 15-minute cash bars
        d = upto - timedelta(days=k)
        if d in bars or not is_trading_session(d):
            continue
        t = cash_bars(session, sym, d)
        if len(t) >= (10 if session_close(d) < time(16) else 20):  # 2026-12-20: half days have 14 bars
            bars[d] = (max(b["high"] for b in t), min(b["low"] for b in t), t[-1]["close"])
    vix = {r.date: r for r in session.execute(select(V).where(V.date >= since, V.date <= upto)).scalars()}
    gex = dict(session.execute(select(SQ.date, SQ.gex).where(SQ.date >= since, SQ.date <= upto)).all())
    out, last_g = [], None
    for d in sorted(bars):
        v = vix.get(d)
        if v is None or v.vix is None:
            continue
        g = gex.get(d, last_g)
        last_g = g
        h, lo, c = bars[d]
        out.append({"date": d.isoformat(), "high": h, "low": lo, "close": c, "vix": v.vix, "vix9d": v.vix9d,
                    "vix3m": v.vix3m, "vxn": v.vxn, "gex": g, "skew": (skew or {}).get(d)})
    return out


def cash_bars(session: Any, sym: str, day: date) -> list[dict]:  # noqa: ANN401
    from trading_intel.auction import context as cx

    bars = cx.load_bars(session, sym, datetime.combine(day, time(9, 30)))
    return [b for b in bars if b["ts"].date() == day and time(9, 30) <= b["ts"].time() < time(16)]


def auction_today(session: Any, mkt: str, day: date) -> tuple[list[dict], dict | None]:  # noqa: ANN401
    """Today's tells + day row for ES / NQ from the 15-minute bars (same functions as the auction page)."""
    from trading_intel.auction import context as cx
    from trading_intel.auction import profile as pf
    from trading_intel.auction import structure as st

    spec = pf.SPECS[mkt]
    bars, _ = cx.load_futures(session, mkt, datetime.combine(day - timedelta(days=45), time(0)))
    rows = [r for r in pf.daily_rows(bars, spec) if r["day"] <= day.isoformat()]
    if not rows or rows[-1]["day"] != day.isoformat():
        return [], None
    rth = [b for b in bars if b["ts"].date() == day and time(9, 30) <= b["ts"].time() < time(16)]
    return st.tells(rows, rth, spec.row), rows[-1]


def stored(session: Any, kind: str) -> list[Any]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import Signal

    return list(session.execute(select(Signal).where(Signal.signal_type == kind).order_by(Signal.ts)).scalars())


# ---------------------------------------------------------------- steps
def grade_open(session: Any, today: date, dry: bool = False) -> list[dict]:  # noqa: ANN401
    from trading_intel.memory.models import Signal

    done = {(g.payload or {}).get("call_id") for g in stored(session, nd.SIGNAL_GRADE)}
    out = []
    for c in stored(session, nd.SIGNAL_CALL):
        p = c.payload or {}
        if c.id in done or not p.get("for_day"):
            continue
        day = date.fromisoformat(p["for_day"])
        if day > today:
            continue
        g = nd.grade(p, cash_bars(session, c.symbol, day))
        if g is None:
            continue
        g.update({"call_id": c.id, "day": day.isoformat()})
        if not dry:
            session.add(Signal(ts=datetime.combine(day, time(16)), symbol=c.symbol, signal_type=nd.SIGNAL_GRADE,
                               payload=g, confidence=None))
        out.append({"symbol": c.symbol, **g})
    if not dry:
        session.commit()
    return out


def next_session(day: date) -> date:
    from trading_intel.timeutils import is_trading_session as is_trading_day

    d = day + timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def make(session: Any, day: date, auction: dict | None = None, dry: bool = False) -> dict:  # noqa: ANN401
    from trading_intel.clients.cboe import CboeClient
    from trading_intel.memory.models import Signal

    if auction is None:
        from trading_intel.mcp.auction_tools import auction_read

        try:
            auction = auction_read(session, None).get("markets") or {}
        except Exception as exc:  # noqa: BLE001 - levels missing never blocks the size read
            log.warning("next_day_call.auction_failed", error=str(exc)[:160])
            auction = {}
    try:
        skew = dict(CboeClient().index_history("SKEW"))
    except Exception:  # noqa: BLE001
        skew = {}
    nxt = next_session(day)
    calls = {}
    for sym, mkt in MARKET.items():
        f = nd.features(history(session, sym, day, skew), IV_KEY[sym])
        if f is None or f["date"] != day.isoformat():
            calls[sym] = {"symbol": sym, "error": f"no complete inputs for {day}"}
            continue
        tells, row = auction_today(session, mkt, day)
        c = nd.make_call(sym, f, auction.get(mkt), tells, row)
        c["for_day"] = nxt.isoformat()
        c["made_at"] = eastern_now().isoformat(timespec="minutes")
        if not dry:
            session.add(Signal(ts=datetime.combine(day, time(19)), symbol=sym, signal_type=nd.SIGNAL_CALL,
                               payload=json.loads(json.dumps(c, default=str)), confidence=None))
        calls[sym] = c
    if not dry:
        session.commit()
    grades = {s: [g.payload for g in stored(session, nd.SIGNAL_GRADE) if g.symbol == s] for s in MARKET}
    return {"day": day.isoformat(), "for_day": nxt.isoformat(), "calls": calls,
            "tally": {s: nd.tally(g) for s, g in grades.items()}, "last_grade": {s: (g[-1] if g else None)
                                                                                for s, g in grades.items()}}


# ---------------------------------------------------------------- page (phone first, no scripts needed)
CSS = """body{margin:0;background:#0d1117;color:#f0f3f6;font:18px/1.45 -apple-system,Segoe UI,Roboto,sans-serif}
.w{max-width:720px;margin:0 auto;padding:12px}h1{font-size:24px;margin:6px 0 2px}h2{font-size:21px;margin:18px 0 6px}
.c{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:12px 14px;margin:10px 0}
.big{font-size:26px;font-weight:700}.g{color:#3fb950}.r{color:#ff7b72}.y{color:#e3b341}.b{color:#79c0ff}
.row{display:flex;justify-content:space-between;gap:10px;padding:6px 0;border-bottom:1px solid #30363d}
.row:last-child{border-bottom:0}.k{color:#c9d1d9}.v{font-weight:700;text-align:right}
.note{color:#c9d1d9;font-size:16px}ul{margin:4px 0 0 18px;padding:0}li{margin:4px 0}"""


def _e(x: Any) -> str:  # noqa: ANN401
    return html.escape(str(x))


def _f(x: Any, nd_: int = 0) -> str:  # noqa: ANN401
    if x is None:
        return "-"
    return f"{x:,.{nd_}f}" if isinstance(x, (int, float)) else str(x)


def _row(k: str, v: str, cls: str = "") -> str:
    return f'<div class="row"><span class="k">{k}</span><span class="v {cls}">{v}</span></div>'


def card(c: dict) -> str:
    if c.get("error"):
        return f'<div class="c"><b>{_e(c["symbol"])}</b>: {_e(c["error"])}</div>'
    lv, d = c.get("levels") or {}, c["direction"]
    col = "g" if c["bring"] == "Show up ready" else "y" if c["size"] == "Large" else "b"
    dcol = "g" if d["lean"] == "up" else "r" if d["lean"] == "down" else "y"
    rng = (f'{_f(lv["line"][0])}-{_f(lv["line"][1])}' if lv.get("line") else "-")
    cap = (f'{_f(lv["cap"][0])}-{_f(lv["cap"][1])}' if lv.get("cap") else "-")
    flips = lv.get("flips") or {}
    fl = " / ".join(_f(v) for v in flips.values() if v) or "-"
    votes = "".join(f'<li>{_e(v["name"])}: next {v["horizon"]} {v["dir"]} {v["hit"]}% of {v["n"]} times</li>'
                    for v in d["votes"])
    quiet = ", ".join(f'{_e(q["name"])} ({q["hit"]}%)' for q in d["no_edge_tells"])
    out = [f'<div class="c"><div class="big {col}">{_e(c["symbol"])}: {_e(c["bring"])}</div>',
           f'<div class="note">{_e(c["bring_line"])}</div>',
           _row("Size read", f'{_e(c["size"])}', col),
           _row("Expected day range", f'about {_f(c["range_pts"])} pts ({c["range_pct"]}%)'),
           _row("Close inside (1 sigma)", f'{_f(c["range_lo"])} - {_f(c["range_hi"])}'),
           _row("Trend-day odds", f'{c["trend_odds"]}% (normal ~15%)', "g" if c["gex_neg"] else ""),
           _row("Dealer gamma at close", "short (amplify)" if c["gex_neg"] else "long (damp)",
                "r" if c["gex_neg"] else "g"),
           _row("Direction", f'{_e(d["lean"])} - {_e(d["status"])}', dcol),
           _row("Base rate up day", f'{d["base_up"]}%'), "</div>"]
    out += ['<div class="c"><b>Levels (cash)</b>',
            _row("Sell zone / cap", cap, "r"), _row("The line (must hold)", rng, "g"),
            _row("Pivot", _f(lv.get("pivot"))), _row("Gamma flips", fl),
            _row("Call wall / put wall", f'{_f(lv.get("call_wall"))} / {_f(lv.get("put_wall"))}'), "</div>"]
    sc = c.get("scenarios") or []
    if sc:
        out.append('<div class="c"><b>If / then</b><ul>' + "".join(
            f'<li><b>{_e(s.get("title"))}</b>: if {_e(s.get("if"))} then {_e(s.get("then"))}</li>' for s in sc) +
            "</ul></div>")
    out.append('<div class="c"><b>Why the direction says what it says</b><ul>' +
               (votes or "<li>No rule with a next-day edge fired.</li>") +
               (f'<li>Regime ladder: {_e(d["ladder"])} - {_e(d["ladder_note"])}</li>'
                if d["ladder_note"] != "counted above" else "") +
               (f"<li>Fired but no edge on 2 years of data: {quiet}</li>" if quiet else "") + "</ul></div>")
    return "".join(out)


def score_block(res: dict) -> str:
    out = ['<h2>Scorecard (last 20 calls)</h2><div class="c">']
    for s, t in res["tally"].items():
        if not t.get("n"):
            out.append(_row(s, "no graded calls yet"))
            continue
        out.append(_row(f"{s} size right", f'{t["size_right"]} of {t["size_n"]}'))
        out.append(_row(f"{s} direction right", f'{t["dir_right"]} of {t["dir_n"]}' if t["dir_n"] else "no calls"))
        out.append(_row(f"{s} trend days on high-odds nights", f'{t["trend_hi_days"]} of {t["trend_hi_n"]}'))
        out.append(_row(f"{s} closed inside 1 sigma", f'{t["inside_1sigma"]} of {t["n"]}'))
    for s, g in (res.get("last_grade") or {}).items():
        if g:
            ok = {True: "right", False: "wrong", None: "-"}
            out.append(f'<div class="note">{s} {g["day"]}: moved {g["move"]:+,.0f}, range {g["range_pct"]}% '
                       f'({g["range_vs_expected"]}x expected), size {ok[g["size_right"]]}, direction '
                       f'{ok[g["dir_right"]]}, trend day {"yes" if g["trend_day"] else "no"}.</div>')
    out.append("</div>")
    return "".join(out)


def page(res: dict) -> str:
    d = date.fromisoformat(res["for_day"])
    body = "".join(card(c) for c in res["calls"].values())
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>Next day {d:%a %d %b}</title><style>{CSS}</style>'
            f'</head><body><div class="w"><h1>Next day: {d:%a %d %b %Y}</h1>'
            f'<div class="note">Made after the {res["day"]} close. Size and trend odds are tested; direction only '
            f'counts when a rule with an edge fires. Paper only.</div>{body}{score_block(res)}'
            '<h2>How to read it</h2><div class="c note"><ul>'
            "<li><b>Size read</b>: Large / Normal / Quiet day. Right about 3 in 4 times on 2023-26, better than "
            "just reading VIX.</li><li><b>Trend-day odds</b>: chance the day runs one way after the first hour. "
            "When dealers are short gamma at the close it is about 2.5x the normal 1 in 6.</li>"
            "<li><b>Direction</b>: our daily data does not pick direction better than the up-day base rate, so "
            "most nights it says none. A hint shows only when a rule with an edge on our data fired.</li>"
            "<li><b>The line</b>: break it with two 30-minute closes below and the drop has room; hold it and a "
            "drop is a pullback.</li></ul></div></div></body></html>")


def save(res: dict, out_dir: Path | None = None) -> Path:
    d = Path(out_dir or os.environ.get("DASH_DIR") or DATA)
    d.mkdir(parents=True, exist_ok=True)
    p = d / "next_day.html"
    tmp = p.with_suffix(".html.tmp")
    tmp.write_text(page(res), encoding="utf-8")
    os.replace(tmp, p)
    (d / "next_day.json").write_text(json.dumps(res, default=str, indent=1), encoding="utf-8")
    return p


def bank_bars(session: Any, settings: Any) -> None:  # noqa: ANN401
    """2026-12-21: today's SPX / NDX / ES / NQ 15-minute bars first. They were only stored at 19:06 by day_loop, after
    this job (19:01), and the daily index bar comes the next day - so no evening run ever had today's session."""
    try:
        from trading_intel.clients.cvforge import CVForgeClient
        from trading_intel.scheduler.jobs import futures_bars

        futures_bars.bank(session, CVForgeClient(settings, timeout=60.0), days=3)
    except Exception as exc:  # noqa: BLE001 - the call is still made from what is stored
        session.rollback()
        log.warning("next_day_call.bars_failed", error=str(exc)[:160])


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="next_day_call")
    ap.add_argument("--date", help="the close to build from (default: today ET)")
    ap.add_argument("--grade-only", action="store_true")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--dry", action="store_true", help="write nothing to the DB (page + json still written)")
    a = ap.parse_args(argv)
    st = get_settings()
    day = date.fromisoformat(a.date) if a.date else eastern_now().date()
    with make_session_factory(st)() as s:
        if not a.dry:
            bank_bars(s, st)
        for g in grade_open(s, day, dry=a.dry):
            print("graded", g["symbol"], g["day"], "size_right", g["size_right"], "dir_right", g["dir_right"])
        if a.grade_only:
            return 0
        res = make(s, day, dry=a.dry)
    path = save(res)
    for sym, c in res["calls"].items():
        print(sym, "|", c.get("bring") or c.get("error"), "|", c.get("size"), "| trend odds", c.get("trend_odds"),
              "| dir", (c.get("direction") or {}).get("lean"))
    if not a.no_telegram:
        from trading_intel.clients.telegram import TelegramClient, is_muted

        tg = TelegramClient(st)
        if tg.enabled and not is_muted("next_day_call"):
            cap = "\n".join(f'{k}: {c.get("bring")} - {c.get("size")} range ~{c.get("range_pts")} pts, '
                            f'trend odds {c.get("trend_odds")}%, direction {(c.get("direction") or {}).get("lean")}'
                            for k, c in res["calls"].items() if not c.get("error"))
            tg.send_document(path, caption=f"Next day {res['for_day']}\n{cap}"[:1000])
    return 0 if any(not c.get("error") for c in res["calls"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
