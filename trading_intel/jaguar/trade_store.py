"""Log Jaguar trades from the saved letters into ``jaguar_trades`` (NAS, no LLM, no paid API).

Called from ``scheduler.jobs.letters_fetch`` after the letters are saved. Idempotent: upsert on
(trade_date, symbol, structure); a close line marks the matching open row closed. Missing prices are filled
(Mithil 2026-12-03): stock close from equity_bars; option price = that day's mid from oi_chain_eod, else
Black-Scholes from its stored IV (labelled ``day_close`` / ``estimated``), else left ``na``.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import structlog
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.greeks.black_scholes import bs_call_price, bs_put_price
from trading_intel.jaguar.trade_parse import parse_live, parse_mpt
from trading_intel.jaguar.trades import clean_trade
from trading_intel.memory.models import JaguarTrade
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)


def _stock_close(session: Session, symbol: str, day: date) -> float | None:
    r = session.execute(
        text("select close from equity_bars where symbol=:s and date<=:d order by date desc limit 1"),
        {"s": symbol, "d": day},
    ).first()
    return float(r[0]) if r and r[0] else None


def _leg_price(session: Session, symbol: str, leg: dict[str, Any], day: date, spot: float | None) -> tuple[float, str] | None:
    """(price per share, 'day_close' | 'estimated') for one leg on ``day``."""
    row = session.execute(
        text(
            "select bid_price, ask_price, iv from oi_chain_eod where symbol=:s and expiry=:e and strike=:k "
            "and cp=:cp and ts::date<=:d order by ts desc limit 1"
        ),
        {"s": symbol, "e": leg["expiry"], "k": leg["strike"], "cp": leg["cp"], "d": day},
    ).first()
    if not row:
        return None
    bid, ask, iv = row
    if bid and ask and bid > 0 and ask > 0:
        return (float(bid) + float(ask)) / 2.0, "day_close"
    if iv and spot:
        t = max((date.fromisoformat(leg["expiry"]) - day).days, 0.25) / 365.0
        fn = bs_call_price if leg["cp"] == "C" else bs_put_price
        px = float(fn(spot, np.array([leg["strike"]]), np.array([float(iv)]), np.array([t]))[0])
        return px, "estimated"
    return None


def fill_prices(session: Session, t: dict[str, Any]) -> dict[str, Any]:
    """Fill stock price at entry and (when not stated) the option price, per the 2026-12-03 rule."""
    day = date.fromisoformat(t["trade_date"])
    spot = _stock_close(session, t["symbol"], day)
    if spot is not None and t.get("entry_stock_price") is None:
        t["entry_stock_price"], t["entry_stock_source"] = spot, "day_close"
    if t.get("entry_price") is None and t.get("legs"):
        parts = [_leg_price(session, t["symbol"], leg, day, spot) for leg in t["legs"]]
        if parts and all(parts):
            t["entry_price"] = abs(sum(p[0] * leg["qty"] for p, leg in zip(parts, t["legs"], strict=True)))
            t["entry_price_source"] = "estimated" if any(p[1] == "estimated" for p in parts) else "day_close"
    return t


def _letter_date(raw: str) -> date | None:
    m = re.search(r"^Date:\s*(\d{4}-\d{2}-\d{2})\s*$", raw, re.M)
    return date.fromisoformat(m.group(1)) if m else None


def log_trades(session: Session, root: Path) -> dict[str, int]:
    """Scan every saved Jaguar letter under ``root`` and upsert the trades found."""
    if not root.is_dir():
        return {"files": 0, "opened": 0, "closed": 0}
    files = [f for d in root.iterdir() if d.is_dir() and "jaguaranalytics" in d.name for f in d.glob("*.md")]
    opened = closed = 0
    for f in sorted(files):
        try:
            raw = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        ld = _letter_date(raw)
        if ld is None:
            continue
        for p in parse_mpt(raw, ld) + parse_live(raw, ld):
            action = p.pop("action")
            try:
                if action == "close":
                    if _close_open(session, p):
                        closed += 1
                        continue
                    p["status"], p["exit_date"] = "closed", p["trade_date"]
                    p["exit_price"], p["exit_price_source"] = p.pop("entry_price"), "stated"
                    p["entry_price_source"], p["thesis"] = "na", "Closed in MPT; the open was not seen in our emails."
                t = clean_trade(fill_prices(session, {**p, "source_msg_id": f.name[:32]}))
            except ValueError as exc:
                log.warning("jaguar_trades.skip", file=f.name, err=str(exc))
                continue
            t["ingested_at"] = eastern_now()
            upd = {k: v for k, v in t.items() if k not in ("trade_date", "symbol", "structure") and v is not None}
            # never let a re-run overwrite a stated price with a filled one
            session.execute(
                pg_insert(JaguarTrade).values(**t).on_conflict_do_update(constraint="uq_jaguar_trade", set_=upd)
            )
            opened += 1
    session.commit()
    return {"files": len(files), "opened": opened, "closed": closed}


def _close_open(session: Session, p: dict[str, Any]) -> bool:
    r = session.execute(
        text(
            "update jaguar_trades set status='closed', exit_date=:d, exit_price=:px, exit_price_source='stated' "
            "where symbol=:s and structure=:st and status='open'"
        ),
        {"d": p["trade_date"], "px": p["entry_price"], "s": p["symbol"], "st": p["structure"]},
    )
    return bool(r.rowcount)
