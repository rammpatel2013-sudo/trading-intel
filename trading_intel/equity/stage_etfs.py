"""Stage scan ETFs (2026-12-03) - the ETF list for the Stages page ETFs tab, and the nightly pull that feeds it.

Each ETF is scored like a group (equity/sata.py: score, stage, Mansfield RS) on its OWN price bars, and its holdings
give the breadth (share of the stocks it holds scoring 6+ / above the 30-week line, and how much of the fund our
stock scan covers). Leveraged funds are scored on their own bars; their holdings breadth is the underlying fund's
(a 3x fund holds swaps, not stocks) and they are left out of the rank (3x moves inflate RS).

To add an ETF: put it in CATS (or a new category). Nothing else - the next evening run pulls 3 years of its bars and,
within a week, its holdings. Leveraged: add it to LEVER with (multiple, underlying fund).

Writes (raw owners only, rule 8): equity_bars (ETF bars, upsert o/h/l/c/v), etf_holdings (weekly snapshot, the same
table and spelling the ETF board uses). Called by scheduler/jobs/stage_scan.py before the scan.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.equity import parse, store

log = structlog.get_logger(__name__)

HISTORY_START = date(2023, 1, 1)
OVERLAP_DAYS = 7          # re-pull the last week of a stored ETF (vendor corrections, a missed night)
CLOSE_DONE = (16, 30)     # ET: before this, today's bar is still moving - never stored (2026-12-03 11:05 fix)
HOLDINGS_EVERY_DAYS = 7   # holdings snapshot age before a new pull

# category -> [(symbol, short name)] in display order
CATS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Sectors", [("XLK", "Technology"), ("XLF", "Financials"), ("XLV", "Health Care"), ("XLE", "Energy"),
                 ("XLI", "Industrials"), ("XLY", "Consumer Discretionary"), ("XLP", "Consumer Staples"),
                 ("XLU", "Utilities"), ("XLB", "Materials"), ("XLRE", "Real Estate"), ("XLC", "Communication Services")]),
    ("Broad", [("SPY", "S&P 500"), ("QQQ", "Nasdaq-100"), ("RSP", "S&P 500 equal weight"), ("IWM", "Russell 2000"),
               ("MDY", "S&P MidCap 400")]),
    ("Tech", [("SMH", "Semiconductors (VanEck)"), ("SOXX", "Semiconductors (iShares)"), ("IGV", "Software"),
              ("CIBR", "Cybersecurity"), ("SKYY", "Cloud computing"), ("FDN", "Internet"), ("ARKK", "ARK Innovation"),
              ("BOTZ", "Robotics & AI")]),
    ("Health", [("XBI", "Biotech (equal weight)"), ("IBB", "Biotech"), ("IHI", "Medical devices"),
                ("XPH", "Pharmaceuticals"), ("IHF", "Health care providers"), ("ARKG", "ARK Genomic"),
                ("PBE", "Biotech & genome")]),
    ("Financials", [("KRE", "Regional banks"), ("KBE", "Banks"), ("IAI", "Broker-dealers"), ("KIE", "Insurance"),
                    ("KCE", "Capital markets"), ("IPAY", "Digital payments")]),
    ("Energy", [("XOP", "Oil & gas producers"), ("OIH", "Oil services"), ("XES", "Oil equipment & services"),
                ("TAN", "Solar"), ("ICLN", "Clean energy"), ("URA", "Uranium")]),
    ("Materials", [("XME", "Metals & mining"), ("GDX", "Gold miners"), ("GDXJ", "Junior gold miners"),
                   ("SIL", "Silver miners"), ("COPX", "Copper miners"), ("LIT", "Lithium & battery")]),
    ("Industrials", [("ITA", "Aerospace & defense"), ("XAR", "Aerospace & defense (equal weight)"),
                     ("IYT", "Transportation"), ("JETS", "Airlines"), ("PAVE", "Infrastructure"),
                     ("ITB", "Home construction"), ("XHB", "Homebuilders")]),
    ("Consumer", [("XRT", "Retail"), ("IBUY", "Online retail"), ("BETZ", "Sports betting"), ("CNBS", "Cannabis"),
                  ("PEJ", "Leisure & entertainment"), ("PBJ", "Food & beverage")]),
    ("Other", [("MOO", "Agribusiness"), ("BUG", "Cybersecurity (Global X)"), ("SHLD", "Defense tech"),
               ("ROKT", "Space"), ("PHO", "Water"), ("SCHH", "Real estate (Schwab)"),
               ("IGF", "Global infrastructure")]),
    ("Leveraged", [("TQQQ", "3x Nasdaq-100"), ("QLD", "2x Nasdaq-100"), ("UPRO", "3x S&P 500"), ("SSO", "2x S&P 500"),
                   ("SPXL", "3x S&P 500"), ("TNA", "3x Russell 2000"), ("SOXL", "3x Semiconductors"),
                   ("USD", "2x Semiconductors"), ("TECL", "3x Technology"), ("FAS", "3x Financials"),
                   ("DPST", "3x Regional banks"), ("LABU", "3x Biotech"), ("CURE", "3x Health care"),
                   ("ERX", "2x Energy"), ("GUSH", "2x Oil & gas producers"), ("NUGT", "2x Gold miners"),
                   ("JNUG", "2x Junior gold miners"), ("NAIL", "3x Homebuilders"), ("DFEN", "3x Aerospace & defense"),
                   ("RETL", "3x Retail"), ("UTSL", "3x Utilities"), ("DRN", "3x Real estate"), ("WEBL", "3x Internet")]),
]

# leveraged fund -> (multiple, fund whose holdings give its breadth)
LEVER: dict[str, tuple[int, str]] = {
    "TQQQ": (3, "QQQ"), "QLD": (2, "QQQ"), "UPRO": (3, "SPY"), "SSO": (2, "SPY"), "SPXL": (3, "SPY"),
    "TNA": (3, "IWM"), "SOXL": (3, "SOXX"), "USD": (2, "SOXX"), "TECL": (3, "XLK"), "FAS": (3, "XLF"),
    "DPST": (3, "KRE"), "LABU": (3, "XBI"), "CURE": (3, "XLV"), "ERX": (2, "XLE"), "GUSH": (2, "XOP"),
    "NUGT": (2, "GDX"), "JNUG": (2, "GDXJ"), "NAIL": (3, "ITB"), "DFEN": (3, "ITA"), "RETL": (3, "XRT"),
    "UTSL": (3, "XLU"), "DRN": (3, "XLRE"), "WEBL": (3, "FDN"),
}


def etfs() -> list[dict]:
    """Every ETF in display order: {sym, name, cat, lev, under}."""
    out, seen = [], set()
    for cat, items in CATS:
        for sym, name in items:
            if sym in seen:
                continue
            seen.add(sym)
            lev, under = LEVER.get(sym, (1, sym))
            out.append({"sym": sym, "name": name, "cat": cat, "lev": lev, "under": under})
    return out


def symbols() -> list[str]:
    """ETFs whose bars we need (the list + any underlying not in it)."""
    return list(dict.fromkeys([e["sym"] for e in etfs()] + [e["under"] for e in etfs()]))


def holding_funds() -> list[str]:
    """Funds whose holdings we pull: every unlevered ETF plus each leveraged fund's underlying."""
    return list(dict.fromkeys(e["under"] for e in etfs()))


