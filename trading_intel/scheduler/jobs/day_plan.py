# ruff: noqa: E501, N806, N812
"""day_plan - our SPX day plan beside Doc's, inside the 0DTE card + a 12:00 / 14:00 text post. v4, 2026-12-17.

Mithil 12/17: plan in the 0DTE card (morning card on the new OI, the 09:45 card on OI + volume), a plan-text post on
Telegram at 12:00 and 14:00, our levels drawn the way Doc draws his + our data, our if / then from the exposure,
Doc's side by side, no grading. Maths and wording: trading_intel/synthesis/day_plan.py.

    (no DSM step for the cards: odte_card_report --live and the daily brief call attach())
    bash scripts/nas/run_job.sh day_plan --update                  # DSM "TI plan update" 12:00, repeat 2 h, last 14:00
    python -m trading_intel.scheduler.jobs.day_plan --show [--day 2026-12-17 --at 12:00]   # print, no Telegram

Data (all from the database): the morning SPX / SPY / QQQ book (oi_chain_eod, ts = day 00:00, convex_am else
cvx_full) before the minute chain starts; after it, the latest stored minute chain (greeks_chain source convex_min,
OI + volume, the vendor's buy / sell split and greeks); the house flip (sd_levels via greeks/house_levels.py);
yesterday's ES auction + VWAP and the overnight range (auction/profile on bars_15m, futures -> SPX by the basis);
Doc's letter (research_notes __DOC__). Rows: newsletter_scenarios sources OUR_PLAN / DOC_PLAN (migration 0112):
one 'meta' row, one 'level' row per role, one 'if' row per scenario - rewritten on every build. Telegram mute key
day_plan. Descriptor only (rule 4).
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from datetime import date, datetime, time, timedelta
from typing import Any

import structlog

from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
SYMS = ("SPX", "SPY", "QQQ")
STEP = {"SPX": 5.0, "SPY": 1.0, "QQQ": 1.0}
BOOKS = ("convex_am", "cvx_full")
LIVE_FROM = time(9, 35)


# ---------------------------------------------------------------- loaders
def morning_legs(session: Any, day: date, now: datetime) -> dict[str, dict]:  # noqa: ANN401
    """Today's 0DTE legs per symbol from the morning book, greeks re-done with defs D4 on one at-the-money IV taken
    from the straddle (the vendor's pre-open IV column is unreliable - 11/14 finding). OI only: no volume yet."""
    from sqlalchemy import select

    from trading_intel.greeks import defs as D
    from trading_intel.memory.models import OiChainEod as O
    from trading_intel.synthesis import day_plan as dp

    out: dict[str, dict] = {}
    for sym in SYMS:
        for src in BOOKS:
            q = select(O.strike, O.cp, O.oi, O.bid_price, O.ask_price).where(
                O.symbol == sym, O.source == src, O.ts == datetime.combine(day, time(0)), O.expiry == day)
            legs = [{"strike": float(k), "cp": cp, "oi": float(oi or 0), "bid": b, "ask": a}
                    for k, cp, oi, b, a in session.execute(q).all()]
            if any((x["ask"] or 0) > 0 for x in legs):
                break
        else:
            continue
        S = dp.parity_spot(legs)
        if not S:
            continue
        st_ = dp.straddle_mid(legs, S)
        T = D.years_to_settlement(day, now)
        if not st_ or not T:
            continue
        iv = st_ / (0.8 * S * math.sqrt(T))
        import numpy as np

        K = np.array([x["strike"] for x in legs])
        g = D.greeks(S, K, T, np.full(len(K), iv), S, 0.0, [x["cp"] for x in legs])
        for i, x in enumerate(legs):
            x["gamma"], x["vanna"] = float(np.nan_to_num(g["gamma"][i])), float(np.nan_to_num(g["vanna"][i]))
        out[sym] = {"spot": S, "straddle": st_, "step": STEP[sym], "legs": legs, "source": src, "iv": iv}
    return out


def live_legs(session: Any, day: date, at: datetime) -> dict[str, dict]:  # noqa: ANN401
    """Latest stored minute chain at or before ``at`` per symbol (>= 60 rows of today's expiry): OI + volume,
    buy / sell split, the vendor's per-contract gamma and vanna (match our own within 0.3 IV pts in session)."""
    from sqlalchemy import text

    from trading_intel.synthesis import day_plan as dp

    out: dict[str, dict] = {}
    for sym in SYMS:
        ts = session.execute(text(
            "SELECT ts FROM greeks_chain WHERE symbol = :s AND source = 'convex_min' AND expiry = :d AND ts <= :a "
            "AND ts >= :o GROUP BY ts HAVING count(*) >= 60 ORDER BY ts DESC LIMIT 1"),
            {"s": sym, "d": day, "a": at, "o": datetime.combine(day, time(9, 30))}).scalar()
        if ts is None:
            continue
        rows = session.execute(text(
            "SELECT strike, cp, oi, volume, vol_buy, vol_sell, gamma, vanna, bid, ask, spot FROM greeks_chain "
            "WHERE symbol = :s AND source = 'convex_min' AND expiry = :d AND ts = :t"), {"s": sym, "d": day, "t": ts}).all()
        legs = [{"strike": float(k), "cp": cp, "oi": oi or 0, "volume": v or 0, "vol_buy": vb or 0, "vol_sell": vs or 0,
                 "gamma": g or 0, "vanna": va or 0, "bid": b, "ask": a} for k, cp, oi, v, vb, vs, g, va, b, a, _ in rows]
        S = next((float(r[10]) for r in rows if r[10]), None) or dp.parity_spot(legs)
        if not S:
            continue
        out[sym] = {"spot": S, "straddle": dp.straddle_mid(legs, S), "step": STEP[sym], "legs": legs,
                    "source": f"minute chain {ts:%H:%M}"}
    return out


def auction_inputs(session: Any, day: date, now: datetime) -> dict[str, Any]:  # noqa: ANN401
    """Yesterday's ES cash-session value area + VWAP (yesterday's basis) and the overnight range since yesterday's
    close (today's basis), all in SPX points."""
    from trading_intel.auction import context as cx

    es = [b for b in cx.load_futures(session, "ES", now - timedelta(days=10))[0] if b["ts"] + timedelta(minutes=15) <= now]
    spx = cx.load_bars(session, "SPX", now - timedelta(days=10))
    return auction_from_bars(es, spx, day)


def auction_from_bars(es: list[dict], spx: list[dict], day: date) -> dict[str, Any]:
    from trading_intel.auction import profile as pf
    from trading_intel.scheduler.jobs.auction_read import basis_of

    rows = [r for r in pf.daily_rows(es, pf.SPECS["ES"]) if r["day"] < day.isoformat()] if es else []
    if not rows:
        return {}
    pr = rows[-1]
    pday = date.fromisoformat(pr["day"])
    rth = pf.split_sessions(es).get(pday, {}).get("rth") or []
    num = sum((b["high"] + b["low"] + b["close"]) / 3 * (b.get("volume") or 0) for b in rth)
    den = sum(b.get("volume") or 0 for b in rth)
    bp = basis_of(es, spx, pr["day"]) or 0.0
    on = [b for b in es if b["ts"] >= datetime.combine(pday, time(16))]
    spx_close = next((float(b["close"]) for b in reversed(spx) if b["ts"].date() == pday), None)
    out: dict[str, Any] = {"prior": {k: float(pr[k]) - bp for k in ("vah", "val", "poc") if pr.get(k) is not None},
                           "vwap": num / den - bp if den else None, "prior_close": spx_close, "es_basis": bp}
    if on:
        out["overnight"] = {"high": max(b["high"] for b in on) - bp, "low": min(b["low"] for b in on) - bp}
    return out


def doc_letter(session: Any, day: date) -> str:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import ResearchNote

    n = session.execute(select(ResearchNote.note_md).where(ResearchNote.symbol == "__DOC__",
                                                           ResearchNote.as_of == day)).scalar()
    return n or ""


# ---------------------------------------------------------------- build / store / read back
def make(session: Any, day: date, at: datetime, card: dict | None = None) -> dict[str, Any]:  # noqa: ANN401
    """Our plan at ``at``: the morning book before 09:35, the minute chain after. Rails come from the morning (the
    first build of the day), as Doc keeps his AM rails all day."""
    from trading_intel.greeks.house_levels import house_levels_at
    from trading_intel.synthesis import day_plan as dp

    live = at.time() >= LIVE_FROM
    books = live_legs(session, day, at) if live else {}
    basis = "OI + today's volume"
    if "SPX" not in books:
        books, basis, live = morning_legs(session, day, at), "the morning OI (no volume yet)", False
    if "SPX" not in books:
        return {"found": False, "why": "no SPX book for today yet"}
    spx = books["SPX"]
    card = card or {}
    strad = spx.get("straddle") or card.get("straddle")
    if not strad:
        return {"found": False, "why": "no straddle quote"}
    hl = house_levels_at(session, "SPX", at) if live else None
    prev = read_back(session, day, dp.OURS)
    ai = auction_inputs(session, day, at)
    inputs = {"straddle": strad, "one_sigma": card.get("one_sigma") or 1.25 * strad,
              "regime": None if live else (card.get("regime") or {}).get("key"),
              "flip0": (hl or {}).get("flip_0dte") if live else card.get("switch_0dte"),
              "flip_all": (hl or {}).get("flip") if live else card.get("board_switch"),
              "when": at.strftime("%H:%M"), "basis": basis, "rails_from": spx["spot"], **ai}
    plan = dp.build(spx, {s: books[s] for s in ("SPY", "QQQ") if s in books}, inputs)
    if prev and prev.get("rails") and live:       # keep the morning rails all day
        for k in ("rails", "rails15", "half", "overnight"):
            if prev.get(k):
                plan[k] = prev[k]
    plan["source"] = spx.get("source")
    return plan


def store(session: Any, day: date, plan: dict, doc: dict | None) -> None:  # noqa: ANN401
    from sqlalchemy import delete

    from trading_intel.memory.models import NewsletterScenario as S
    from trading_intel.synthesis import day_plan as dp

    def pair(v: Any) -> str:  # noqa: ANN401
        return f"{v[0]}/{v[1]}" if v else "-"

    rows: list[dict] = [{"kind": "meta", "role": plan.get("regime") or "", "level": plan.get("spot"),
                         "level_hi": plan.get("straddle"), "trigger": (plan.get("lean") or "")[:256],
                         "consequence": f"built {plan.get('when')} on {plan.get('basis')} ({plan.get('source')})"[:256],
                         "labels": f"rails {pair(plan.get('rails'))}; rails15 {pair(plan.get('rails15'))}; "
                                   f"half {pair(plan.get('half'))}; overnight {pair(plan.get('overnight'))}"}]
    for role, x in (plan.get("roles") or {}).items():
        ag = " ".join(f"{s}:{a['k']}:{int(a['ok'])}" for s, a in (x.get("agree") or {}).items())
        rows.append({"kind": "level", "role": role, "level": x["lo"], "level_hi": x["hi"],
                     "trigger": f"{dp.ROLE_NAME.get(role, role)} {x['lo']:,.0f}" + (f"-{x['hi']:,.0f}" if x["hi"] != x["lo"] else ""),
                     "labels": f"{x.get('why', '')} | {ag} | {x.get('tape', '')}"[:200]})
    for sc in plan.get("scenarios") or []:
        rows.append({"kind": "if", "trigger": sc["if"][:256], "consequence": (sc.get("then") or "")[:256],
                     "direction": {"g": "bullish", "r": "bearish"}.get(sc["c"], "neutral")})
    session.execute(delete(S).where(S.source == dp.OURS, S.as_of == day))
    for i, r in enumerate(rows):
        session.add(S(source=dp.OURS, as_of=day, idx=i, **r))
    if doc and doc.get("found"):
        drows: list[dict] = [{"kind": "meta", "trigger": (doc.get("lean") or "")[:256],
                              "labels": f"rails {pair(doc.get('rails'))}; rails15 {pair(doc.get('rails15'))}; "
                                        f"half {pair(doc.get('half'))}; overnight {pair(doc.get('overnight'))}"}]
        drows += [{"kind": "level", "role": lv.get("role") or "", "level": lv["lo"], "level_hi": lv["hi"],
                   "trigger": lv["text"][:256], "labels": lv["text"][:200]} for lv in doc.get("levels") or []]
        drows += [{"kind": "if", "trigger": sc["if"][:256]} for sc in doc.get("scenarios") or []]
        session.execute(delete(S).where(S.source == dp.DOC, S.as_of == day))
        for i, r in enumerate(drows):
            session.add(S(source=dp.DOC, as_of=day, idx=i, **r))
    session.commit()


def read_back(session: Any, day: date, source: str) -> dict[str, Any] | None:  # noqa: ANN401
    """The last stored build of the day as a plan dict (roles, regime, rails) - for 'what changed' and the rails."""
    from sqlalchemy import select

    from trading_intel.memory.models import NewsletterScenario as S

    rows = list(session.execute(select(S).where(S.source == source, S.as_of == day).order_by(S.idx)).scalars())
    if not rows:
        return None
    meta = next((r for r in rows if r.kind == "meta"), None)
    out: dict[str, Any] = {"regime": (meta.role or None) if meta else None, "lean": meta.trigger if meta else None,
                           "roles": {r.role: {"lo": r.level, "hi": r.level_hi} for r in rows
                                     if r.kind == "level" and r.role and r.level is not None}}
    for key, val in re.findall(r"(rails15|rails|half|overnight) ([\d/]+)", (meta.labels or "") if meta else ""):
        a = val.split("/")
        if len(a) == 2 and all(a):
            out[key] = [int(a[0]), int(a[1])]
    return out


def attach(session: Any, card: dict, live: bool) -> dict[str, Any]:  # noqa: ANN401
    """Called by the 0DTE card (odte_card_report, daily brief): build + store our plan and Doc's, return both for
    the card's 'Today's plan' section. Never raises - the card goes out without the plan if anything fails."""
    from trading_intel.synthesis import day_plan as dp

    try:
        now = eastern_now().replace(tzinfo=None, second=0, microsecond=0)
        day = now.date() if card.get("front_is_today", True) else date.fromisoformat(str(card.get("session")))
        plan = make(session, day, now if live else min(now, datetime.combine(day, time(9, 29))), card)
        doc = dp.parse_doc(doc_letter(session, day))
        if plan.get("found"):
            store(session, day, plan, doc)
        return {"ours": plan, "doc": doc}
    except Exception as exc:
        session.rollback()
        log.warning("day_plan.attach_failed", error=str(exc)[:200])
        return {"ours": {"found": False, "why": str(exc)[:120]}, "doc": {}}


def draw(plan: dict, doc: dict | None, prev: dict | None, day: date, png: str | None = None) -> list[Any]:
    """The plan as the two house cards (2026-12-21); the plain one-picture card when no browser can draw them.
    ``png`` = a file path: the cards are written next to it as <name>_1.png and <name>_2.png."""
    import tempfile
    from pathlib import Path

    from trading_intel.report_pages import day_plan_pages as cards
    from trading_intel.report_pages.fear_kit import shoot
    from trading_intel.synthesis import day_plan as dp

    changed = dp.changes(prev, plan)
    out = Path(png).parent if png else Path(tempfile.mkdtemp())
    try:
        pages = cards.pages(plan, doc, changed, day)
        if png:
            pages = [(f"{Path(png).stem}_{i}", h) for i, (_, h) in enumerate(pages, 1)]
        pics, notes = shoot(pages, out)
        if notes:
            log.info("day_plan.cards", notes="; ".join(notes)[:200])
        if len(pics) == len(pages):
            return pics
    except Exception as exc:
        log.warning("day_plan.cards_failed", error=str(exc)[:200])
    from trading_intel.report_pages import day_plan_card as plain

    return [plain.render(plan, doc, Path(png) if png else out / f"spx_plan_{(plan.get('when') or 'now').replace(':', '')}.png", changed)]


def post_discord(plan: dict, doc: dict | None, prev: dict | None, png: str | None = None, day: date | None = None) -> bool:
    """Draw the plan and post the pictures only, no text (post ``day_plan_card``; Mithil 12/21 "only this image
    card, no text"). Never raises, never logs the URL (rule 2)."""
    from trading_intel.posts.deliver import send

    try:
        return send("day_plan_card", "", draw(plan, doc, prev, day or eastern_now().date(), png))
    except Exception as exc:
        log.warning("day_plan.discord_failed", error=type(exc).__name__)
        return False


def update(session: Any, at: datetime, send: bool = True, keep: bool = True, discord: bool = False,  # noqa: ANN401
           png: str | None = None) -> str:
    """The 12:00 / 14:00 post: rebuild on the minute chain, say what changed since the last build, store, send
    (Telegram text, and the two cards to Discord when ``discord``; ``png`` = also write the card there, no post)."""
    from trading_intel.synthesis import day_plan as dp

    day = at.date()
    prev = read_back(session, day, dp.OURS)
    plan = make(session, day, at)
    if not plan.get("found"):
        log.warning("day_plan.no_plan", why=plan.get("why"))
        return ""
    doc = dp.parse_doc(doc_letter(session, day))
    msg = dp.telegram_text(plan, doc, prev)
    if keep:
        store(session, day, plan, doc)
    if discord or png:                             # card 1 = the two-bar SPX map (12/21); fails -> the older card 1
        try:
            from trading_intel.market import price_map

            plan["map"] = price_map.load(session, day, at, plan)
            if plan["map"]["gaps"]:
                log.warning("day_plan.map_gaps", gaps=", ".join(plan["map"]["gaps"]))
        except Exception as exc:
            session.rollback()
            log.warning("day_plan.map_failed", error=str(exc)[:200])
    if send:
        from trading_intel.clients.telegram import TelegramClient
        from trading_intel.config import get_settings

        print("telegram=", TelegramClient(get_settings(), "day_plan").send_message(msg))
    if discord:
        print("discord=", post_discord(plan, doc, prev, png, day))
    elif png:
        print("png=", *draw(plan, doc, prev, day, png))
    return msg


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.timeutils import is_trading_session

    ap = argparse.ArgumentParser(prog="day_plan")
    ap.add_argument("--update", action="store_true", help="12:00 / 14:00: rebuild, store, Telegram text")
    ap.add_argument("--show", action="store_true", help="print the plan text, no Telegram, no Discord")
    ap.add_argument("--no-discord", action="store_true", help="with --update: Telegram only")
    ap.add_argument("--png", help="also write the card picture to this path (with --show: no post)")
    ap.add_argument("--day")
    ap.add_argument("--at", help="HH:MM (with --day)")
    a = ap.parse_args(argv)
    now = eastern_now().replace(tzinfo=None, second=0, microsecond=0)
    at = datetime.combine(date.fromisoformat(a.day), time.fromisoformat(a.at)) if a.day and a.at else now
    if a.update and not a.day and not is_trading_session(now.date()):
        print("day_plan: no session today")
        return 0
    with make_session_factory(get_settings())() as s:
        print(update(s, at, send=a.update and not a.show, keep=a.update,
                     discord=a.update and not a.show and not a.no_discord, png=a.png))
        if a.update and not (a.show or a.no_discord or a.day) and at.time() < LIVE_FROM:
            from trading_intel.scheduler.jobs import vol_rolloff  # 2026-12-20: the morning run only

            print("vol_rolloff=", vol_rolloff.post(s, at.date()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
