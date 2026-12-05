"""^SPX Volatility Surface Changes — constant-maturity delta-vol board.

Canonical generator + CLI. Reads ``vol_surface_cm`` (today + a prior compare
date, ~weekly) via ``get_vol_surface_cm`` and the pure assembly/read in
``market.vol_surface_cm``. Renders the vol-surface-changes board: the delta×rung
IV grid (heatmap), the weekly vol-CHANGE grid (heatmap), the front-rung skew,
the ATM term structure + forward vol, and the auto READ banner.

The rungs are constant-maturity (7/14/21/30/60/90d) so the horizon rolls forward
on its own and the change is always same-horizon. Exposed via
``trading_intel.reports.build_vol_surface_cm``. Server-side render (no <script>,
no CDN) so it opens in Telegram / on a phone. Descriptor only (FlashAlpha rule 4).

Run:
    python scripts/vol_surface_cm_report.py            # build + push to Telegram
    python scripts/vol_surface_cm_report.py --no-push  # build only
    python scripts/vol_surface_cm_report.py QQQ
"""

from __future__ import annotations

import sys
from pathlib import Path

import structlog

from trading_intel.market.vol_surface_cm import build_view

log = structlog.get_logger(__name__)

_DEFAULT_SYMBOL = "SPX"

_READ_COLOR = {
    "rally-confirmed": "#2fbf71",
    "risk-on": "#2f9fd0",
    "rally-unconfirmed": "#e0a23a",
    "fear": "#e0524a",
    "quiet-slide": "#d1495b",
    "no-read": "#7a8699",
}


# ── data ──────────────────────────────────────────────────────────────────────
def _collect(session, symbol: str):
    from trading_intel.mcp.extra_tools import get_vol_surface_cm

    d = get_vol_surface_cm(session, symbol=symbol, compare_sessions=5)
    if not d.get("found"):
        return None
    return build_view(d.get("rows_now") or [], d.get("rows_prior") or [])


# ── color helpers ─────────────────────────────────────────────────────────────
def _render_html(view, symbol: str) -> str:  # noqa: ANN001
    """2026-12-04: the standard report look (trading_intel/report_pages/vol_surface.py)."""
    from trading_intel.report_pages.vol_surface import render

    return render(view, symbol)


def build(symbol: str = _DEFAULT_SYMBOL, *, out_path: str | None = None, settings: object = None, session: object = None) -> str:
    from trading_intel.config import get_settings

    settings = settings or get_settings()
    sym = symbol.strip().upper()
    if session is not None:
        view = _collect(session, sym)
    else:
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(settings)() as s:
            view = _collect(s, sym)
    html = _render_html(view, sym)
    out = (Path(out_path) if out_path else (Path(__file__).resolve().parents[1] / "reports") / f"vol_surface_cm_{sym}.html").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return str(out)


def main() -> None:
    import argparse

    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    parser = argparse.ArgumentParser(description="Build the CM vol-surface-changes report.")
    parser.add_argument("symbol", nargs="?", default=_DEFAULT_SYMBOL)
    parser.add_argument("--no-push", action="store_true")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    from trading_intel.config import get_settings

    settings = get_settings()
    path = build(args.symbol, out_path=args.out, settings=settings)
    print(f"vol_surface_cm report: {path}")
    if not args.no_push:
        from trading_intel.clients.telegram import TelegramClient

        sent = TelegramClient(settings).send_document(path, caption=f"{args.symbol.upper()} Volatility Surface Changes")
        print(f"telegram_sent={sent}")


if __name__ == "__main__":
    main()