def norm_symbol(s: str) -> str:
    return s.strip().upper().replace(".", "-").replace("/", "-")


# ---------------------------------------------------------------- nightly pull
def last_closed(day: date, now: Any = None) -> date:  # noqa: ANN401
    """Newest bar date we may store: ``day`` once its session is over (after 16:30 ET or a later calendar day),
    else the day before. 2026-12-03: a run at 11:05 stored SPY's half-day 12/03 bar, the scan then picked 12/03
    as its last date, found no stock bars on it and stopped with no_bars."""
    from trading_intel.timeutils import eastern_now

    now = now or eastern_now()
    if now.date() > day or (now.hour, now.minute) >= CLOSE_DONE:
        return day
    return day - timedelta(days=1)


def pull_bars(session: Session, src: Any, day: date, now: Any = None) -> dict:  # noqa: ANN401
    """ETF daily bars -> equity_bars (upsert open/high/low/close/volume; market_cap never touched); only
    finished sessions (``last_closed``)."""
    from trading_intel.memory.models_equity import EquityBar

    from sqlalchemy import delete

    day = last_closed(day, now)
    syms = symbols()
    # a bar dated after the last finished session is a half-day bar from an intraday run - remove it
    gone = session.execute(delete(EquityBar).where(EquityBar.symbol.in_(syms), EquityBar.date > day)).rowcount or 0
    span = {s: (a, b) for s, a, b in session.execute(
        select(EquityBar.symbol, func.min(EquityBar.date), func.max(EquityBar.date))
        .where(EquityBar.symbol.in_(syms)).group_by(EquityBar.symbol)).all()}
    ref = max(HISTORY_START, (span.get("SPY") or (HISTORY_START,))[0])     # our stored history starts here
    rows, failed, filled = 0, [], []
    for s in syms:
        first, last = span.get(s, (None, None))
        # 2026-12-03: other jobs (quotes_daily, desk) store a few recent bars for some ETFs - a name whose history
        # starts late is pulled again from HISTORY_START, not just its last week
        if last is None or first > ref + timedelta(days=10):   # (a fund listed later just re-pulls; 1 call)
            start = HISTORY_START
            if last is not None:
                filled.append(s)
        else:
            start = last - timedelta(days=OVERLAP_DAYS)
        if start > day:
            continue
        try:
            raw = src.bars(s, start.isoformat())
        except Exception as exc:  # noqa: BLE001 - one fund failing must not stop the scan
            failed.append(s)
            log.warning("stage_etfs.bars_failed", symbol=s, error=str(exc)[:120])
            continue
        got = [{k: r[k] for k in ("symbol", "date", "open", "high", "low", "close", "volume")}
               for r in parse.bar_rows(s, [r for r in raw or [] if isinstance(r, dict)]) if r["date"] <= day]
        if not got:
            failed.append(s)
            continue
        rows += store.upsert(session, EquityBar, got, ["symbol", "date"], commit=False, chunk=2000)
    session.commit()
    return {"etf_bar_rows": rows, "etf_bars_failed": failed, "etf_partial_bars_removed": gone,
            "etf_history_filled": filled}


