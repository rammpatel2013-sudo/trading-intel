"""turn_watch - created 2026-12-24. Every top and bottom sign in one read, each evening (table: market/turn_checks.py).

Mithil 12/24: "I want this table ... questions and answers ... fix the data problem". Runs inside the evening safety_page
(after the VIX, breadth and bottom watch jobs), so no NAS task was added.

  1. asks for today's VIX family once more when it is empty (vix_snapshot.ensure)
  2. reads equity_bars, vix_data, breadth_snapshots and the bottom watch row; nothing from a vendor page
  3. saves one signals row TURN_WATCH, shown on the Safety tab (card + full table + questions)
  4. posts to Discord (post "turn_watch") only when a tested sign newly fires, a big-day hold starts / holds / fails, the
     bottom watch or the spike-fade trade has a step, or the Lowry turn / 700 breadth signal completes. It replaces the
     separate posts bottom_watch, vol_fade, lowry, breadth_thrust and breadth_washout, and carries their words and cards.
  5. the post opens with a detail card for each sign that fired, then the whole table

    python -m trading_intel.scheduler.jobs.turn_watch [--date 2026-12-23] [--no-discord] [--post-status]
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path
from tempfile import mkdtemp
from typing import Any

import pandas as pd
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.market import turn_checks as tc
from trading_intel.strategies import turn_watch as tw
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
STEPS = {"watch": "started watching", "wait": "still falling, wait", "buy": "bounce confirmed", "cut": "failed, fear is back",
         "done": "20 sessions are up", "expire": "timed out"}


def spx_bars(session: Session, upto: date) -> pd.DataFrame:
    """S&P high / low / close per session from equity_bars, oldest first."""
    from trading_intel.memory.models_equity import EquityBar as E

    q = select(E.date, E.high, E.low, E.close).where(E.symbol == "SPX", E.date <= upto, E.close.is_not(None)).order_by(E.date)
    df = pd.DataFrame([r for r in session.execute(q).all() if is_trading_session(r[0])], columns=["day", "high", "low", "close"])
    df = df.set_index("day").astype(float)
    df["high"], df["low"] = df["high"].fillna(df["close"]), df["low"].fillna(df["close"])
    return df


def _next_session(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_session(d):
        d += timedelta(days=1)
    return d


def load(session: Session, upto: date) -> tc.Data:
    from trading_intel.market import lowry
    from trading_intel.memory.models import BreadthSnapshot as B
    from trading_intel.memory.models import Signal, VixData
    from trading_intel.memory.models_equity import EquityBar as E
    from trading_intel.scheduler.jobs import exchange_breadth as xb

    px = spx_bars(session, upto)
    if px.empty:
        return tc.Data(px)
    for sym, col in (("RSP", "rsp"), ("QQEW", "qqew")):
        rows = session.execute(select(E.date, E.close).where(E.symbol == sym, E.date <= upto, E.close.is_not(None))).all()
        px[col] = pd.Series({d: float(c) for d, c in rows}, dtype=float).reindex(px.index)
    v = session.execute(select(VixData.date, VixData.vix, VixData.vvix, VixData.vix9d, VixData.vix3m).where(VixData.date <= upto)).all()
    vx = pd.DataFrame(v, columns=["day", "vix", "vvix", "vix9d", "vix3m"]).set_index("day").astype(float)
    px = px.join(vx)
    ln = xb.thrust_line(session, upto, 400)
    lo = xb.lowry_days(session, upto, 300)
    m = session.execute(select(B.ts, B.up4, B.down4).where(B.source == "nyse_nasdaq", B.ts <= upto, B.up4.is_not(None),
                                                         B.down4.is_not(None)).order_by(B.ts)).all()
    m = [r for r in m if is_trading_session(r[0])]
    last = px.index[-1]
    bw = session.execute(select(Signal.payload).where(Signal.signal_type == "BOTTOM_WATCH", Signal.symbol == "SPX")
                         .order_by(Signal.ts.desc()).limit(30)).scalars().all()
    bw = [p for p in bw if p and (p.get("day") or "") <= last.isoformat()]
    return tc.Data(
        px=px, adv5=pd.Series({x["day"]: float(x["avg"]) for x in ln}, dtype=float),
        washouts=[x["day"] for x in ln if x["washout"]],
        panics=[x["day"] for x in lowry.events(lo) if x["kind"] == "PANIC"],
        up4=pd.Series({r[0]: float(r[1]) for r in m}, dtype=float), down4=pd.Series({r[0]: float(r[2]) for r in m}, dtype=float),
        bottom_watch=bw[0] if bw else None, week_end=_next_session(last).isocalendar()[:2] != last.isocalendar()[:2])


def side_news(session: Session, d: tc.Data, settings: Any = None) -> list[tuple[str, str]]:  # noqa: ANN401
    """Steps the replaced posts used to send that are not a line of the table: the bottom watch trade, the spike-fade
    trade, the Lowry turn and the 700 breadth signal. (key, words) with everything those posts said."""
    from trading_intel.market import breadth_thrust, lowry
    from trading_intel.posts import deliver
    from trading_intel.scheduler.jobs import exchange_breadth as xb
    from trading_intel.scheduler.jobs import vol_fade as vj
    from trading_intel.strategies import bottom_watch as bw

    out, day = [], d.px.index[-1]
    b = d.bottom_watch or {}
    if b.get("day") == day.isoformat() and b.get("event"):
        out.append(("b_fixed", f"**SPX bottom watch, {STEPS.get(b['event'], b['event'])}**\n{bw.discord_text(b)}"))
    v = d.px[["vix", "vix9d", "vvix"]].dropna(subset=["vix"])
    if len(v) and v.index[-1] == day:
        st = vj.strategy.evaluate([(x, float(r.vix), None if pd.isna(r.vix9d) else float(r.vix9d), None if pd.isna(r.vvix) else float(r.vvix))
                          for x, r in v.iterrows()])[-1]
        for ev in ("FIRE", "FEAR_RETURNS", "LAST_DAY", "EXIT"):
            if ev in st.events:
                out.append((f"fade_{ev.lower()}", deliver.to_markdown(
                    vj.format_event(ev, st, _fade_result(st, day, settings) if ev == "EXIT" else None))))
    lo = xb.lowry_days(session, day)
    e = lowry.on(lo, day)
    if e:
        out.append(("lowry_turn" if e["kind"] == "TURN" else "b_breadth", lowry.text(e, lo[-1])))
    t = xb.thrust_line(session, day)
    if t and t[-1]["day"] == day and t[-1]["trigger"]:
        out.append(("thrust", breadth_thrust.text(breadth_thrust.read(t, 90))))
    return out


def _fade_result(st: Any, day: date, settings: Any) -> str | None:  # noqa: ANN401
    """How the closed spike-fade trade did; None when the prices are not there."""
    from trading_intel.scheduler.jobs import vol_fade as vj

    done = [t for t in st.trades if t["left"] == 0]
    if not done or settings is None:
        return None
    try:
        from trading_intel.clients.fmp_prices import fmp_price_source

        return vj.trade_result(fmp_price_source(settings), done[-1]["d"], day)
    except Exception as exc:  # noqa: BLE001 - the post goes out without the result
        log.warning("turn_watch.fade_result_failed", error=str(exc)[:120])
        return None


def pictures(session: Session, d: tc.Data, p: dict[str, Any], keys: list[str], out: Path) -> list[Path]:
    """One detail card per sign that fired, then the whole table. The bottom watch, 700 and washout cards are the old ones."""
    from trading_intel.market import breadth_thrust as bt
    from trading_intel.report_pages import breadth_thrust_card as bc
    from trading_intel.report_pages import fear_kit
    from trading_intel.report_pages import turn_watch_card as card
    from trading_intel.scheduler.jobs import exchange_breadth as xb

    pages: list[tuple[str, str]] = []
    old: list[Path] = []
    for key in dict.fromkeys(keys):
        try:
            if key == "b_fixed" and d.bottom_watch:
                from trading_intel.report_pages.bottom_watch_card import write_cards

                old = write_cards(d.bottom_watch, out)[1]
                continue
            ln = xb.thrust_line(session, d.px.index[-1]) if key in ("thrust", "b_breadth") else []
            if key == "thrust":
                html = bc.card(bt.read(ln, 90))
            elif key == "b_breadth" and ln and ln[-1]["washout"]:
                html = bc.card_low(bt.read(ln, 90))
            else:
                html = card.detail(key, p, d)
            if html:
                pages.append((f"turn_{key}", html))
        except Exception as exc:  # noqa: BLE001 - one bad card never stops the post
            log.warning("turn_watch.card_failed", key=key, error=str(exc)[:160])
    pngs, notes = fear_kit.shoot([*pages, ("turn_watch", card.card(p))], out)
    if notes:
        log.info("turn_watch.pictures", notes=notes)
    return [*old, *pngs]


def read(session: Session, upto: date, settings: Any = None) -> tuple[dict[str, Any], list[tuple[str, str]], tc.Data] | None:  # noqa: ANN401
    d = load(session, upto)
    if len(d.px) < 260:
        return None
    p = tc.evaluate(d)
    own, more = tc.news(p), side_news(session, d, settings)
    said = {k for k, _ in more} | ({"b_curve"} if any(k == "fade_fire" for k, _ in more) else set())   # one event, said once
    return p, [x for x in own if x[0] not in said] + more, d


def run(session: Session, settings: Any = None, *, upto: date | None = None, discord: bool = True,  # noqa: ANN401
        post_status: bool = False) -> dict[str, Any] | None:
    from trading_intel.scheduler.jobs import vix_snapshot

    now = eastern_now()
    today = upto or now.date()
    if upto is None and settings is not None and is_trading_session(today) and now.hour >= 16:
        vix_snapshot.ensure(session, settings, today)
    got = read(session, today, settings)
    if got is None:
        log.warning("turn_watch.no_closes", upto=today.isoformat())
        return None
    p, items, d = got
    keys, why = [k for k, _ in items], [w for _, w in items]
    first = tw.last_before(session, p["day"]) is None
    p["news"] = why
    row = tw.save(session, p)
    fresh = p["day"] == today.isoformat()               # an older close is never posted as news
    if first or post_status:
        why = why or ["First read of the merged table, with a detail card for each sign that is on. From now on this posts only "
                      "when something changes, with the card of the sign that fired."]
        keys = keys or [r["key"] for r in p["checks"] if r["on"] and r["side"] == p["side"] and tc.BY_KEY[r["key"]].alerts]
    if discord and why and (fresh or first or post_status) and (post_status or not (row.payload or {}).get("posted")):
        from trading_intel.posts import deliver

        pngs = pictures(session, d, p, keys, Path(mkdtemp()))
        if deliver.send("turn_watch", tc.text(p, why), pngs, settings=settings):
            tw.mark_posted(session, row)
    log.info("turn_watch.done", day=p["day"], side=p["side"], on=[r["key"] for r in p["checks"] if r["on"]],
             no_data=p["no_data"], news=len(why))
    return p


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", help="last session to read (YYYY-MM-DD)")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--post-status", action="store_true", help="post even when nothing changed")
    a = ap.parse_args(argv)
    st = get_settings()
    with make_session_factory(st)() as s:
        p = run(s, st, upto=date.fromisoformat(a.date) if a.date else None, discord=not a.no_discord, post_status=a.post_status)
    if p is None:
        return 1
    print("turn_watch", p["day"], "|", tc.headline(p), "| no data:", ", ".join(p["no_data"]) or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
