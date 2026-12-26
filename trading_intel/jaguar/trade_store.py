"""Log Jaguar trades from the saved letters into ``jaguar_trades`` (NAS, no LLM, no paid API).

Called from ``scheduler.jobs.letters_fetch`` after the letters are saved. Idempotent: upsert on
(trade_date, symbol, structure); a close line marks the matching open row closed. Missing prices are filled
(Mithil 2026-12-03): stock close from equity_bars; option price = that day's mid from oi_chain_eod, else
Black-Scholes from its stored IV (labelled ``day_close`` / ``estimated``), else left ``na``.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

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


def _checked_stock_price(session: Session, symbol: str, day: date, px: float) -> tuple[float, str, str | None]:
    """His stock price, or that day's close when the two are more than 20% apart (a typo in the email: $136.50 for
    a $236.50 stock). The third value says so in the trade's note, so nothing is changed silently."""
    close = _stock_close(session, symbol, day)
    if close and abs(px / close - 1.0) > 0.20:
        return close, "day_close", f"His email says ${px:,.2f}, far from the ${close:,.2f} close: likely a typo, the close is used."
    return px, "stated", None


def fill_prices(session: Session, t: dict[str, Any]) -> dict[str, Any]:
    """Fill stock price at entry and (when not stated) the option price, per the 2026-12-03 rule."""
    day = date.fromisoformat(t["trade_date"])
    spot = _stock_close(session, t["symbol"], day)
    if t.get("kind") == "stock" and t.get("entry_price") is not None and t.get("entry_price_source") == "stated":
        t["entry_price"], t["entry_price_source"], note = _checked_stock_price(session, t["symbol"], day, t["entry_price"])
        t["thesis"] = note or t.get("thesis")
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
    items = []
    for f in sorted(files):
        try:
            raw = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        ld = _letter_date(raw)
        if ld is not None:
            items.append((f.name[:32], ld, raw))
    return {"files": len(files), **_log(session, items)}


def log_mails(session: Session, mails: list[dict[str, Any]]) -> dict[str, int]:
    """The same, straight from Gmail (``source.fetch_all``), oldest first so a close follows its open."""
    items = []
    for m in mails:
        when = datetime.fromtimestamp(m["ts"] / 1000, tz=ZoneInfo("America/New_York")).date()
        items.append((f"{when}-{m['subject']}"[:32], when, f"{m['subject']}\n\n{m['body']}"))
    return {"mails": len(items), **_log(session, items)}


def _log(session: Session, items: list[tuple[str, date, str]]) -> dict[str, int]:
    opened = closed = 0
    for name, ld, raw in items:
        for p in parse_mpt(raw, ld) + parse_live(raw, ld):
            action = p.pop("action")
            try:
                if action == "close":
                    if _close_open(session, p):
                        closed += 1
                        continue
                    p["status"], p["exit_date"] = "closed", p["trade_date"]
                    p["exit_price"], p["exit_price_source"], note = _exit(session, p)
                    p["entry_price"] = None
                    p["entry_price_source"], p["thesis"] = "na", note
                t = clean_trade(fill_prices(session, {**p, "source_msg_id": name}))
            except ValueError as exc:
                log.warning("jaguar_trades.skip", file=name, err=str(exc))
                continue
            t["ingested_at"] = eastern_now()
            upd = {k: v for k, v in t.items() if k not in ("trade_date", "symbol", "structure") and v is not None}
            # never let a re-run overwrite a stated price with a filled one
            session.execute(
                pg_insert(JaguarTrade).values(**t).on_conflict_do_update(constraint="uq_jaguar_trade", set_=upd)
            )
            opened += 1
    session.commit()
    return {"opened": opened, "closed": closed}


def _exit(session: Session, p: dict[str, Any]) -> tuple[float, str, str | None]:
    if p["kind"] != "stock":
        return p["entry_price"], "stated", None
    return _checked_stock_price(session, p["symbol"], date.fromisoformat(p["trade_date"]), p["entry_price"])


def _close_open(session: Session, p: dict[str, Any]) -> bool:
    px, src, note = _exit(session, p)
    r = session.execute(
        text(
            "update jaguar_trades set status='closed', exit_date=:d, exit_price=:px, exit_price_source=:src, "
            "thesis=coalesce(:note, thesis) "
            "where symbol=:s and structure=:st and status='open' and trade_date<=:d"
        ),
        {"d": p["trade_date"], "px": px, "src": src, "note": note, "s": p["symbol"], "st": p["structure"]},
    )
    return bool(r.rowcount)
