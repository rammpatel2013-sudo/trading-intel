"""schwab_check - created 2026-12-03. One-shot "is Schwab working?" test. READ-ONLY, prints no secrets.

Prints (1) whether a weekly login exists and how long it has left, (2) one real market-data quote call for a few
symbols (equity quotes only - no account, order or trading endpoint is touched anywhere in this job).

Run on the NAS:
    sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_job.sh schwab_check
    (output goes to ~/ti_schwab_check.log; EXIT 0 only means the check ran - read the lines it prints)
"""

from __future__ import annotations

import sys

import httpx

SYMBOLS = ["SPY", "AMZN", "TVTX"]


def main(argv: list[str] | None = None) -> int:
    from trading_intel.clients.schwab_auth import SchwabAuth, good_until_text
    from trading_intel.clients.schwab_quotes import get_quotes
    from trading_intel.config import get_settings

    s = get_settings()
    if not s.SCHWAB_APP_KEY:
        print("SCHWAB: app key not set in .env (SCHWAB_APP_KEY / SCHWAB_APP_SECRET empty)")
        return 0
    with httpx.Client() as http:
        auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                          s.SCHWAB_TOKEN_PATH, http=http)
        st = auth.status()
        if not st.has_token:
            print("SCHWAB LOGIN: none yet - do the phone login (docs/SETUP_schwab_phone_login.md)")
            return 0
        print(f"SCHWAB LOGIN: {'EXPIRED' if st.expired else 'ok'}; good until {good_until_text(st.refresh_expires_at)}")
        if st.expired:
            return 0
        q = get_quotes(SYMBOLS, auth=auth, http=http)
    if not q:
        print("SCHWAB QUOTES: nothing came back (see schwab_quotes.* log lines above for the reason)")
        return 0
    for sym in SYMBOLS:
        r = q.get(sym)
        print(f"SCHWAB QUOTE {sym}: " + (f"last {r.get('last')} bid {r.get('bid')} ask {r.get('ask')} close {r.get('close')} at {r.get('ts')}" if r else "missing"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
