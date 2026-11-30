"""Net drift page (created 2026-11-25) -> scripts/cvxmap/data/net_drift.html (http://192.168.1.211:8899/net_drift.html).

One panel per symbol (SPX, QQQ, SPY): running call $ (green) and put $ (red) bought minus sold, 0DTE OTM, spot
(grey, right axis), bullish-contracts bars below, divergence marks (^ bull / v bear). Inline SVG, phone first.
Reads tas_prints (+ Convex flowchart_15s line when banked) through trading_intel.flow.net_drift. Stores nothing.

    python scripts/net_drift_page.py [--day 2026-11-25] [--symbols SPX,QQQ,SPY] [--out path]
"""

from __future__ import annotations

import argparse
import html
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from trading_intel.flow.net_drift import _minutes, net_drift  # noqa: E402

OUT = ROOT / "scripts" / "cvxmap" / "data" / "net_drift.html"
W, H, HB, PAD = 640, 230, 60, 46
GREEN, RED, GREY, BLUE = "#2e9e4f", "#d64541", "#8a8f98", "#3b6fd8"


def _fmt_usd(x: float) -> str:
    a = abs(x)
    s = f"{a / 1e9:.2f}B" if a >= 1e9 else f"{a / 1e6:.2f}M" if a >= 1e6 else f"{a / 1e3:.0f}K"
    return ("-" if x < 0 else "+") + "$" + s


def panel_svg(res: dict) -> str:
    rows = res["series"]
    if not rows:
        return "<p class='muted'>No prints for this day.</p>"
    t0, t1 = _minutes(rows[0]["minute"]), max(_minutes(rows[-1]["minute"]), _minutes(rows[0]["minute"]) + 1)
    vals = [r["call"] for r in rows] + [r["put"] for r in rows] + [0.0]
    lo, hi = min(vals), max(vals)
    if hi - lo < 1:
        hi = lo + 1
    sp = [r["spot"] for r in rows if r["spot"] is not None]
    slo, shi = (min(sp), max(sp)) if sp else (0, 1)
    if shi - slo < 1e-9:
        shi = slo + 1

    def X(m: str) -> float:
        return PAD + (_minutes(m) - t0) / (t1 - t0) * (W - 2 * PAD)

    def Y(v: float) -> float:
        return 10 + (hi - v) / (hi - lo) * (H - 20)

    def YS(v: float) -> float:
        return 10 + (shi - v) / (shi - slo) * (H - 20)

    def line(key: str, col: str, yf, width: float = 2.0) -> str:
        pts = " ".join(f"{X(r['minute']):.1f},{yf(r[key]):.1f}" for r in rows if r[key] is not None)
        return f"<polyline fill='none' stroke='{col}' stroke-width='{width}' points='{pts}'/>"

    g = [f"<line x1='{PAD}' x2='{W - PAD}' y1='{Y(0):.1f}' y2='{Y(0):.1f}' stroke='#ccc' stroke-dasharray='3 3'/>"]
    g.append(line("spot", GREY, YS, 1.4))
    g.append(line("call", GREEN, Y))
    g.append(line("put", RED, Y))
    cx = res.get("convex") or []
    if cx:
        cvals = [c for r in cx for c in (r["call"], r["put"]) if c is not None]
        if cvals:
            clo, chi = min(cvals + [0]), max(cvals + [0])
            chi = chi if chi - clo > 1 else clo + 1

            def YC(v: float) -> float:
                return 10 + (chi - v) / (chi - clo) * (H - 20)

            for key, col in (("call", GREEN), ("put", RED)):
                pts = " ".join(f"{X(r['minute']):.1f},{YC(r[key]):.1f}" for r in cx
                               if r[key] is not None and t0 <= _minutes(r["minute"]) <= t1)
                g.append(f"<polyline fill='none' stroke='{col}' stroke-width='1' stroke-dasharray='4 3' "
                         f"opacity='.6' points='{pts}'/>")
    for d in res["divergences"]:
        x, y = X(d["minute"]), YS(d["spot"]) if d["spot"] is not None else H / 2
        up = d["kind"] == "bull_div"
        g.append(f"<text x='{x:.1f}' y='{(y + 16) if up else (y - 6):.1f}' fill='{GREEN if up else RED}' "
                 f"font-size='14' text-anchor='middle'>{'▲' if up else '▼'}</text>")
    for v in (lo, hi):
        g.append(f"<text x='4' y='{Y(v) + 4:.1f}' font-size='10' fill='#555'>{_fmt_usd(v)}</text>")
    for v in (slo, shi):
        g.append(f"<text x='{W - 4}' y='{YS(v) + 4:.1f}' font-size='10' fill='{GREY}' text-anchor='end'>{v:,.2f}</text>")
    for hm in ("09:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30"):
        if t0 <= _minutes(hm) <= t1:
            g.append(f"<text x='{X(hm):.1f}' y='{H + 2}' font-size='10' fill='#777' text-anchor='middle'>{hm}</text>")
    top = f"<svg viewBox='0 0 {W} {H + 6}' width='100%'>{''.join(g)}</svg>"
    mx = max(1, max(abs(r["net_contracts"]) for r in rows))
    bars = []
    bw = max(1.0, (W - 2 * PAD) / max(1, (t1 - t0)) * 0.9)
    for r in rows:
        v = r["net_contracts"]
        hgt = abs(v) / mx * (HB / 2 - 2)
        y = HB / 2 - hgt if v > 0 else HB / 2
        bars.append(f"<rect x='{X(r['minute']):.1f}' y='{y:.1f}' width='{bw:.1f}' height='{hgt:.1f}' "
                    f"fill='{GREEN if v > 0 else RED}'/>")
    bot = (f"<svg viewBox='0 0 {W} {HB}' width='100%'><line x1='{PAD}' x2='{W - PAD}' y1='{HB / 2}' "
           f"y2='{HB / 2}' stroke='#ddd'/>{''.join(bars)}</svg>")
    return top + bot


