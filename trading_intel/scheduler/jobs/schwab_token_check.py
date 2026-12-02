"""schwab_token_check - created 2026-12-02. Telegram nudge for the weekly Schwab login (ADR-010).

Schwab's login lasts 7 days and cannot be renewed by code. Mithil logs in from the phone on Sunday
evening (Telegram link -> https://cockpit.tailbb1c89.ts.net/schwab/login -> about 20 s). This job
sends that link:

* Sunday: "weekly login due" - unless he already logged in today (more than 6 days left);
* any day: "expires within 30 h", "expired" or "no login yet".

Silent otherwise. Read-only on the token file; re-running it only re-sends the same nudge.

Run (NAS, DSM task "schwab token check", daily 18:00):
    bash .../scripts/nas/run_job.sh schwab_token_check
    python -m trading_intel.scheduler.jobs.schwab_token_check [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta

import structlog

from trading_intel.clients.schwab_auth import TokenStatus, good_until_text, login_url_from_callback

log = structlog.get_logger(__name__)

SUNDAY = 6
SOON = timedelta(hours=30)
FRESH = timedelta(days=6)  # more than this left = logged in within the last day


def decide(status: TokenStatus, now: datetime) -> str | None:
    """``none`` / ``expired`` / ``soon`` / ``weekly`` - or ``None`` (say nothing)."""
    if not status.has_token:
        return "none"
    if status.expired:
        return "expired"
    if status.left is not None and status.left <= SOON:
        return "soon"
    if now.weekday() == SUNDAY and status.left is not None and status.left < FRESH:
        return "weekly"
    return None


def message(kind: str, status: TokenStatus, login_url: str) -> str:
    until = good_until_text(status.refresh_expires_at)
    head = {
        "none": "🔑 Schwab: no login yet.",
        "expired": f"⛔ Schwab login expired ({until}). Live prices are off.",
        "soon": f"⏰ Schwab login runs out {until}.",
        "weekly": f"🔑 Weekly Schwab login due (current one runs out {until}).",
    }[kind]
    link = (
        f'<a href="{login_url}">Tap to log in</a> - about 20 seconds.'
        if login_url
        else ("Set SCHWAB_CALLBACK_URL to the Tailscale /schwab/callback address.")
    )
    return f"{head}\n{link}"


def main(argv: list[str] | None = None) -> int:
    import httpx

    from trading_intel.clients.schwab_auth import SchwabAuth
    from trading_intel.clients.telegram import TelegramClient
    from trading_intel.config import get_settings
    from trading_intel.timeutils import eastern_now

    ap = argparse.ArgumentParser(prog="schwab_token_check")
    ap.add_argument("--dry-run", action="store_true", help="print the nudge, do not send it")
    a = ap.parse_args(argv)

    s = get_settings()
    with httpx.Client() as http:
        auth = SchwabAuth(
            s.SCHWAB_APP_KEY,
            s.SCHWAB_APP_SECRET.get_secret_value(),
            s.SCHWAB_CALLBACK_URL,
            s.SCHWAB_TOKEN_PATH,
            http=http,
        )
        status = auth.status()
    kind = decide(status, eastern_now())
    until = good_until_text(status.refresh_expires_at)
    log.info("schwab_token_check.done", nudge=kind, good_until=until)
    if kind is None:
        return 0
    text = message(kind, status, login_url_from_callback(s.SCHWAB_CALLBACK_URL))
    if a.dry_run:
        print(text)
    else:
        TelegramClient(s).send_message(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
