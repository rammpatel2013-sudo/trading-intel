"""SPX Vol-Regime & Skew Monitor — index vol-structure trend grid + detail → one
self-contained HTML, pushed to Telegram.

Canonical generator + CLI. Reproduces the CBOE skew/vol read from banked tables:
``get_index_skew`` (25Δ skew, CBOE SKEW, SDEX, VVIX, corr/dispersion, tail-hedge),
``get_iv_tenor`` (SPX/QQQ/SPY 15/25Δ wings, 1M/3M), ``get_vix`` (term + VRP).

Leads with a TREND-CHART grid (read the slope before a signal fires), then KPI
tiles, the skew-collapse table, cross-asset convexity, the VIX term curve, the
vol-of-vol/corr/tails table, and the CBOE-coverage map. Descriptor only (rule 4).

PHONE RULE: rendered ENTIRELY server-side (no <script>, no CDN).

Run:
    python scripts/vol_regime_report.py            # build + push to Telegram
    python scripts/vol_regime_report.py --no-push  # build only
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import structlog

log = structlog.get_logger(__name__)

_DEFAULT_OUT = (Path(__file__).resolve().parents[1] / "reports") / f"vol_regime_{date.today().isoformat()}.html"
_WIN = 20  # trend window (trading days)
_RED = "#d1495b"
_AMBER = "#e08a1e"
_PURPLE = "#7c5cff"
_TEAL = "#2f9e6f"
_BLUE = "#2f6df0"
_MUT = "#9aa3b2"


# ── data ─────────────────────────────────────────────────────────────────────
def _collect(session) -> dict:
    from trading_intel.mcp.extra_tools import get_index_skew, get_iv_tenor, get_vix

    skew = get_index_skew(session, days=60).get("rows") or []
    vix = get_vix(session, days=45).get("rows") or []
    ivt = get_iv_tenor(session, symbols=["SPX", "QQQ", "SPY"], tenor_dte=30)
    return {"skew": skew, "vix": vix, "iv_rows": ivt.get("rows") or [], "iv_latest": ivt.get("latest") or []}


def _render_html(data: dict) -> str:
    """2026-12-04: the standard report look (trading_intel/report_pages/vol_regime.py)."""
    from trading_intel.report_pages.vol_regime import render

    return render(data)


def build(*, out_path: str | None = None, settings: object = None, session: object = None) -> str:
    """Render the vol-regime monitor to one HTML file; return absolute path."""
    from trading_intel.config import get_settings

    settings = settings or get_settings()
    if session is not None:
        data = _collect(session)
    else:
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(settings)() as s:
            data = _collect(s)
    html = _render_html(data)
    out = (Path(out_path) if out_path else _DEFAULT_OUT).resolve()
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
    parser = argparse.ArgumentParser(description="Build the SPX Vol-Regime & Skew Monitor.")
    parser.add_argument("--no-push", action="store_true", help="build only; do not push to Telegram")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    from trading_intel.config import get_settings

    settings = get_settings()
    path = build(out_path=args.out, settings=settings)
    print(f"vol_regime report: {path}")
    if not args.no_push:
        from trading_intel.clients.telegram import TelegramClient

        sent = TelegramClient(settings).send_document(path, caption="SPX Vol-Regime & Skew Monitor")
        print(f"telegram_sent={sent}")


if __name__ == "__main__":
    main()
