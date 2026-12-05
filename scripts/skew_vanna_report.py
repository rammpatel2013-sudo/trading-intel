"""SPX Skew & Vanna report — normalized skew, wing skews, smile shift, dealer vanna.

Production version of the skew/vanna lab (VolSignals framework, see
``market.skew_vanna``). Reads banked ``vol_surface_cm`` (constant-maturity 30d rung)
for the skew panels and two ``get_profile`` books (latest vs ~5 sessions earlier,
same pinned spot grid) for the vanna panel. Server-side inline SVG, no <script>, so
it opens in Telegram / on a phone. Descriptor only (FlashAlpha rule 4).

Run:
    python scripts/skew_vanna_report.py            # build + push to Telegram
    python scripts/skew_vanna_report.py --no-push
"""

from __future__ import annotations

import html
from pathlib import Path

import structlog
from sqlalchemy import select

from trading_intel.market import skew_vanna as sv

log = structlog.get_logger(__name__)

_SYM = "SPX"
_RUNG = 30
_WINDOW = 5
_BG, _PANEL, _TXT, _MUT = "#0f1216", "#161b22", "#e6edf3", "#7a8699"
_C1, _C2, _C3, _C4 = "#e0a23a", "#4ea1ff", "#2fbf71", "#e0524a"
_LABEL_COLOR = {
    "skew-crushed-on-rally": _C3, "skew-crushed": _C3, "skew-bid-on-selloff": _C4,
    "skew-bid-into-rally": _C1, "skew-steady": _MUT, "no-data": _MUT,
}


# ── data ─────────────────────────────────────────────────────────────────────
def _collect(session, sym: str) -> dict:
    from trading_intel.mcp import profile_tool as pt
    from trading_intel.memory.models import OiChainEod, VolSurfaceCM
    from trading_intel.timeutils import is_trading_session

    rows = session.execute(
        select(VolSurfaceCM.ts, VolSurfaceCM.dte, VolSurfaceCM.delta, VolSurfaceCM.side,
               VolSurfaceCM.iv, VolSurfaceCM.spot)
        .where(VolSurfaceCM.symbol == sym, VolSurfaceCM.dte == _RUNG)
        .order_by(VolSurfaceCM.ts)
    ).all()
    dicts = [dict(ts=r.ts, dte=r.dte, delta=r.delta, side=r.side, iv=r.iv, spot=r.spot)
             for r in rows]
    sessions = {d["ts"] for d in dicts if is_trading_session(d["ts"])}
    series = sv.skew_series(dicts, dte=_RUNG, sessions=sessions)
    days = sorted(sessions)
    smile_now = [d for d in dicts if days and d["ts"] == days[-1]]
    smile_prev = [d for d in dicts if len(days) > _WINDOW and d["ts"] == days[-1 - _WINDOW]]

    _G = ("gamma", "charm", "vanna", "vega")
    now = pt.get_profile(session, sym, n_points=81, greeks=_G)
    before = None
    if now.get("found"):
        # 2026-11-30 (D1): SPX has two books a day (00:00 AM book + cvx_full, 16:00 EOD) - count DAYS, not ts
        from trading_intel.market.book_days import book_days

        ts_days = book_days(session, sym, _WINDOW + 1)
        if len(ts_days) > _WINDOW:
            before = pt.get_profile(session, sym, n_points=81, as_of=ts_days[-1],
                                    spot_ref=now["spot"], greeks=_G)
    return {"series": series, "read": sv.skew_read(series, window=_WINDOW),
            "smile_now": smile_now, "smile_prev": smile_prev,
            "vanna": sv.vanna_read(now, before)}


# ── svg helpers (kept: scripts/dealer_positioning_report.py draws with _line_svg) ──────────────────────────────────────────────────────────────
def _scale(v, lo, hi, a, b):
    return a if hi == lo else a + (v - lo) * (b - a) / (hi - lo)


