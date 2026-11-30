#!/usr/bin/env python
"""mcelligott_tests.py - created 2026-11-25 for Mithil (monday1 #25). Runs Charlie McElligott's three testable
signals (S1 skew steepening near the high, S2 vol-control mega-buy, S3 extreme low implied correlation) on our
own history and writes reports/mcelligott_tests.json + .html. Digest: Project doc
claude/mcelligott-digest-20261124.md section 3. Logic: trading_intel/research/mcelligott_signals.py.

Data (read-only, nothing stored): SPX closes from quotes_daily (run `backfill_quotes --symbol SPX --period max`
first - the bat does), VIX from vix_data, SKEW (cboe_skew) and COR1M from index_skew_daily; when the DB holds less than 3 years of a series the Cboe
history file is read through clients/cboe.py (public, research only). SKEW = Cboe SKEW index (30-day tail) as
the long-history stand-in for Nomura's 3-month 25-delta skew - named on the page.

    python scripts/mcelligott_tests.py              # NAS: run_script.sh mcelligott_tests
Descriptor, not a signal (rule 4).
"""
from __future__ import annotations

import html
import json
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

OUT_DIR = REPO / "reports"
MIN_DB_DAYS = 756
E = html.escape


def _db_series(session, col: str) -> dict[date, float]:  # noqa: ANN001
    from sqlalchemy import select

    from trading_intel.memory.models import IndexSkewDaily, QuoteDaily, VixData

    if col == "SPX":
        q = select(QuoteDaily.date, QuoteDaily.close).where(QuoteDaily.symbol == "SPX")
    else:  # one owner each: VIX in vix_data, SKEW / COR1M in index_skew_daily
        t, c = {"VIX": (VixData, VixData.vix), "SKEW": (IndexSkewDaily, IndexSkewDaily.cboe_skew),
                "COR1M": (IndexSkewDaily, IndexSkewDaily.cor1m)}[col]
        q = select(t.date, c).where(c.isnot(None))
    return {d: float(v) for d, v in session.execute(q).all() if v}


def _series(session, name: str, cboe) -> tuple[dict[date, float], str]:  # noqa: ANN001
    db = _db_series(session, name)
    if len(db) >= MIN_DB_DAYS or cboe is None:
        return db, f"DB ({len(db)} days)"
    hist = dict(cboe.index_history(name))
    if len(hist) > len(db):
        return {**hist, **db}, f"Cboe history file ({len(hist)} days) + DB"
    return db, f"DB ({len(db)} days)"


def run(session, cboe) -> dict:  # noqa: ANN001
    from trading_intel.research import mcelligott_signals as ms

    spx, src_spx = _series(session, "SPX", cboe)
    vix, src_vix = _series(session, "VIX", cboe)
    skew, src_skew = _series(session, "SKEW", cboe)
    cor, src_cor = _series(session, "COR1M", cboe)
    days = sorted(spx)
    S = [spx[d] for d in days]
    out = {"built": date.today().isoformat(), "spx_from": str(days[0]) if days else None, "n_days": len(days),
           "sources": {"SPX": src_spx, "VIX": src_vix, "SKEW": src_skew, "COR1M": src_cor}}
    if len(days) < 300:
        out["error"] = "need >= 300 SPX closes - run backfill_quotes --symbol SPX --period max"
        return out
    out["S1"] = ms.s1_skew_steepening(days, S, [skew.get(d) for d in days], [vix.get(d) for d in days])
    out["S1"]["nomura"] = "SPX median -0.9% (38% up), VIX median +18.9% (85% higher) 1 month later"
    out["S2"] = ms.s2_vol_control_megabuy(days, S)
    out["S2"]["nomura"] = "SPX higher 1 and 2 months later in all top-10 cases (since 2004)"
    out["S3"] = ms.s3_low_correlation(days, S, [cor.get(d) for d in days])
    out["S3"]["nomura"] = "fine for 1 month, median SPX negative 2-3 months later"
    return out


def _row(name: str, st: dict, base: dict) -> str:
    if not st or not st.get("n"):
        return f"<tr><td>{E(name)}</td><td colspan=3>no events</td></tr>"
    return (f"<tr><td>{E(name)}</td><td>{st['n']}</td><td>{st['median_pct']:+.2f}% "
            f"(base {base.get('median_pct', 0):+.2f}%)</td><td>{100 * st['up_share']:.0f}% "
            f"(base {100 * base.get('up_share', 0):.0f}%)</td></tr>")


def render(o: dict) -> str:
    parts = [f"<h1>McElligott signals on our data · {E(o['built'])}</h1>",
             f"<p>SPX history from {E(str(o.get('spx_from')))} ({o['n_days']} sessions). Sources: "
             + E(", ".join(f"{k} = {v}" for k, v in o["sources"].items())) + "</p>"]
    if o.get("error"):
        parts.append(f"<p><b>{E(o['error'])}</b></p>")
    for key, title in (("S1", "S1 · skew jumps while SPX is near its high (skew = Cboe SKEW index)"),
                       ("S2", "S2 · biggest projected vol-control buys"),
                       ("S3", "S3 · implied correlation at an extreme low (Cboe COR1M)")):
        t = o.get(key)
        if not t:
            continue
        rows = []
        for k, v in t.items():
            if k.startswith(("spx_", "vix_")) and not k.startswith("vix_base"):
                h = k.split("_")[-1]
                base = t.get(("vix_base_" if k.startswith("vix_") else "base_") + h) or {}
                rows.append(_row(("SPX " if k.startswith("spx") else "VIX ") + h.replace("d", " sessions later"), v, base))
        parts.append(f"<h2>{E(title)}</h2><p>Rule: {E(t['rule'])}. Nomura's claim: {E(t['nomura'])}.</p>"
                     f"<table><tr><th>After</th><th>Events</th><th>Median</th><th>Up share</th></tr>{''.join(rows)}</table>"
                     f"<p class=s>Events: {E(', '.join(t['events'][-20:]))}</p>")
    return ("<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,"
            "initial-scale=1'><title>McElligott signals</title><style>body{font:17px/1.45 system-ui;margin:12px;"
            "max-width:760px;background:#fbfaf7;color:#15212f}table{border-collapse:collapse;width:100%}td,th{padding"
            ":6px 4px;border-bottom:1px solid #ccd;text-align:right}td:first-child,th:first-child{text-align:left}"
            ".s{font-size:14px;color:#445}</style></head><body>" + "".join(parts)
            + "<p class=s>Descriptor, not a signal. Base = every session in the same history.</p></body></html>")


def main() -> None:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    try:
        from trading_intel.clients.cboe import CboeClient

        cboe = CboeClient(timeout=30.0)
    except Exception as exc:  # noqa: BLE001 - DB-only run
        print("cboe client unavailable:", exc)
        cboe = None
    with make_session_factory(get_settings())() as s:
        o = run(s, cboe)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "mcelligott_tests.json").write_text(json.dumps(o, default=str, indent=1), encoding="utf-8")
    (OUT_DIR / "mcelligott_tests.html").write_text(render(o), encoding="utf-8")
    for k in ("S1", "S2", "S3"):
        t = o.get(k) or {}
        spx = {h: t.get(h) for h in t if h.startswith("spx_")}
        print(k, "events", t.get("n_events"), json.dumps(spx))
    print("mcelligott_tests.done", o.get("error") or "ok", OUT_DIR / "mcelligott_tests.html")


if __name__ == "__main__":
    main()
