"""DSM job wrapper: build the sector lead/lag report and push it to Telegram.

Lets the NAS dispatcher run the report like any collector — the DSM task is
``bash scripts/nas/run_job.sh sector_greeks sector_report`` (collect the SPDRs
from CVForge, then render + push). Report layout lives in
``scripts/sector_report.py`` (loaded via ``reports.build_sector``); this only
adds the Telegram push. Descriptor only (rule 4).

Manual run:
    python -m trading_intel.scheduler.jobs.sector_report
"""
from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)


def _refresh_corr(session, settings) -> None:
    """Fill sector_corr_snapshots for any recent session that has no row. Never stops the report."""
    from trading_intel.scheduler.jobs import sector_corr

    try:
        if session is not None:
            sector_corr.run(session, settings=settings)
            return
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(settings)() as s:
            sector_corr.run(s, settings=settings)
    except Exception as exc:  # noqa: BLE001
        log.error("sector_report.sector_corr_failed", error=str(exc))


def run(session=None, settings=None, *, push: bool = True) -> str:
    """Build the sector report (via reports.build_sector) and push to Telegram. Returns path."""
    from trading_intel.config import get_settings
    from trading_intel.reports import build_sector

    settings = settings or get_settings()
    _refresh_corr(session, settings)  # 2026-12-21: realized sector correlation, any missing session (equity_bars)
    path = build_sector(settings=settings)
    if push:
        from trading_intel.clients.telegram import TelegramClient

        sent = TelegramClient(settings).send_document(
            path, caption="Sector lead/lag + fragility"
        )
        log.info("sector_report.pushed", path=path, telegram_sent=sent)
    return path


def main() -> None:
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    print(f"sector report written: {run()}")


if __name__ == "__main__":
    main()
