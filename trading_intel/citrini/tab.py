"""Build ``citrini.json`` for Letters > Citrini (2026-12-25). Computed on read from equity_bars, nothing stored back.

Per name: buy price = the last close on or before ENTRY_DAY, now = the latest close, gain = the move in the idea's
direction (a short gains when the stock falls). Per idea: equal-weight average of its names, the same minus SPY, and the
day-by-day line since the buy. Local currency, no costs, no dividends. Descriptor only (rule 4).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from trading_intel.citrini import BENCH, ENTRY_DAY, IDEAS, REPORT_DAY, currency, symbols

SQL = text("SELECT symbol, date, close FROM equity_bars WHERE symbol IN :s AND date >= :a AND date <= :d "
           "ORDER BY date").bindparams(bindparam("s", expanding=True))
MAX_LAG = 7  # days: a buy price older than this is not used (the stock was not trading)


def _d(x: Any) -> date:  # noqa: ANN401 - SQLite text() returns ISO strings
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def _pct(now: float | None, then: float | None) -> float | None:
    return (now / then - 1) * 100 if now is not None and then else None


def _r(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def _at(bars: list[tuple[date, float]], day: date) -> tuple[date, float] | None:
    got = None
    for b in bars:
        if b[0] > day:
            break
        got = b
    return got


def _mean(xs: list[float | None]) -> float | None:
    ys = [x for x in xs if x is not None]
    return sum(ys) / len(ys) if ys else None


def name_row(symbol: str, company: str, side: int, bars: list[tuple[date, float]]) -> dict[str, Any]:
    row: dict[str, Any] = {"symbol": symbol, "company": company, "side": side, "ccy": currency(symbol)}
    buy = _at(bars, ENTRY_DAY)
    if buy is None or (ENTRY_DAY - buy[0]).days > MAX_LAG:
        return {**row, "buy": None, "now": None, "gain": None}
    c = [b[1] for b in bars]
    since = sum(1 for b in bars if b[0] > ENTRY_DAY)      # sessions since the buy

    def back(n: int) -> float | None:                      # only once the idea is that old
        return _r(side * _pct(c[-1], c[-1 - n])) if since >= n else None  # type: ignore[operator]

    return {**row, "buy": buy[1], "buy_day": buy[0].isoformat(), "now": c[-1], "now_day": bars[-1][0].isoformat(),
            "gain": _r(side * _pct(c[-1], buy[1])), "d1": back(1), "d5": back(5), "d21": back(21)}  # type: ignore[operator]


def build(session: Session, day: date) -> dict[str, Any]:
    by: dict[str, list[tuple[date, float]]] = {}
    for s, d, c in session.execute(SQL, {"s": sorted({*symbols(), BENCH}), "a": ENTRY_DAY - timedelta(days=40), "d": day}):
        if c:
            by.setdefault(s, []).append((_d(d), float(c)))
    spy = by.get(BENCH, [])
    spy_buy = _at(spy, ENTRY_DAY)
    days = [d for d, _ in spy if d >= ENTRY_DAY]
    ideas = []
    for i in IDEAS:
        rows = [name_row(s, n, side, by.get(s, [])) for s, n, side in i.names]
        ok = [r for r in rows if r["gain"] is not None]
        line = []
        for d in days:
            g = _mean([r["side"] * _pct(_at(by[r["symbol"]], d)[1], r["buy"]) for r in ok])  # type: ignore[index,operator]
            line.append(_r(g))
        gain = _mean([r["gain"] for r in ok])
        bench = _pct(spy[-1][1], spy_buy[1]) if spy and spy_buy else None
        ideas.append({"group": i.group, "name": i.name, "why": i.why, "more": i.more, "note": i.note, "names": rows,
                      "gain": _r(gain), "vs_spy": _r(gain - bench) if gain is not None and bench is not None else None,
                      "line": line})
    scored = [x for x in ideas if x["gain"] is not None]
    return {"asof": spy[-1][0].isoformat() if spy else None, "entry_day": ENTRY_DAY.isoformat(),
            "report_day": REPORT_DAY.isoformat(), "days": [d.isoformat() for d in days],
            "spy": _r(_pct(spy[-1][1], spy_buy[1])) if spy and spy_buy else None,
            "summary": {"ideas": len(ideas), "stocks": len(symbols()), "priced": len(scored),
                        "up": sum(1 for x in scored if x["gain"] > 0), "down": sum(1 for x in scored if x["gain"] < 0),
                        "ahead": sum(1 for x in scored if (x["vs_spy"] or 0) > 0),
                        "avg": _r(_mean([x["gain"] for x in scored]))},
            "missing": sorted({r["symbol"] for x in ideas for r in x["names"] if r["buy"] is None}), "ideas": ideas}
