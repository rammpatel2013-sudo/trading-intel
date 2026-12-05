"""LETF flow panel (2026-11-13 overnight; backlog #50, Mithil "keep").

From the banked letf_shares_snapshots: per day, net creations ($) in BULL leveraged funds vs BEAR
(inverse) funds = which way the leveraged crowd is leaning, and today's forced end-of-day rebalance $
per underlying (funds must buy into strength / sell into weakness at the close). One HTML page with
big bars + one Telegram line. NAS DSM Mon-Fri 17:35 ET:
  sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh letf_flow_report
Descriptor only (rule 4).
"""
from __future__ import annotations

import argparse
import html
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from trading_intel.etf_flows.descriptors import SharesRow, compute_symbol_flows
from trading_intel.etf_flows.registry import meta_for

E = html.escape


def load_rows(session, since: date) -> dict[str, list[SharesRow]]:  # noqa: ANN001
    """Share counts with a price per row. 2026-12-04: the collector leaves ``nav`` empty on purpose ("joined
    downstream from the price layer") but nothing joined it, so every $ flow was None and the page was blank.
    Price = the fund's own close that day (quotes_daily); days with no close (weekends) are dropped."""
    from sqlalchemy import select

    from trading_intel.memory.models import LetfSharesSnapshot

    snaps = session.execute(select(LetfSharesSnapshot).where(LetfSharesSnapshot.ts >= since)).scalars().all()
    syms = sorted({r.symbol for r in snaps})
    closes: dict[tuple[str, date], float] = {}
    if syms:
        from sqlalchemy import text

        for sym, d, c in session.execute(text(
                "select symbol, date, close from quotes_daily where symbol = any(:s) and date >= :d"),
                {"s": syms, "d": since}).all():
            closes[(sym, d)] = float(c)
    by: dict[str, list[SharesRow]] = defaultdict(list)
    for r in sorted(snaps, key=lambda x: (x.symbol, x.ts)):
        nav = r.nav if r.nav is not None else closes.get((r.symbol, r.ts))
        if nav is None:
            continue
        by[r.symbol].append(SharesRow(ts=r.ts, shares_outstanding=int(r.shares_outstanding), nav=float(nav)))
    return by


def summarize(rows_by_sym: dict[str, list[SharesRow]], days: int = 20) -> dict:
    by_day: dict[date, dict[str, float]] = defaultdict(lambda: {"bull": 0.0, "bear": 0.0})
    reb: dict[str, float] = defaultdict(float)
    last_day = None
    pts_all = []
    for sym, rows in rows_by_sym.items():
        m = meta_for(sym)
        if m is None:
            continue
        pts = compute_symbol_flows(sym, rows, leverage=m.leverage)
        pts_all.append((m, pts))
        for p in pts:
            if p.net_issuance_usd is not None:
                by_day[p.ts]["bull" if m.leverage > 0 else "bear"] += p.net_issuance_usd
        if pts:
            last_day = max(last_day or pts[-1].ts, pts[-1].ts)
    for m, pts in pts_all:
        for p in pts:
            if p.ts == last_day and p.rebalance_notional is not None:
                reb[m.underlying] += p.rebalance_notional
    ds = sorted(by_day)[-days:]
    return {"days": [(d.isoformat(), by_day[d]["bull"], by_day[d]["bear"]) for d in ds],
            "rebalance": dict(sorted(reb.items(), key=lambda kv: -abs(kv[1]))), "as_of": last_day}


def render(sm: dict) -> str:
    """2026-12-04: the standard report look (trading_intel/report_pages/letf_flow.py)."""
    from trading_intel.report_pages.letf_flow import render as page

    return page(sm)


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--no-telegram", action="store_true")
    args = a.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    s = get_settings()
    with make_session_factory(s)() as session:
        by = load_rows(session, date.today() - timedelta(days=45))
    sm = summarize(by)
    out = Path("reports/letf")
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"letf_{date.today():%Y%m%d}.html"
    f.write_text(render(sm), encoding="utf-8")
    print("wrote", f)
    if not args.no_telegram and sm["days"]:
        from trading_intel.clients.telegram import TelegramClient
        d, b, r = sm["days"][-1]
        TelegramClient(s).send_message(f"LETF flows {d}: bull funds {b / 1e6:+,.0f}M, bear funds {r / 1e6:+,.0f}M net creations.")
        TelegramClient(s).send_document(f, caption="Leveraged ETF flows")


if __name__ == "__main__":
    main()
