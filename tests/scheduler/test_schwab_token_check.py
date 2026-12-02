"""Weekly Schwab login nudge (ADR-010): when to send, what it says."""

from __future__ import annotations

from datetime import datetime, timedelta

from trading_intel.clients.schwab_auth import TokenStatus
from trading_intel.scheduler.jobs.schwab_token_check import decide, message

SUN = datetime(2026, 12, 6, 18, 0)  # a Sunday
WED = datetime(2026, 12, 9, 18, 0)


def _st(left: timedelta) -> TokenStatus:
    return TokenStatus(has_token=True, refresh_expires_at=SUN + left, left=left)


def test_no_token_and_expired():
    assert decide(TokenStatus(has_token=False), WED) == "none"
    assert decide(_st(timedelta(hours=-1)), WED) == "expired"


def test_soon_any_day():
    assert decide(_st(timedelta(hours=29)), WED) == "soon"
    assert decide(_st(timedelta(hours=31)), WED) is None


def test_sunday_weekly_unless_logged_in_today():
    assert decide(_st(timedelta(days=2)), SUN) == "weekly"
    assert decide(_st(timedelta(days=6, hours=23)), SUN) is None  # already did it today
    assert decide(_st(timedelta(days=2)), WED) is None


def test_message_has_link_or_setup_hint():
    st = _st(timedelta(days=2))
    msg = message("weekly", st, "https://cockpit.example.ts.net/schwab/login")
    assert "Weekly Schwab login due" in msg
    assert 'href="https://cockpit.example.ts.net/schwab/login"' in msg
    assert "SCHWAB_CALLBACK_URL" in message("expired", st, "")