def pull_holdings(session: Session, src: Any, day: date) -> dict:  # noqa: ANN401
    """Weekly FMP etf/holdings -> etf_holdings for every fund in holding_funds() older than a week."""
    from trading_intel.memory.models_etf import EtfHolding
    from trading_intel.timeutils import eastern_now

    funds = holding_funds()
    last = dict(session.execute(select(EtfHolding.etf, func.max(EtfHolding.as_of))
                                .where(EtfHolding.etf.in_(funds)).group_by(EtfHolding.etf)).all())
    now = eastern_now().replace(microsecond=0, tzinfo=None)
    n, empty = 0, []
    for f in funds:
        if last.get(f) and (day - last[f]).days < HOLDINGS_EVERY_DAYS:
            continue
        try:
            got = src.etf_holdings(f)
        except Exception as exc:  # noqa: BLE001
            empty.append(f)
            log.warning("stage_etfs.holdings_failed", etf=f, error=str(exc)[:120])
            continue
        rows: dict[str, dict] = {}
        for h in got or []:
            sym = norm_symbol(str(h.get("asset") or ""))
            w = h.get("weightPercentage")
            if sym and w is not None:
                rows[sym] = {"etf": f, "symbol": sym[:24], "as_of": day, "weight": float(w), "source": "fmp",
                             "ingested_at": now}
        if rows:
            n += store.upsert(session, EtfHolding, list(rows.values()), ["etf", "symbol", "as_of"], commit=False)
        else:
            empty.append(f)
    session.commit()
    return {"holdings_rows": n, "holdings_empty": empty}


def holdings(session: Session, day: date) -> dict[str, dict[str, float]]:
    """Latest snapshot <= day for each fund in holding_funds(): {fund: {symbol: weight %}}."""
    from trading_intel.memory.models_etf import EtfHolding

    funds = holding_funds()
    sub = (select(EtfHolding.etf, func.max(EtfHolding.as_of).label("d"))
           .where(EtfHolding.as_of <= day, EtfHolding.etf.in_(funds)).group_by(EtfHolding.etf).subquery())
    q = select(EtfHolding.etf, EtfHolding.symbol, EtfHolding.weight).join(
        sub, (EtfHolding.etf == sub.c.etf) & (EtfHolding.as_of == sub.c.d))
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for e, s, w in session.execute(q).all():
        out[e][s] = float(w or 0.0)
    return dict(out)


def collect(session: Session, src: Any, day: date) -> dict:  # noqa: ANN401
    out: dict = {}
    for step in (pull_bars, pull_holdings):
        try:
            out.update(step(session, src, day))
        except Exception as exc:  # noqa: BLE001 - stored bars / holdings still work
            session.rollback()
            out[step.__name__] = f"error: {str(exc)[:160]}"
            log.warning("stage_etfs.step_failed", step=step.__name__, error=str(exc)[:200])
    return out
