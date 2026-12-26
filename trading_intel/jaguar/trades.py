"""Validate + upsert Jaguar (Fahad Khalid) trades read from the daily email run.

The daily email read writes ``research/email_read/jaguar_trades/*.json`` (a list of trade dicts, one per position,
facts only); ``scripts/jaguar_trades_load.py`` upserts them into ``jaguar_trades`` on (trade_date, symbol, structure).
Price-source labels: stated (in his email) | day_close (our close for that contract/stock that day) |
estimated (Black-Scholes from our IV) | na. Descriptive only (FlashAlpha rule 4).
"""

from __future__ import annotations

from datetime import date
from typing import Any

KINDS = {"call", "put", "call_spread", "put_spread", "call_fly", "put_fly", "call_diag", "put_diag",
         "call_credit", "put_credit", "stock", "stock_put", "other"}
PRICE_SOURCES = {"stated", "day_close", "estimated", "na"}
STATUSES = {"open", "closed"}
SOURCE_KINDS = {"mpt", "live"}  # mpt = official Master Performance Tracker change; live = JaguarLive room trade
_FIELDS = (
    "trade_date entry_time symbol structure kind source_kind legs contracts entry_price entry_price_source entry_stock_price "
    "entry_stock_source status exit_date exit_price exit_price_source stated_level thesis source_msg_id"
).split()


def clean_trade(raw: dict[str, Any]) -> dict[str, Any]:
    """Return a DB-ready dict or raise ValueError naming the problem."""
    t = {k: raw.get(k) for k in _FIELDS}
    for k in ("trade_date", "exit_date"):
        if t[k] is not None:
            t[k] = date.fromisoformat(str(t[k]))
    if t["trade_date"] is None or not t["symbol"] or not t["structure"]:
        raise ValueError("trade_date, symbol and structure are required")
    t["symbol"] = str(t["symbol"]).upper().lstrip("^")
    if t["kind"] not in KINDS:
        raise ValueError(f"kind {t['kind']!r} not in {sorted(KINDS)}")
    t["entry_price_source"] = t["entry_price_source"] or "na"
    t["entry_stock_source"] = t["entry_stock_source"] or "na"
    t["status"] = t["status"] or "open"
    t["source_kind"] = t["source_kind"] or "live"
    if t["source_kind"] not in SOURCE_KINDS:
        raise ValueError(f"source_kind {t['source_kind']!r} not in {sorted(SOURCE_KINDS)}")
    for k in ("entry_price_source", "entry_stock_source"):
        if t[k] not in PRICE_SOURCES:
            raise ValueError(f"{k} {t[k]!r} not in {sorted(PRICE_SOURCES)}")
    if t["exit_price_source"] is not None and t["exit_price_source"] not in PRICE_SOURCES:
        raise ValueError(f"exit_price_source {t['exit_price_source']!r} invalid")
    if t["status"] not in STATUSES:
        raise ValueError(f"status {t['status']!r} not in {sorted(STATUSES)}")
    if t["entry_price"] is not None and t["entry_price_source"] == "na":
        raise ValueError("entry_price given but entry_price_source is na")
    t["thesis"] = (t["thesis"] or "")[:240] or None
    return t
