# ADR-010: Schwab un-parked for live quotes - weekly login from the phone

- Date: 2026-12-02 (Mithil: "7 day reminder kill me", "option B", "can i do it 100% from phone")
- Status: accepted
- Context: the planned watchlist chart viewer needs a live last price and 1-minute bars with full
  consolidated volume (VWAP). Schwab market data is free with the existing brokerage account and was
  already in the vendor set (config `SCHWAB_*`, marked PARKED). The blocker was the login: Schwab's
  refresh token lasts 7 days, and code cannot renew it - only a browser login issues a new one. The
  May 2026 laptop setup also re-prompted daily (token file saved next to the wrong working directory),
  and the login needed the laptop because the callback was `https://127.0.0.1`.
- Decision:
  1. **Schwab = live-quote / intraday-bar source** (no new vendor; un-parked). Convex stays the options
     source. All Schwab calls stay in `trading_intel/clients/` (rule 1), plain httpx, no schwabdev.
  2. **Login runs on the NAS behind Tailscale.** `scripts/schwab_login_server.py` (container
     `schwab-login`, `scripts/nas/run_schwab.sh`, 127.0.0.1:8182 on the NAS) is published by
     `tailscale serve` at `https://cockpit.tailbb1c89.ts.net/schwab`. The Schwab app's callback is
     `.../schwab/callback`. Tailnet only - never the LAN or the internet. One-time `state` per login,
     the login code never written to a log, token file owner-only in `secrets/`.
  3. **Sunday 18:00 Telegram nudge** (`scheduler/jobs/schwab_token_check.py`, DSM task daily 18:00):
     weekly on Sunday unless already done that day; any day when under 30 h are left or it lapsed.
     Logging in Sunday evening keeps the 7-day window clear of the trading week.
  4. **No stored brokerage password, no scripted browser login.** It would put the Schwab password in a
     file and still break on 2FA.
- Consequences: one ~20 s phone login a week; the laptop can be off. If the NAS or Tailscale is down at
  login time the old token keeps working until it lapses (the 30 h nudge is the backstop). Changing the
  callback on the Schwab app can send the app back to review for a few days - keep `https://127.0.0.1`
  registered alongside the new callback while it clears.
