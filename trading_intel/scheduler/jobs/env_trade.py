"""env_trade - created 2026-12-16 (Mithil 11:12 "Build"). Environment card at the open + real-price paper trades.

  --card   (chained on DSM "TI 0DTE card live" 09:45): today's environment from the DB only - SqueezeMetrics GEX at the
           last close, the 0DTE gamma at spot / flip / expected move from sd_levels (minute rows), VIX9D/VIX, the size
           read from last night's NEXT_DAY_CALL - -> branch (SKIP / WAIT / SELL_PREMIUM / DIRECTIONAL) + checklist.
           Page scripts/cvxmap/data/env_trade.html; Telegram (mute key env_trade).
  --paper  (chained on DSM "TI desk brief" 19:00, after next_day_call): replays the day on REAL 0DTE quotes
           (greeks_chain source convex_min, buy at ask / sell at bid, $1.20 per contract per side) for EVERY trade type,
           tagged with the day's branch, so the scorecard shows whether the environment filter helps:
             credit put + call spread, short strike 1 expected move out, 25 wide, entries 09:45 and 10:30,
               exit A = hold to the close, exit B = 50% of credit or loss of 2x credit (checked every 5 min);
             R1: first 15-min close below the first-hour low (10:30-14:00) -> buy the 25-wide put spread with the
               long strike half an expected move below, target +3x debit, else out 15:45 (risk = debit). The
               up break gets the mirror call spread, scored as shadow (it lost in both test years).
             MAP rules (same 1:3 debit spread, first crossing 10:00-14:00 on sd_levels 5-min marks): M1 / M2 gamma
               zero line broken down / up, M7 / M8 vanna zero broken down / up, M3 / M4 the 10:00 put / call wall
               (D7, from the stored chain) broken. 12/01-12/15 real quotes: M1 7 trades +$3,465, M2 7 +$1,695,
               M3 5 +$2,290, M4 3 -$1,330 (shadow), wall-hold fades lost.
           One signals row ENV_TRADE_PAPER per trade. Alerts stay OFF until a branch passes env_trade.PASS_RULE and
           Mithil says yes.
    python -m trading_intel.scheduler.jobs.env_trade --card | --paper [--date 2026-12-15] [--no-telegram] [--dry]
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

from trading_intel.strategies import env_trade as et
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
DATA = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"


# ---------------------------------------------------------------- DB reads
def _sql(session: Any, q: str, **kw: Any) -> list:  # noqa: ANN401
    from sqlalchemy import text

    return list(session.execute(text(q), kw).all())


def gex_prior(session: Any, day: date) -> float | None:  # noqa: ANN401
    r = _sql(session, "select gex from squeezemetrics_daily where date < :d order by date desc limit 1", d=day)
    return float(r[0][0]) if r and r[0][0] is not None else None


def front_ratio(session: Any, day: date) -> float | None:  # noqa: ANN401
    r = _sql(session, "select vix, vix9d from vix_data where date < :d and vix is not null order by date desc limit 1",
             d=day)
    return float(r[0][1]) / float(r[0][0]) if r and r[0][1] and r[0][0] else None


def size_read(session: Any, day: date) -> str | None:  # noqa: ANN401
    r = _sql(session, "select payload from signals where signal_type = 'NEXT_DAY_CALL' and symbol = 'SPX' "
                      "order by ts desc limit 5")
    for (p,) in r:
        p = p if isinstance(p, dict) else json.loads(p)
        if p.get("for_day") == day.isoformat():
            return p.get("size")
    return None


def levels_at(session: Any, day: date, hhmm: str) -> dict | None:  # noqa: ANN401
    r = _sql(session, "select spot, gamma_flip, gex_at_spot_bn, em, iv_h, ts from sd_levels where symbol = 'SPX' "
                      "and book = '0dte' and ts >= :a and ts < :b order by ts limit 1",
             a=datetime.combine(day, time.fromisoformat(hhmm)),
             b=datetime.combine(day, time.fromisoformat(hhmm)) + timedelta(minutes=5))
    if not r:
        return None
    s, f, g, em, iv, ts = r[0]
    return {"spot": s, "flip": f, "gamma_at_spot": g, "em": em, "iv": iv, "ts": ts}


def quotes(session: Any, day: date, strikes: set[float]) -> dict:  # noqa: ANN401
    """{(hh:mm): {(strike, cp): (bid, ask), "_spot": spot}} every minute ending :x0 / :x5 for the 0DTE expiry."""
    if not strikes:
        return {}
    rows = _sql(session, "select ts::time, strike, cp, bid, ask, spot from greeks_chain where symbol = 'SPX' "
                         "and source = 'convex_min' and ts::date = :d and expiry = :d and strike = any(:ks) "
                         "and extract(minute from ts)::int % 5 = 0", d=day, ks=sorted(strikes))
    out: dict = {}
    for t, k, cp, bid, ask, spot in rows:
        m = out.setdefault(t.strftime("%H:%M"), {})
        m[(float(k), cp)] = (bid, ask)
        m["_spot"] = spot
    return out


def cash_bars(session: Any, day: date) -> list[dict]:  # noqa: ANN401
    rows = _sql(session, "select ts, open, high, low, close from bars_15m where symbol = 'SPX' and source = 'fmp' "
                         "and ts >= :a and ts < :b order by ts",
                a=datetime.combine(day, time(9, 30)), b=datetime.combine(day, time(16)))
    return [{"ts": t + timedelta(minutes=15), "open": o, "high": h, "low": lo, "close": c} for t, o, h, lo, c in rows]


def spot_at(session: Any, day: date, hhmm: str) -> float | None:  # noqa: ANN401
    r = _sql(session, "select spot from greeks_chain where symbol = 'SPX' and source = 'convex_min' and ts >= :a "
                      "and ts < :b and spot is not null limit 1",
             a=datetime.combine(day, time.fromisoformat(hhmm)),
             b=datetime.combine(day, time.fromisoformat(hhmm)) + timedelta(minutes=2))
    return float(r[0][0]) if r else None


def straddle_em(session: Any, day: date, hhmm: str, spot: float | None) -> float | None:  # noqa: ANN401
    """Remaining 1-sigma move from the REAL at-the-money 0DTE straddle: 1.25 x (call mid + put mid)."""
    if not spot:
        return None
    k = et.strike(spot)
    q = quotes(session, day, {k}).get(hhmm, {})
    c, p = q.get((k, "C")), q.get((k, "P"))
    if not c or not p or None in (*c, *p):
        return None
    return round(1.25 * ((c[0] + c[1]) / 2 + (p[0] + p[1]) / 2), 1)


# ---------------------------------------------------------------- MAP triggers (Mithil 12/16 11:47 "goal is to use MAP")
MAP_RULES = {"M1": ("gamma zero line broken down", False), "M2": ("gamma zero line broken up", True),
             "M3": ("10:00 put wall broken", False), "M4": ("10:00 call wall broken", True),
             "M7": ("vanna zero broken down", False), "M8": ("vanna zero broken up", True)}


def walls_at(session: Any, day: date, hhmm: str = "10:00") -> dict:  # noqa: ANN401
    """D7 walls (house definition, OI + today's volume) of the 0DTE chain at ``hhmm`` from the stored minute chain."""
    from trading_intel.greeks import defs as D

    rows = _sql(session, "select strike, cp, oi, volume, gamma, spot from greeks_chain where symbol = 'SPX' "
                         "and source = 'convex_min' and expiry = :d and ts >= :a and ts < :b",
                d=day, a=datetime.combine(day, time.fromisoformat(hhmm)),
                b=datetime.combine(day, time.fromisoformat(hhmm)) + timedelta(minutes=1))
    if not rows:
        return {}
    spot = next((float(r[5]) for r in rows if r[5]), None)
    w = D.walls([float(r[0]) for r in rows], [r[1] for r in rows], [r[2] or 0 for r in rows],
                [r[3] or 0 for r in rows], [r[4] or 0 for r in rows], spot, basis="oiv")      # 0DTE = live volume counts
    return w.get("official") or {}


def map_triggers(session: Any, day: date) -> list[tuple[str, str, bool, float]]:  # noqa: ANN401
    """First crossing per rule, 10:00-14:00, on the 5-minute marks of sd_levels (0DTE book, the house engine's own
    minute rows): gamma zero line (M1 / M2), vanna zero (M7 / M8), the 10:00 put / call wall (M3 / M4)."""
    rows = _sql(session, "select ts, spot, gamma_flip, vanna_zero from sd_levels where symbol = 'SPX' and book = '0dte' "
                         "and ts >= :a and ts <= :b and extract(minute from ts)::int % 5 = 0 order by ts",
                a=datetime.combine(day, time(9, 55)), b=datetime.combine(day, time(14)))
    w = walls_at(session, day)
    out, seen, prev = [], set(), None
    for ts, s, f, v in rows:
        if s is None:
            continue
        if prev is not None:
            ps, pf, pv = prev
            hits = []
            if pf and f:
                hits += [("M1", ps >= pf and s < f), ("M2", ps <= pf and s > f)]
            if pv and v:
                hits += [("M7", ps >= pv and s < v), ("M8", ps <= pv and s > v)]
            if w.get("put_wall"):
                hits.append(("M3", ps >= w["put_wall"] and s < w["put_wall"]))
            if w.get("call_wall"):
                hits.append(("M4", ps <= w["call_wall"] and s > w["call_wall"]))
            for code, hit in hits:
                if hit and code not in seen:
                    seen.add(code)
                    out.append((code, ts.strftime("%H:%M"), MAP_RULES[code][1], float(s)))
        prev = (float(s), f, v)
    return out


# ---------------------------------------------------------------- environment
def env_for(session: Any, day: date, hhmm: str = "09:45") -> dict:  # noqa: ANN401
    lv = levels_at(session, day, hhmm) or {}
    spot = lv.get("spot") or spot_at(session, day, hhmm)
    em = straddle_em(session, day, hhmm, spot)
    e = et.environment(day, gex_prior(session, day), lv.get("gamma_at_spot"), spot or 0.0, lv.get("flip"), em or 0.0,
                       size_read(session, day), front_ratio(session, day))
    e.update({"day": day.isoformat(), "at": hhmm, "spot": spot, "flip": lv.get("flip"), "em": em,
              "gamma_at_spot": lv.get("gamma_at_spot")})
    return e


# ---------------------------------------------------------------- paper trades on real quotes
def _walk(legs: list, q: dict, start: str, close: float, tgt: float | None, stop: float | None,
          exit_fn: Any = None, flat_by: str | None = None) -> dict | None:  # noqa: ANN401
    """Open at ``start`` on real quotes, then check every 5 minutes. Points are per 1 lot (+ = profit)."""
    if start not in q:
        return None
    open_cash = et.fill(legs, q[start], opening=True)
    if open_cash is None:
        return None
    for t in sorted(k for k in q if k > start):
        close_cash = et.fill(legs, q[t], opening=False)
        if close_cash is None:
            continue
        pnl = open_cash + close_cash
        why = None
        if tgt is not None and pnl >= tgt:
            why = "target"
        elif stop is not None and pnl <= -stop:
            why = "stop"
        elif exit_fn is not None and exit_fn(t, q[t].get("_spot")):
            why = "level"
        elif flat_by is not None and t >= flat_by:
            why = "time"
        if why:
            return {"entry_cash": round(open_cash, 2), "pnl_pts": round(pnl, 2), "exit": why, "exit_at": t,
                    "usd": et.dollars(pnl, len(legs), 2)}
    pnl = open_cash + et.settle(legs, close)
    return {"entry_cash": round(open_cash, 2), "pnl_pts": round(pnl, 2), "exit": "settled", "exit_at": "16:00",
            "usd": et.dollars(pnl, len(legs), 1)}


def paper_day(session: Any, day: date) -> list[dict]:  # noqa: ANN401
    e = env_for(session, day)
    bars = cash_bars(session, day)
    if len(bars) < 20:
        return []
    close = bars[-1]["close"]
    plans = []
    for hhmm in ("09:45", "10:30"):
        lv = levels_at(session, day, hhmm) or {}
        s = lv.get("spot") or spot_at(session, day, hhmm)
        em = straddle_em(session, day, hhmm, s)
        if not s or not em:
            continue
        for side in ("put", "call"):
            plans.append(("credit " + side, hhmm, et.credit_legs(s, em, side)))
    br = et.first_break(bars)
    if br:
        t = br["ts"]
        hhmm = f"{t.hour:02d}:{t.minute - t.minute % 5:02d}"
        bem = straddle_em(session, day, hhmm, br["spot"]) or 0.0
        # R1 = the down break (the one with a 2-year edge); the up break is the mirror, scored as shadow
        plans.append(("R1 put break" if not br["up"] else "mirror call break", hhmm,
                      et.debit_legs(br["spot"], br["up"], bem)))
    cw = (walls_at(session, day) or {}).get("call_wall")
    for code, hhmm, up, s in map_triggers(session, day):
        mem = straddle_em(session, day, hhmm, s) or 0.0
        if mem:
            plans.append((code + " " + MAP_RULES[code][0], hhmm, et.debit_legs(s, up, mem)))
        if code == "M2" and cw:      # rule B: zero line broken up -> 20-wide call fly at the 10:00 call wall
            plans.append(("M2F zero line broken up -> call fly at the call wall", hhmm, et.fly_legs(cw, s)))
    q = quotes(session, day, {k for _, _, legs in plans for k, _, _ in legs})
    out = []
    for name, hhmm, legs in plans:
        if name.startswith("credit"):
            oc = et.fill(legs, q.get(hhmm, {}), opening=True)
            if oc is None or oc <= 0:
                continue
            for variant, tgt, stop in (("hold", None, None), ("50pct_2x", 0.5 * oc, 2 * oc)):
                r = _walk(legs, q, hhmm, close, tgt, stop)
                if r:
                    out.append({"trade": name, "variant": variant, "entry": hhmm, "legs": legs, **r})
        else:
            od = et.fill(legs, q.get(hhmm, {}), opening=True)
            if od is None or od >= 0:
                continue
            r = _walk(legs, q, hhmm, close, et.R1_TARGET * -od, None, flat_by="15:45")
            if r:
                out.append({"trade": name, "variant": "3x_target", "entry": hhmm, "legs": legs, **r})
    for o in out:
        o.update({"day": day.isoformat(), "branch": e["branch"], "version": et.VERSION})
    return out


def save_paper(session: Any, trades: list[dict], day: date) -> None:  # noqa: ANN401
    from trading_intel.memory.models import Signal

    old = _sql(session, "select id from signals where signal_type = :t and ts::date = :d", t=et.SIGNAL, d=day)
    if old:
        from sqlalchemy import text

        session.execute(text("delete from signals where signal_type = :t and ts::date = :d"), {"t": et.SIGNAL, "d": day})
    for t in trades:
        session.add(Signal(ts=datetime.combine(day, time(16)), symbol="SPX", signal_type=et.SIGNAL,
                           payload=json.loads(json.dumps(t, default=str)), confidence=None))
    session.commit()


def all_paper(session: Any) -> list[dict]:  # noqa: ANN401
    rows = _sql(session, "select payload from signals where signal_type = :t order by ts", t=et.SIGNAL)
    return [p if isinstance(p, dict) else json.loads(p) for (p,) in rows]


def score(trades: list[dict]) -> list[dict]:
    """Rows of (trade type + exit, branch) with n / win / avg / total, and a 'shadow' flag when the trade type is not
    the one the branch allows (credit on DIRECTIONAL days, debit on SELL_PREMIUM days)."""
    groups: dict = {}
    for t in trades:
        kind = (t["trade"].split(" ")[0] + " " + t["variant"]) if t["trade"].startswith("credit") else \
            t["trade"].split(" ")[0]          # R1 / mirror / M1..M8
        groups.setdefault((kind, t["branch"]), []).append(t["usd"])
    out = []
    for (kind, b), v in sorted(groups.items()):
        allowed = (kind.startswith("credit") and b == "SELL_PREMIUM") or (kind in et.RULES_ON and b != "SKIP")
        out.append({"kind": kind, "branch": b, "allowed": allowed, "n": len(v),
                    "win": round(100 * sum(x > 0 for x in v) / len(v)), "avg": round(sum(v) / len(v)),
                    "total": round(sum(v)), "passes": allowed and len(v) >= et.PASS_RULE["min_n"] and sum(v) > 0})
    return out


# ---------------------------------------------------------------- page (phone first, readable with scripts off)
CSS = """body{margin:0;background:#0d1117;color:#f0f3f6;font:18px/1.45 -apple-system,Segoe UI,Roboto,sans-serif}
.w{max-width:720px;margin:0 auto;padding:12px}h1{font-size:24px;margin:6px 0}h2{font-size:21px;margin:18px 0 6px}
.c{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:12px 14px;margin:10px 0}
.big{font-size:26px;font-weight:700}.g{color:#3fb950}.r{color:#ff7b72}.y{color:#e3b341}.b{color:#79c0ff}
.row{display:flex;justify-content:space-between;gap:10px;padding:6px 0;border-bottom:1px solid #30363d}
.row:last-child{border-bottom:0}.v{font-weight:700;text-align:right}.note{color:#c9d1d9;font-size:16px}"""
COL = {"SELL_PREMIUM": "g", "DIRECTIONAL": "r", "WAIT": "y", "SKIP": "y"}
PLAIN = {"SELL_PREMIUM": "Sell premium", "DIRECTIONAL": "Directional only", "WAIT": "Wait", "SKIP": "Skip today"}
KIND = {"credit hold": "Credit spread, held to the close", "credit 50pct_2x": "Credit spread, 50% target / 2x stop",
        "R1": "R1: put spread on a break below the first-hour low (risk 1 to make 3)",
        "mirror": "Mirror: call spread on a break above the first-hour high",
        "M1": "M1: gamma zero line broken down -> put spread", "M2": "M2: gamma zero line broken up -> call spread",
        "M3": "M3: 10:00 put wall broken -> put spread", "M4": "M4: 10:00 call wall broken -> call spread",
        "M7": "M7: vanna zero broken down -> put spread", "M8": "M8: vanna zero broken up -> call spread",
        "M2F": "M2F: gamma zero line broken up -> 20-wide call fly at the call wall"}


def _usd(x: float) -> str:
    return ("+" if x > 0 else "-" if x < 0 else "") + f"${abs(x):,.0f}"


def _e(x: Any) -> str:  # noqa: ANN401
    return html.escape(str(x))


def page(env: dict | None, rows: list[dict], recent: list[dict]) -> str:
    out = [f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
           f'initial-scale=1"><title>0DTE environment</title><style>{CSS}</style></head><body><div class="w">']
    if env:
        out.append(f'<h1>0DTE environment {_e(env["day"])} {_e(env["at"])}</h1><div class="c">'
                   f'<div class="big {COL[env["branch"]]}">{PLAIN[env["branch"]]}</div>'
                   f'<div class="note">{_e(env["why"])}</div>')
        for c in env["checks"]:
            mark = "✓" if c["ok"] else "✗" if c["ok"] is False else "?"
            cls = "g" if c["ok"] else "r" if c["ok"] is False else "y"
            out.append(f'<div class="row"><span>{_e(c["name"])}<br><span class="note">{_e(c["text"])}</span></span>'
                       f'<span class="v {cls}">{mark}</span></div>')
        out.append(f'<div class="note">Checks agree: {env["agree"]} of {env["of"]}. Paper only - alerts switch on '
                   'when a branch passes on real prices.</div></div>')
    out.append('<h2>Real-price paper score</h2><div class="c">')
    if not rows:
        out.append('<div class="note">No paper trades yet.</div>')
    for r in rows:
        cls = "g" if r["avg"] > 0 else "r"
        tag = "allowed" if r["allowed"] else "shadow"
        out.append(f'<div class="row"><span>{_e(KIND.get(r["kind"], r["kind"]))}<br><span class="note">'
                   f'{PLAIN[r["branch"]]} days - {tag}</span></span><span class="v {cls}">{r["n"]} trade'
                   f'{"" if r["n"] == 1 else "s"}<br>{r["win"]}% win, avg {_usd(r["avg"])}</span></div>')
    out.append('</div><div class="c note">"Shadow" = the trade the branch would NOT allow, scored anyway so we can see '
               'whether the filter helps. A branch earns alerts after 30+ real-price trades, a positive average after '
               'costs, 3 positive weeks in a row, and your yes.</div>')
    if recent:
        out.append('<h2>Last trades</h2><div class="c">')
        for t in recent[-8:][::-1]:
            cls = "g" if t["usd"] > 0 else "r"
            out.append(f'<div class="row"><span>{_e(t["day"])} {_e(t["trade"])} {_e(t["entry"])}<br><span class="note">'
                       f'{_e(t["variant"])}, exit {_e(t["exit"])} {_e(t["exit_at"])}</span></span>'
                       f'<span class="v {cls}">{_usd(t["usd"])}</span></div>')
        out.append("</div>")
    out.append("</div></body></html>")
    return "".join(out)


def save(html_text: str, out_dir: Path | None = None) -> Path:
    d = Path(out_dir or os.environ.get("DASH_DIR") or DATA)
    d.mkdir(parents=True, exist_ok=True)
    p = d / "env_trade.html"
    tmp = p.with_suffix(".html.tmp")
    tmp.write_text(html_text, encoding="utf-8")
    os.replace(tmp, p)
    return p


def card_text(e: dict) -> str:
    lines = [f"0DTE environment {e['day']} {e['at']}: {PLAIN[e['branch']]}", e["why"]]
    for c in e["checks"]:
        lines.append(("✓ " if c["ok"] else "✗ " if c["ok"] is False else "? ") + c["name"] + " - " + c["text"])
    lines.append("Paper only until a branch passes on real prices.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="env_trade")
    ap.add_argument("--card", action="store_true")
    ap.add_argument("--paper", action="store_true")
    ap.add_argument("--date")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--backfill-from", help="paper-trade every session from this date to --date / today, then exit")
    a = ap.parse_args(argv)
    st = get_settings()
    day = date.fromisoformat(a.date) if a.date else eastern_now().date()
    from trading_intel.timeutils import is_trading_session

    if a.backfill_from:
        d = date.fromisoformat(a.backfill_from)
        with make_session_factory(st)() as s:
            while d <= day:
                if is_trading_session(d):
                    trades = paper_day(s, d)
                    print(d, len(trades), "trades", round(sum(t["usd"] for t in trades)))
                    if not a.dry:
                        save_paper(s, trades, d)
                d += timedelta(days=1)
            hist = all_paper(s)
        print(save(page(None, score(hist), hist)))
        return 0
    if not is_trading_session(day):
        print("not a trading session", day)
        return 0
    with make_session_factory(st)() as s:
        env = None
        if a.card:
            env = env_for(s, day, "09:45")
            print(card_text(env))
        if a.paper:
            trades = paper_day(s, day)
            for t in trades:
                print(t["trade"], t["variant"], t["entry"], t["exit"], t["usd"])
            if not a.dry:
                save_paper(s, trades, day)
            env = env or env_for(s, day)
        hist = all_paper(s) if not a.dry else []
    path = save(page(env, score(hist), hist))
    print(path)
    if a.card and not a.no_telegram and env:
        from trading_intel.clients.telegram import TelegramClient, is_muted

        tg = TelegramClient(st)
        if tg.enabled and not is_muted("env_trade"):
            tg.send_message(html.escape(card_text(env)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
