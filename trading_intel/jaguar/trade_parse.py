"""Deterministic parse of Fahad's OWN trades out of Jaguar emails (no LLM, rule 7).

Two shapes, both seen in real emails:

* **MPT** (official Master Performance Tracker, the nightly "MPT, Research and Flows - <Month D>" email):
  ``Bought to open TVTX March 55 calls for $7.30 debit`` / ``Sold to close ...`` / ``... call spread ...``.
  Trade date = the date in the email TITLE (the email arrives the next morning).
* **LIVE** (JaguarLive room post): ``moments ago I bought Amazon (AMZN) December 4th expiration ... $270 strike
  call options for a $1.65 debit. Twenty contracts``.

Anything that does not match is skipped, never guessed. Pure + unit-tested. Descriptive only (rule 4).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

_MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}
_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100,
}  # fmt: skip

_TITLE = re.compile(r"MPT,\s*Research and Flows\s*[–—-]\s*([A-Za-z]+)\s+(\d{1,2})", re.I)
_MPT = re.compile(
    r"(?P<act>Bought|Sold)\s+to\s+(?P<oc>open|close)\s+(?P<tk>[A-Z]{1,5})\s+(?P<mon>[A-Za-z]{3,9})\s+"
    r"(?P<k1>\d+(?:\.\d+)?)(?:\s*/\s*(?P<k2>\d+(?:\.\d+)?))?\s+(?P<cp>call|put)s?(?P<sp>\s+spread)?\s+"
    r"for\s+\$(?P<px>\d+(?:\.\d+)?)\s+(?P<dc>debit|credit)",
    re.I,
)
_LIVE = re.compile(
    r"\bI\s+(?:just\s+)?(?P<act>bought|sold)\s+(?:[^()\n]{0,60}\()?(?P<tk>[A-Z]{1,5})\)?\s+"
    r"(?P<mon>[A-Za-z]{3,9})\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+expiration[^$\n]{0,80}"
    r"\$(?P<k>\d+(?:\.\d+)?)\s+strike\s+(?P<cp>call|put)s?(?:\s+options?)?\s+for\s+(?:a\s+)?"
    r"\$(?P<px>\d+(?:\.\d+)?)\s+(?P<dc>debit|credit)",
    re.I,
)
_CONTRACTS = re.compile(r"(?P<n>\d[\d,]*|[A-Za-z]+)\s+contracts", re.I)


def third_friday(year: int, month: int) -> date:
    d = date(year, month, 1)
    first_friday = 1 + (4 - d.weekday()) % 7
    return date(year, month, first_friday + 14)


def _month(token: str) -> int | None:
    return _MONTHS.get(token[:3].lower())


def _num(tok: str) -> int | None:
    tok = tok.replace(",", "").lower()
    if tok.isdigit():
        return int(tok)
    return _WORDS.get(tok)


def title_date(text: str, ref: date) -> date | None:
    """Date in the 'MPT, Research and Flows - December 1' title; year from ``ref`` (the email's own date)."""
    m = _TITLE.search(text)
    mon = _month(m.group(1)) if m else None
    if not m or mon is None:
        return None
    y = ref.year - 1 if mon > ref.month + 1 else ref.year  # a Dec title read in early Jan
    try:
        return date(y, mon, int(m.group(2)))
    except ValueError:
        return None


def _expiry_for_month(mon: int, ref: date) -> date:
    y = ref.year + (1 if mon < ref.month else 0)
    return third_friday(y, mon)


def _fmt(x: float) -> str:
    return f"{x:g}"


def _structure(cp: str, k1: float, k2: float | None, expiry: date, spread: bool) -> tuple[str, str, list[dict[str, Any]]]:
    side = "CALL" if cp.lower() == "call" else "PUT"
    if spread and k2 is not None:
        return (
            f"{side} SPREAD {_fmt(k1)}/{_fmt(k2)} {expiry.isoformat()}",
            f"{side.lower()}_spread",
            [{"cp": side[0], "strike": k1, "expiry": expiry.isoformat(), "qty": 1},
             {"cp": side[0], "strike": k2, "expiry": expiry.isoformat(), "qty": -1}],
        )  # fmt: skip
    return (
        f"{side} {_fmt(k1)} {expiry.isoformat()}",
        side.lower(),
        [{"cp": side[0], "strike": k1, "expiry": expiry.isoformat(), "qty": 1}],
    )


def parse_mpt(text: str, ref: date) -> list[dict[str, Any]]:
    """MPT changes. ``ref`` = the email's own date. Returns trade dicts (+ ``action`` open|close)."""
    tdate = title_date(text, ref)
    if tdate is None:
        return []
    out = []
    for m in _MPT.finditer(text):
        mon = _month(m["mon"])
        if mon is None:
            continue
        expiry = _expiry_for_month(mon, tdate)
        spread = bool(m["sp"]) or m["k2"] is not None
        structure, kind, legs = _structure(m["cp"], float(m["k1"]), float(m["k2"]) if m["k2"] else None, expiry, spread)
        short = m["act"].lower() == "sold" and m["oc"].lower() == "open"
        if short:
            structure, kind = "SHORT " + structure, "other"
        out.append(
            {
                "trade_date": tdate.isoformat(), "symbol": m["tk"].upper(), "structure": structure, "kind": kind,
                "source_kind": "mpt", "legs": legs, "entry_price": float(m["px"]), "entry_price_source": "stated",
                "action": m["oc"].lower(),
            }
        )  # fmt: skip
    return out


def parse_live(text: str, letter_date: date) -> list[dict[str, Any]]:
    """Room trades: 'I bought ... <Month D> expiration ... $K strike calls for a $X debit. N contracts'."""
    out = []
    for m in _LIVE.finditer(text):
        if m["act"].lower() != "bought":
            continue  # sells in prose are too ambiguous to book; the MPT line covers official exits
        mon = _month(m["mon"])
        if mon is None:
            continue
        try:
            expiry = date(letter_date.year + (1 if mon < letter_date.month else 0), mon, int(m["day"]))
        except ValueError:
            continue
        structure, kind, legs = _structure(m["cp"], float(m["k"]), None, expiry, False)
        tail = text[m.end() : m.end() + 120]
        c = _CONTRACTS.search(tail)
        n = _num(c["n"]) if c else None
        out.append(
            {
                "trade_date": letter_date.isoformat(), "symbol": m["tk"].upper(), "structure": structure,
                "kind": kind, "source_kind": "live", "legs": legs, "contracts": n,
                "entry_price": float(m["px"]), "entry_price_source": "stated", "action": "open",
            }
        )  # fmt: skip
    return out
