"""Build ``jaguar.json`` for the cockpit Jaguar tab (computed on read from jaguar_trades + oi_chain_eod + equity_bars).

Nothing here is stored back (hard rule 8: no copies): current option price, grade and stock moves are recomputed each
run. Option price now = latest end-of-day mid from oi_chain_eod, else Black-Scholes from its stored IV (``estimated``).
Descriptive only (FlashAlpha rule 4).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.jaguar.grade import expiry_value, grade, level_status, pct, sentence, summary
from trading_intel.jaguar.trade_store import _leg_price


def _bars(session: Session, symbol: str, asof: date, n: int = 30) -> list[tuple[date, float, float]]:
    rows = session.execute(
        text("select date, close, high from equity_bars where symbol=:s and date<=:d order by date desc limit :n"),
        {"s": symbol, "d": asof, "n": n},
    ).all()
    return [(r[0], float(r[1]), float(r[2] if r[2] is not None else r[1])) for r in rows]


def _option_now(session: Session, t: Any, asof: date, spot: float | None) -> tuple[float | None, str | None]:
    legs = t.legs or []
    if not legs or any(leg["cp"] not in ("C", "P") for leg in legs):
        return None, None
    parts = []
    for leg in legs:
        px = _leg_price(session, t.symbol, leg, asof, spot)
        if px is None:
            return None, None
        parts.append(px)
    src = "estimated" if any(p[1] == "estimated" for p in parts) else "day_close"
    return sum(p[0] * leg["qty"] for p, leg in zip(parts, legs, strict=True)), src


def build(session: Session, asof: date) -> dict[str, Any]:
    from trading_intel.memory.models import JaguarTrade

    out: list[dict[str, Any]] = []
    trades = session.query(JaguarTrade).order_by(JaguarTrade.trade_date.desc(), JaguarTrade.symbol).all()
    live: dict[str, dict[str, Any]] = {}
    try:  # Schwab live stock quotes (read-only); {} when the weekly login is missing -> end-of-day prices only
        from trading_intel.clients.schwab_quotes import get_quotes

        live = get_quotes(sorted({t.symbol for t in trades}))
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
        if expiry is not None and expiry < asof:  # finished: value at expiry from the stock close that day
            at = session.execute(
                text("select close from equity_bars where symbol=:s and date<=:d order by date desc limit 1"),
                {"s": t.symbol, "d": expiry},
            ).first()
            opt_now, opt_src = expiry_value(legs, float(at[0]) if at else None), "expiry"
        g, pl = grade(status=t.status, entry=t.entry_price, now=opt_now, exit_=t.exit_price, expiry=expiry, asof=asof)
        high_since = max((b[2] for b in bars if b[0] >= t.trade_date), default=None)
        row = {
            "trade_date": t.trade_date.isoformat(), "symbol": t.symbol, "structure": t.structure, "kind": t.kind,
            "source_kind": t.source_kind, "contracts": t.contracts, "status": t.status,
            "entry_price": t.entry_price, "entry_price_source": t.entry_price_source,
            "option_now": opt_now, "option_now_source": opt_src, "option_pl_pct": pl,
            "option_pl_usd": ((opt_now - t.entry_price) * 100 * t.contracts) if (opt_now is not None and t.entry_price and t.contracts) else None,
            "exit_date": t.exit_date.isoformat() if t.exit_date else None, "exit_price": t.exit_price,
            "stock_entry": t.entry_stock_price, "stock_entry_source": t.entry_stock_source, "stock_now": stock_now,
            "stock_since_entry_pct": pct(stock_now, t.entry_stock_price),
            "stock_live": (live.get(t.symbol) or {}).get("last"), "stock_live_ts": (live.get(t.symbol) or {}).get("ts"),
            "stock_live_d1_pct": pct((live.get(t.symbol) or {}).get("last"), (live.get(t.symbol) or {}).get("close")),
            "stock_d1_pct": d1, "stock_d5_pct": d5, "stock_d21_pct": d21,
            "stated_level": t.stated_level, "level_status": level_status(t.stated_level, high_since, stock_now),
            "expiry": expiry.isoformat() if expiry else None, "grade": g, "thesis": t.thesis,
        }  # fmt: skip
        row["sentence"] = sentence(row)
        out.append(row)
    return {"asof": asof.isoformat(), "live": bool(live), "summary": summary(out), "trades": out}
