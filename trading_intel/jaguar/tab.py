"""Build ``jaguar.json`` for the cockpit Jaguar tab (computed on read from jaguar_trades + oi_chain_eod + equity_bars).

Nothing here is stored back (hard rule 8: no copies): current option price, grade and stock moves are recomputed each
run. Option price now = latest end-of-day mid from oi_chain_eod, else Black-Scholes from its stored IV (``estimated``).
Descriptive only (FlashAlpha rule 4).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.jaguar.grade import expiry_value, grade, level_status, pct, sentence, summary
from trading_intel.jaguar.extract import first_sentences
from trading_intel.jaguar.parse import parse_callouts
from trading_intel.jaguar.trade_parse import live_date
from trading_intel.jaguar.trade_store import _leg_price
from trading_intel.letters.clean import snippet


def _bars(session: Session, symbol: str, asof: date, n: int = 30) -> list[tuple[date, float, float]]:
    rows = session.execute(
        text("select date, close, high from equity_bars where symbol=:s and date<=:d order by date desc limit :n"),
        {"s": symbol, "d": asof, "n": n},
    ).all()
    return [(r[0], float(r[1]), float(r[2] if r[2] is not None else r[1])) for r in rows]


def _option_now(session: Session, t: Any, asof: date, spot: float | None) -> tuple[float | None, str | None]:
    """Price now of the whole trade: stock = its close; an expired leg counts what it was worth on its own expiry day.
    For a trade he sold (``_credit``) this is what it costs to buy back."""
    legs = t.legs or []
    if t.kind == "stock":
        return spot, "day_close" if spot is not None else None
    if not legs or any(leg["cp"] not in ("C", "P") for leg in legs):
        return None, None
    total, srcs = 0.0, set()
    for leg in legs:
        end = date.fromisoformat(leg["expiry"])
        if end < asof:
            at = _bars(session, t.symbol, end, 1)
            v = expiry_value([leg], at[0][1] if at else None)
            px, src = (None, "") if v is None else (v, "expiry")
        else:
            got = _leg_price(session, t.symbol, leg, asof, spot)
            px, src = (None, "") if got is None else (got[0] * leg["qty"], got[1])
        if px is None:
            return None, None
        total += px
        srcs.add(src)
    src = "expiry" if srcs == {"expiry"} else "estimated" if "estimated" in srcs else "day_close"
    return (max(-total, 0.0) if t.kind.endswith("_credit") else total), src


def posts(session: Session, mails: list[dict[str, Any]], asof: date, live: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every stock he posted about in the JaguarLive emails, newest first, with what the stock did since."""
    out = []
    for m in reversed(mails):
        if m.get("kind") != "jaguarlive":
            continue
        day = live_date(m["subject"], datetime.fromtimestamp(m["ts"] / 1000, tz=ZoneInfo("America/New_York")).date())
        for c in parse_callouts(m["body"]):
            now, then = _bars(session, c.ticker, asof), _bars(session, c.ticker, day, 1)
            then_px = then[0][1] if then and then[0][0] == day else None
            now_px = (live.get(c.ticker) or {}).get("last") or (now[0][1] if now else None)
            out.append(
                {
                    "date": day.isoformat(), "symbol": c.ticker, "name": c.name,
                    "title": snippet(c.title or first_sentences(c.text, 1), 200),
                    "trade": snippet(c.idea, 260) if c.idea else None,
                    "flow": snippet(c.contracts[0], 260) if c.contracts else None, "premium": c.premium,
                    "stock_then": then_px, "stock_now": now_px, "since_pct": pct(now_px, then_px),
                    "d5_pct": pct(now[0][1], now[5][1]) if len(now) > 5 else None,
                }
            )  # fmt: skip
    return out


def build(session: Session, asof: date, mails: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    from trading_intel.memory.models import JaguarTrade

    out: list[dict[str, Any]] = []
    trades = session.query(JaguarTrade).order_by(JaguarTrade.trade_date.desc(), JaguarTrade.symbol).all()
    live: dict[str, dict[str, Any]] = {}
    try:  # Schwab live stock quotes (read-only); {} when the weekly login is missing -> end-of-day prices only
        from trading_intel.clients.schwab_quotes import get_quotes

        named = {c.ticker for m in mails or [] if m.get("kind") == "jaguarlive" for c in parse_callouts(m["body"])}
        live = get_quotes(sorted({t.symbol for t in trades} | named))
    except Exception:  # noqa: BLE001 - a quote miss must never break the tab
        live = {}
    for t in trades:
        bars = _bars(session, t.symbol, asof)
        stock_now = bars[0][1] if bars else None
        d1 = pct(bars[0][1], bars[1][1]) if len(bars) > 1 else None
        d5 = pct(bars[0][1], bars[5][1]) if len(bars) > 5 else None
        d21 = pct(bars[0][1], bars[21][1]) if len(bars) > 21 else None
        legs = t.legs or []
        expiry = max((date.fromisoformat(leg["expiry"]) for leg in legs if leg.get("expiry")), default=None)
        opt_now, opt_src = _option_now(session, t, asof, stock_now)
        credit = t.kind.endswith("_credit")
        g, pl = grade(
            status=t.status, entry=t.entry_price, now=opt_now, exit_=t.exit_price, expiry=expiry, asof=asof, credit=credit
        )
        high_since = max((b[2] for b in bars if b[0] >= t.trade_date), default=None)
        row = {
            "trade_date": t.trade_date.isoformat(), "symbol": t.symbol, "structure": t.structure, "kind": t.kind,
            "source_kind": t.source_kind, "contracts": t.contracts, "status": t.status,
            "entry_price": t.entry_price, "entry_price_source": t.entry_price_source,
            "option_now": opt_now, "option_now_source": opt_src, "option_pl_pct": pl,
            "option_pl_usd": ((opt_now - t.entry_price) * (-100 if credit else 100) * t.contracts) if (opt_now is not None and t.entry_price and t.contracts) else None,
            "exit_date": t.exit_date.isoformat() if t.exit_date else None, "exit_price": t.exit_price,
            "stock_entry": t.entry_stock_price, "stock_entry_source": t.entry_stock_source, "stock_now": stock_now,
            "stock_since_entry_pct": pct(stock_now, t.entry_stock_price),
            "stock_live": (live.get(t.symbol) or {}).get("last"), "stock_live_ts": (live.get(t.symbol) or {}).get("ts"),
            "stock_live_d1_pct": pct((live.get(t.symbol) or {}).get("last"), (live.get(t.symbol) or {}).get("close")),
            "stock_d1_pct": d1, "stock_d5_pct": d5, "stock_d21_pct": d21,
            "stated_level": t.stated_level, "level_status": level_status(t.stated_level, high_since, stock_now),
            "expiry": expiry.isoformat() if expiry else None, "grade": g, "thesis": t.thesis,
        }  # fmt: skip
        # open list or history: closed by him, or the last option leg expired before today
        expired = t.status != "closed" and expiry is not None and expiry < asof
        row["active"] = t.status != "closed" and not expired
        row["ended"] = row["exit_date"] if t.status == "closed" else expiry.isoformat() if expired else None
        row["ended_how"] = "closed" if t.status == "closed" else "expired" if expired else None
        row["sentence"] = sentence(row)
        out.append(row)
    result = {"asof": asof.isoformat(), "live": bool(live), "summary": summary(out), "trades": out}
    if mails:
        result["posts"] = posts(session, mails, asof, live)
    return result
