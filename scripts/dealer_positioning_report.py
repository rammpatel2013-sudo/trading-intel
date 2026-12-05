"""Dealer positioning — SPX + SPY gamma / charm / vanna / vega by spot, now vs earlier book.

Production (phone-safe) version of the Cowork ``spx-dealer-positioning`` board:
server-side inline SVG, no <script>, no CDN. For each index root it overlays
today's per-strike book on the book from ``--window`` sessions earlier, both priced
on TODAY's spot ladder (``get_profile(as_of=…, spot_ref=…)``), so the shift in the
curves is positioning change, not spot drift.

Index per-strike chains come from the 08:35 ``index_walls_am`` snapshot (indices
are excluded from the EOD persister), so "earlier book" = that root's snapshot N
sessions back. Calls+/puts− convention — an INFERRED dealer book, not cleared
inventory: read shape, flips and zero-lines, not levels. Descriptor only (rule 4).

Run:
    python scripts/dealer_positioning_report.py            # build + push
    python scripts/dealer_positioning_report.py --no-push
"""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

from sqlalchemy import select

_SYMS = ("SPX", "SPY")
_WINDOW = 5
_GREEKS = ("gamma", "charm", "vanna", "vega")
_TITLES = {
    "gamma": "Gamma ($bn Δ per 1% move)",
    "charm": "Charm ($bn Δ per day)",
    "vanna": "Vanna ($bn Δ per vol-pt)",
    "vega": "Vega ($bn per vol-pt)",
}
_BG, _PANEL, _TXT, _MUT = "#0f1216", "#161b22", "#e6edf3", "#7a8699"
_C1, _C2 = "#4ea1ff", "#7a8699"