def render(results: list[dict], day: date) -> str:
    cards = []
    for r in results:
        lean = r.get("lean") or "-"
        col = GREEN if lean == "bullish" else RED if lean == "bearish" else GREY
        spot_txt = f"{r['spot']:,.2f}" if r.get("spot") else "-"
        divs = ", ".join(f"{d['minute']} {'bull' if d['kind'] == 'bull_div' else 'bear'}" for d in r["divergences"])
        cards.append(
            f"<section><h2>{html.escape(r['symbol'])} <span style='color:{col}'>{lean}</span></h2>"
            f"<p class='kpi'><b style='color:{GREEN}'>Calls {_fmt_usd(r['calls_usd'])}</b> · "
            f"<b style='color:{RED}'>Puts {_fmt_usd(r['puts_usd'])}</b> · spot {spot_txt} · to {r['until'] or '-'}</p>"
            f"{panel_svg(r)}<p class='muted'>Divergence starts: {html.escape(divs) or 'none'}"
            f"{' · dashed = Convex flowchart (own scale)' if r.get('convex') else ''}</p></section>"
        )
    return (
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,"
        "initial-scale=1'><title>Net drift</title><style>body{font-family:system-ui,sans-serif;margin:12px;"
        "max-width:760px}h1{font-size:20px}h2{font-size:17px;margin:18px 0 4px}.kpi{margin:2px 0 6px}"
        ".muted{color:#777;font-size:12px}section{border-top:1px solid #eee}</style></head><body>"
        f"<h1>Net drift · {day.isoformat()}</h1><p class='muted'>Running option premium bought minus sold "
        "(aggressor side), same-day expiry, OTM at the print. Green = calls, red = puts, grey = spot (right "
        "axis). Bars = bullish contracts per minute (calls bought + puts sold minus the reverse). ▲ = price "
        "falling while calls are bought and puts sold (30 min); ▼ = the mirror. Descriptive, not a signal. "
        "Our tape keeps prints from $5k (SPX/QQQ/SPY).</p>" + "".join(cards) + "</body></html>"
    )


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.timeutils import eastern_today

    ap = argparse.ArgumentParser(prog="net_drift_page")
    ap.add_argument("--day")
    ap.add_argument("--symbols", default="SPX,QQQ,SPY")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    day = date.fromisoformat(a.day) if a.day else eastern_today()
    with make_session_factory(get_settings())() as s:
        results = [net_drift(s, sym.strip(), day) for sym in a.symbols.split(",") if sym.strip()]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(results, day), encoding="utf-8", newline="\n")
    leans = ", ".join(f"{r['symbol']} {r['lean']}" for r in results)
    print(f"net_drift_page: {out} ({leans})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
