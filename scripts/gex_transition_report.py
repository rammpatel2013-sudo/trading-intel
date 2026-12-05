"""GEX-Transition Signal report — SPX dealer-gamma "quiet unwind" state → one
self-contained HTML, pushed to Telegram.

Canonical generator + CLI. Mirrors the other ``scripts/*_report.py``: the layout
lives here once (inlined HTML/SVG string), and ``trading_intel.reports.
build_gex_transition`` loads this module's ``build()``.

Takes the cReserve / "Daily GEX Print" backtest as GIVEN — this only *reads
today's state* from the pure state machine in ``market.gex_transition`` (net GEX
EOD via ``get_gamma_history``, CLEAN ATM IV via ``get_iv_tenor``). Descriptor /
research track only (FlashAlpha rule 4) — no signal is emitted.

PHONE RULE: rendered ENTIRELY server-side — every element is a static HTML/SVG
string, no <script>, no CDN — so it opens in Telegram's in-app viewer.

Run:
    python scripts/gex_transition_report.py            # build + push to Telegram
    python scripts/gex_transition_report.py --no-push  # build only
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import structlog

from trading_intel.market.gex_transition import (
    STATE_CONFIRMED,
    STATE_DROP,
    STATE_QUIET,
    STATE_REBUILD,
    compute,
)

log = structlog.get_logger(__name__)

_SYMBOL = "SPX"
_TENOR = 30
_WINDOW = 14  # sessions shown in the strip / charts
_DEFAULT_OUT = (Path(__file__).resolve().parents[1] / "reports") / f"gex_transition_{date.today().isoformat()}.html"

_BLUE = "#2f6df0"
_RED = "#d1495b"
_AMBER = "#e08a1e"
_GREEN = "#2f9e6f"
_GREY = "#93a0b3"
_MUT = "#9aa3b2"

_STATE_META = {
    STATE_QUIET: ("QUIET UNWIND", _RED),
    STATE_CONFIRMED: ("CONFIRMED DROP", _AMBER),
    STATE_DROP: ("GEX DROP", _AMBER),
    STATE_REBUILD: ("REBUILD", _GREEN),
    "base": ("BASE", _GREY),
}


def _meta(state: str) -> tuple[str, str]:
    return _STATE_META.get(state, ("BASE", _GREY))


# ── data ─────────────────────────────────────────────────────────────────────
def _collect(session) -> object:
    from trading_intel.mcp.extra_tools import get_iv_tenor
    from trading_intel.mcp.tools import get_gamma_history

    gamma = get_gamma_history(session, _SYMBOL, days=120).get("rows") or []
    iv = get_iv_tenor(session, symbols=[_SYMBOL], tenor_dte=_TENOR, days=120).get("rows") or []
    return compute(gamma, iv, tenor_dte=_TENOR)


# ── render (2026-12-04: the standard report look, trading_intel/report_pages/gex_transition.py) ──
def _render_html(res) -> str:  # noqa: ANN001
    from trading_intel.report_pages.gex_transition import render

    return render(res)


def build(*, out_path: str | None = None, settings: object = None, session: object = None) -> str:
    """Render the GEX-transition report to one HTML file; return absolute path."""
    from trading_intel.config import get_settings

    settings = settings or get_settings()
    if session is not None:
        res = _collect(session)
    else:
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(settings)() as s:
            res = _collect(s)
    html = _render_html(res)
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
    parser = argparse.ArgumentParser(description="Build the SPX GEX-Transition Signal report.")
    parser.add_argument("--no-push", action="store_true", help="build only; do not push to Telegram")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    from trading_intel.config import get_settings

    settings = get_settings()
    path = build(out_path=args.out, settings=settings)
    print(f"gex_transition report: {path}")
    if not args.no_push:
        from trading_intel.clients.telegram import TelegramClient

        sent = TelegramClient(settings).send_document(path, caption="SPX GEX-Transition Signal")
        print(f"telegram_sent={sent}")


if __name__ == "__main__":
    main()