def _svg_mod():  # kept for callers that still borrow the old chart helper
    p = Path(__file__).resolve().parent / "skew_vanna_report.py"
    spec = importlib.util.spec_from_file_location("_skew_vanna_svg", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _at(xs, ys, x):
    for i in range(1, len(xs)):
        if xs[i - 1] <= x <= xs[i]:
            t = (x - xs[i - 1]) / ((xs[i] - xs[i - 1]) or 1)
            return ys[i - 1] + t * (ys[i] - ys[i - 1])
    return None


def _collect(session, sym: str) -> dict:
    from trading_intel.mcp.profile_tool import get_profile
    from trading_intel.memory.models import OiChainEod

    now = get_profile(session, sym, n_points=81, greeks=_GREEKS)
    before = None
    if now.get("found"):
        # 2026-11-30 (D1): SPX has two books a day (00:00 AM book + cvx_full, 16:00 EOD) - count DAYS, not ts
        from trading_intel.market.book_days import book_days

        days = book_days(session, sym, _WINDOW + 1)
        if len(days) > _WINDOW:
            d = days[-1]
            before = get_profile(session, sym, n_points=81, greeks=_GREEKS,
                                 as_of=d.date() if hasattr(d, "date") else d, spot_ref=now["spot"])
    return {"now": now, "before": before if before and before.get("found") else None}


def summarize(now: dict, before: dict | None) -> list[dict]:
    """Pure: per-greek value at spot + flip, now vs before."""
    p = now["profiles"]
    grid = [float(x) for x in p["spot_ref"]]
    spot = float(now["spot"])
    out = []
    for g in _GREEKS:
        if g not in p:
            continue
        cur = [float(v) for v in p[g]["all"]]
        row = {"greek": g, "at_spot": _at(grid, cur, spot), "flip": p[g].get("flip"),
               "at_spot_before": None, "flip_before": None}
        if before and g in before["profiles"]:
            prev = [float(v) for v in before["profiles"][g]["all"]]
            row["at_spot_before"] = _at(grid, prev, spot)
            row["flip_before"] = before["profiles"][g].get("flip")
        out.append(row)
    return out


def _f(v, fmt="{:+.2f}"):
    return "—" if v is None else fmt.format(v)


def render(payloads: dict) -> str:
    """2026-12-04: the standard report look (trading_intel/report_style.py). Same books, kit line charts."""
    from trading_intel import report_style as rs

    spx = payloads.get("SPX") or next(iter(payloads.values()), {})
    now0 = spx.get("now") or {}
    rows0 = summarize(now0, spx.get("before")) if now0.get("found") else []
    g0 = next((r for r in rows0 if r["greek"] == "gamma"), None)
    neg = g0 is not None and (g0["at_spot"] or 0) < 0
    title = ("Dealers short gamma at SPX spot" if neg else "Dealers long gamma at SPX spot") if g0 else "Dealer positioning"
    tiles = [(f"{float(now0['spot']):,.0f}" if now0.get("found") else "–", "SPX")]
    for r in rows0:
        if r["greek"] in ("gamma", "vanna", "charm"):
            tiles.append((_f(r["at_spot"]), f"{r['greek']} at spot (was {_f(r['at_spot_before'])})"))
    pill = (f"Gamma flip {_f(g0['flip'], '{:,.0f}')} (was {_f(g0['flip_before'], '{:,.0f}')})", "r" if neg else "g") \
        if g0 else None
    hero = rs.hero(f"Dealer positioning · now vs {_WINDOW} sessions earlier · {date.today():%a %m/%d}", title,
                   tiles[:4], pill)
    secs = []
    for sym, data in payloads.items():
        now, before = data["now"], data["before"]
        if not now.get("found"):
            secs.append(rs.section(sym, "No per-strike book banked.", ""))
            continue
        p = now["profiles"]
        grid = [float(x) for x in p["spot_ref"]]
        rows = summarize(now, before)
        kv = rs.kv((r["greek"], f"at spot <b>{_f(r['at_spot'])}</b> (was {_f(r['at_spot_before'])}) · flip "
                    f"<b>{_f(r['flip'], '{:,.0f}')}</b> (was {_f(r['flip_before'], '{:,.0f}')})") for r in rows)
        body = f'<div class="card">{kv}</div>'
        for g in _GREEKS:
            if g not in p:
                continue
            series = [(f"now {now.get('as_of')}", "b", [float(v) for v in p[g]["all"]])]
            if before and g in before["profiles"]:
                series.append((f"{before.get('as_of')} (prior)", "n", [float(v) for v in before["profiles"][g]["all"]]))
            chart = rs.lines(series, grid, fmt="{:.1f}", zero=True, vline=float(now["spot"]),
                             xfmt=lambda x: f"{x:,.0f}", h=120)
            body += (f'<div class="cap" style="margin:8px 0 0"><b>{_TITLES[g]}</b></div>' + chart) if g == "gamma" \
                else rs.details(_TITLES[g], chart)
        secs.append(rs.section(f"{sym} · spot {float(now['spot']):,.2f}", "Both books priced on today's spot ladder.",
                               body))
    foot = ("Calls + / puts − on the banked per-strike open interest (index chains = 08:35 snapshot): an inferred dealer "
            "book, not cleared inventory - read the shape, zero lines and how they moved. Gamma = $ delta per 1%; charm = "
            "$ delta per day; vanna = $ delta per vol pt; vega = $ per vol pt; all $bn. Descriptor, not a signal.")
    return rs.page("Dealer positioning", hero, secs, foot)


def build(symbols: tuple[str, ...] = _SYMS, *, out_path: str | None = None, settings=None,
          session=None) -> str:
    if session is not None:
        payloads = {s: _collect(session, s) for s in symbols}
    else:
        from trading_intel.config import get_settings
        from trading_intel.memory.db import make_session_factory

        settings = settings or get_settings()

        with make_session_factory(settings)() as sess:
            payloads = {s: _collect(sess, s) for s in symbols}
    out = (Path(out_path) if out_path else (Path(__file__).resolve().parents[1] / "reports") / f"dealer_positioning_{date.today()}.html").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(payloads), encoding="utf-8")
    return str(out)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="SPX/SPY dealer positioning, now vs earlier book.")
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()
    from trading_intel.config import get_settings

    st = get_settings()
    path = build(settings=st)
    if not a.no_push:
        from trading_intel.clients.telegram import TelegramClient

        TelegramClient(st).send_document(path, caption="Dealer positioning — SPX / SPY (now vs prior book)")
    print(f"dealer positioning: {path}")


if __name__ == "__main__":
    main()
