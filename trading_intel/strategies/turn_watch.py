"""Saves the Turn watch read (2026-12-24): one signals row TURN_WATCH per session. The rules are in market/turn_checks.py."""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.memory.models import Signal

SIGNAL = "TURN_WATCH"


def last_before(session: Session, day: str) -> dict[str, Any] | None:
    return session.execute(select(Signal.payload).where(
        Signal.signal_type == SIGNAL, Signal.symbol == "SPX",
        Signal.ts < datetime.combine(date.fromisoformat(day), time(18))).order_by(Signal.ts.desc()).limit(1)).scalar_one_or_none()


def save(session: Session, p: dict[str, Any]) -> Signal:
    """One row per session; a re-run updates it and keeps the 'posted' mark."""
    ts = datetime.combine(date.fromisoformat(p["day"]), time(18))
    row = session.execute(select(Signal).where(Signal.signal_type == SIGNAL, Signal.symbol == "SPX",
                                               Signal.ts == ts)).scalar_one_or_none()
    if row is None:
        row = Signal(ts=ts, symbol="SPX", signal_type=SIGNAL, payload=p, confidence=None)
        session.add(row)
    else:
        was = row.payload or {}
        row.payload = {**p, "posted": was.get("posted", False), **({"value_shift": was["value_shift"]} if was.get("value_shift") else {})}
    session.commit()
    return row


def keep_shift(session: Session, shifts: dict[str, Any]) -> int:
    """The morning auction read adds each market's value shift to the row of the session it ends on. Returns rows changed."""
    n = 0
    for day in sorted({v["moves"][-1]["day"] for v in shifts.values()}):
        row = session.execute(select(Signal).where(Signal.signal_type == SIGNAL, Signal.symbol == "SPX",
                                                   Signal.ts == datetime.combine(date.fromisoformat(day), time(18)))).scalar_one_or_none()
        if row is not None:
            mine = {k: v for k, v in shifts.items() if v["moves"][-1]["day"] == day}
            row.payload = {**(row.payload or {}), "value_shift": {**((row.payload or {}).get("value_shift") or {}), **mine}}
            n += 1
    session.commit()
    return n


def mark_posted(session: Session, row: Signal) -> None:
    row.payload = {**(row.payload or {}), "posted": True}
    session.commit()