def _line_svg(series: list[tuple[str, str, list]], xs: list, *, w=560, h=220, y_fmt="{:.2f}",
              zero=False, vline=None, x_fmt=None, right=None) -> str:
    """Multi-line chart. series=[(label,color,ys)], optional right=(label,color,ys) 2nd axis."""
    pad_l, pad_r, pad_t, pad_b = 46, 46 if right else 12, 12, 26
    ys_all = [y for _, _, ys in series for y in ys if y is not None]
    if zero:
        ys_all.append(0.0)
    if not ys_all or len(xs) < 2:
        return '<div class="mut">not enough history yet</div>'
    lo, hi = min(ys_all), max(ys_all)
    span = (hi - lo) or 1.0
    lo, hi = lo - 0.08 * span, hi + 0.08 * span
    xn = [_scale(i, 0, len(xs) - 1, pad_l, w - pad_r) for i in range(len(xs))] \
        if not isinstance(xs[0], (int, float)) else \
        [_scale(x, xs[0], xs[-1], pad_l, w - pad_r) for x in xs]
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img">']
    for k in range(5):
        yv = lo + (hi - lo) * k / 4
        yy = _scale(yv, lo, hi, h - pad_b, pad_t)
        out.append(f'<line x1="{pad_l}" x2="{w-pad_r}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#222a35"/>'
                   f'<text x="{pad_l-4}" y="{yy+4:.1f}" fill="{_MUT}" font-size="10" text-anchor="end">{y_fmt.format(yv)}</text>')
    if zero and lo < 0 < hi:
        yz = _scale(0, lo, hi, h - pad_b, pad_t)
        out.append(f'<line x1="{pad_l}" x2="{w-pad_r}" y1="{yz:.1f}" y2="{yz:.1f}" stroke="{_MUT}" stroke-dasharray="4 3"/>')
    for label, color, ys in series:
        pts = [f"{xn[i]:.1f},{_scale(y, lo, hi, h-pad_b, pad_t):.1f}" for i, y in enumerate(ys) if y is not None]
        dash = ' stroke-dasharray="5 4"' if label.endswith("(prior)") else ""
        out.append(f'<polyline fill="none" stroke="{color}" stroke-width="2"{dash} points="{" ".join(pts)}"/>')
    if right:
        _, rc, rys = right
        rv = [y for y in rys if y is not None]
        if rv:
            rlo, rhi = min(rv), max(rv)
            pts = [f"{xn[i]:.1f},{_scale(y, rlo, rhi, h-pad_b, pad_t):.1f}" for i, y in enumerate(rys) if y is not None]
            out.append(f'<polyline fill="none" stroke="{rc}" stroke-width="1.2" opacity="0.7" points="{" ".join(pts)}"/>')
            for yv in (rlo, rhi):
                yy = _scale(yv, rlo, rhi, h - pad_b, pad_t)
                out.append(f'<text x="{w-pad_r+4}" y="{yy+4:.1f}" fill="{rc}" font-size="10">{yv:,.0f}</text>')
    if vline is not None and isinstance(xs[0], (int, float)):
        xv = _scale(vline, xs[0], xs[-1], pad_l, w - pad_r)
        out.append(f'<line x1="{xv:.1f}" x2="{xv:.1f}" y1="{pad_t}" y2="{h-pad_b}" stroke="{_TXT}" stroke-dasharray="2 3"/>'
                   f'<text x="{xv+3:.1f}" y="{pad_t+10}" fill="{_TXT}" font-size="10">spot</text>')
    idx = [0, len(xs) // 2, len(xs) - 1]
    for i in idx:
        lab = x_fmt(xs[i]) if x_fmt else str(xs[i])
        out.append(f'<text x="{xn[i]:.1f}" y="{h-8}" fill="{_MUT}" font-size="10" text-anchor="middle">{html.escape(lab)}</text>')
    out.append("</svg>")
    leg = " ".join(f'<span class="k" style="background:{c}"></span>{html.escape(l)}' for l, c, _ in series)
    if right:
        leg += f' <span class="k" style="background:{right[1]}"></span>{html.escape(right[0])} (right axis)'
    return "".join(out) + f'<div class="legend">{leg}</div>'


# ── render (2026-12-04: the standard report look, trading_intel/report_pages/skew_vanna.py) ──
def _render(data: dict, sym: str) -> str:
    from trading_intel.report_pages.skew_vanna import render

    return render(data, sym)


def build(symbol: str = _SYM, *, out_path: str | None = None, settings: object = None,
          session: object = None) -> str:
    from trading_intel.config import get_settings

    settings = settings or get_settings()
    sym = symbol.strip().upper()
    if session is not None:
        data = _collect(session, sym)
    else:
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(settings)() as s:
            data = _collect(s, sym)
    out = (Path(out_path) if out_path else (Path(__file__).resolve().parents[1] / "reports") / f"skew_vanna_{sym}.html").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(_render(data, sym), encoding="utf-8")
    return str(out)


def main() -> None:
    import argparse

    p = argparse.ArgumentParser(description="Build the SPX skew & vanna report.")
    p.add_argument("symbol", nargs="?", default=_SYM)
    p.add_argument("--no-push", action="store_true")
    p.add_argument("--out", default=None)
    a = p.parse_args()
    from trading_intel.config import get_settings

    settings = get_settings()
    path = build(a.symbol, out_path=a.out, settings=settings)
    print(f"skew_vanna report: {path}")
    if not a.no_push:
        from trading_intel.clients.telegram import TelegramClient

        print("telegram_sent=",
              TelegramClient(settings).send_document(path, caption=f"{a.symbol.upper()} Skew & Vanna"))


if __name__ == "__main__":
    main()
