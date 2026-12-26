"""Pure grading + wording for the Jaguar tab (no DB, no third-party imports; unit-tested).

Grade = what the trade is doing now, in plain words: ``right`` / ``wrong`` (finished: closed, or expired),
``ahead`` / ``behind`` (still open, option price above / below what he paid), ``no price`` (nothing to compare).
Stock side: how far the stock has moved since entry and whether it has reached the level he named.
Descriptive only (FlashAlpha rule 4).
"""

from __future__ import annotations

from datetime import date
from typing import Any


def pct(a: float | None, b: float | None) -> float | None:
    """% change from ``b`` to ``a``; None when either is missing or b is 0."""
    if a is None or b in (None, 0):
        return None
    return (a / b - 1.0) * 100.0


def expiry_value(legs: list[dict[str, Any]], stock_at_expiry: float | None) -> float | None:
    """Per-share value of a call/put (spread) at expiry from the stock price then."""
    if stock_at_expiry is None or not legs or any(leg["cp"] not in ("C", "P") for leg in legs):
        return None
    total = 0.0
    for leg in legs:
        k = float(leg["strike"])
        intrinsic = max(stock_at_expiry - k, 0.0) if leg["cp"] == "C" else max(k - stock_at_expiry, 0.0)
        total += intrinsic * leg["qty"]
    return total


def grade(*, status: str, entry: float | None, now: float | None, exit_: float | None,
          expiry: date | None, asof: date, credit: bool = False) -> tuple[str, float | None]:  # fmt: skip
    """(label, P/L %). ``now`` = latest price per share (or the expiry value once expired).

    ``credit`` = he was paid to open it: ``entry`` is the credit, ``now`` / ``exit_`` what it costs to buy back,
    and the P/L is the part of the credit he keeps (+100% = it can be bought back for nothing).
    """
    def gain(x: float | None) -> float | None:
        p = pct(x, entry)
        return -p if credit and p is not None else p

    if entry is None or entry <= 0:
        return "no price", None
    if status == "closed" and exit_ is not None:
        p = gain(exit_)
        return ("right" if p is not None and p > 0 else "wrong"), p
    expired = expiry is not None and expiry < asof
    if now is None:
        return "no price", None
    p = gain(now)
    if p is None:
        return "no price", None
    if expired:
        return ("right" if p > 0 else "wrong"), p
    return ("ahead" if p > 0 else "behind"), p


def level_status(level: float | None, high_since: float | None, now: float | None) -> str | None:
    """Did the stock reach the level he named? 'reached' / 'not yet' / None when no level."""
    if level is None:
        return None
    if (high_since is not None and high_since >= level) or (now is not None and now >= level):
        return "reached"
    return "not yet"


def _money(x: float | None) -> str:
    return "n/a" if x is None else f"${x:,.2f}"


def sentence(t: dict[str, Any]) -> str:
    """One plain-English line: what he did and where it stands."""
    kind = {"call": "call", "put": "put", "call_spread": "call spread", "put_spread": "put spread",
            "call_fly": "call butterfly", "put_fly": "put butterfly", "call_diag": "call diagonal", "put_diag": "put diagonal",
            "call_credit": "call, sold", "put_credit": "put, sold"}.get(t["kind"], t["kind"])  # fmt: skip
    paid = _money(t.get("entry_price"))
    src = {"stated": "", "day_close": " (our day-close price)", "estimated": " (our estimate)", "na": " (price not stated)"}[
        t.get("entry_price_source") or "na"]  # fmt: skip
    if t["kind"] == "stock":
        s = f"{t['trade_date'][5:]}: bought {t['symbol']} stock at {paid}{src}."
    elif t["kind"].endswith("_credit"):
        s = f"{t['trade_date'][5:]}: sold {t['symbol']} {t['structure'].lower()} for a {paid} credit{src}."
    elif t["kind"].endswith(("_diag", "_fly", "_spread")):
        s = f"{t['trade_date'][5:]}: bought {t['symbol']} {t['structure'].split(' ', 2)[2]} {kind} at {paid}{src}."
    else:
        s = f"{t['trade_date'][5:]}: bought {t['symbol']} {t['structure'].split(' ', 1)[-1]} {kind} at {paid}{src}."
    if t.get("entry_price") is None and t.get("exit_price") is not None:
        s = f"{t['trade_date'][5:]}: closed {t['symbol']} {t['structure'].lower()} at {_money(t['exit_price'])}."
        return s + " We did not see the email where he opened it, so it is not graded."
    g = t["grade"]
    if g == "no price":
        return s + " Not enough price data to grade yet."
    p = t["option_pl_pct"]
    cur = _money(t.get("option_now") if t.get("status") != "closed" else t.get("exit_price"))
    if t["kind"].endswith("_credit"):
        cur += " to buy back"
    if t.get("ended_how") == "expired":
        cur = cur.replace(" to buy back", "") + " at expiry"
    word = {"right": "Finished right", "wrong": "Finished wrong", "ahead": "Open and ahead", "behind": "Open and behind"}[g]
    s += f" {word}: {'sold at' if t.get('status') == 'closed' and not t['kind'].endswith('_credit') else 'now'} {cur}, {p:+.0f}%."
    if t["kind"] != "stock" and t.get("stock_since_entry_pct") is not None:
        s += f" Stock is {t['stock_since_entry_pct']:+.1f}% since he got in."
    if t.get("level_status") == "reached":
        s += f" It has reached his {t['stated_level']:g} level."
    elif t.get("level_status") == "not yet":
        s += f" It has not reached his {t['stated_level']:g} level."
    return s


def summary(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts + hit rate (right / (right + wrong)) per source kind and overall."""

    def block(rows: list[dict[str, Any]]) -> dict[str, Any]:
        r = sum(1 for x in rows if x["grade"] == "right")
        w = sum(1 for x in rows if x["grade"] == "wrong")
        return {
            "trades": len(rows), "open": sum(1 for x in rows if x.get("active", x["status"] == "open")), "right": r, "wrong": w,
            "ahead": sum(1 for x in rows if x["grade"] == "ahead"), "behind": sum(1 for x in rows if x["grade"] == "behind"),
            "hit_rate": (r / (r + w)) if (r + w) else None,
        }  # fmt: skip

    return {
        "all": block(trades),
        "mpt": block([x for x in trades if x["source_kind"] == "mpt"]),
        "live": block([x for x in trades if x["source_kind"] == "live"]),
    }
