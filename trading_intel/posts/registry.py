"""The list of posts in code: what each one is and which file makes it (2026-12-20).

WHERE a post goes is NOT decided here. That is the ``post_routes`` table (``send_to`` + ``enabled``), changed with
``python -m trading_intel.scheduler.jobs.posts <post> --to <channel>`` or by asking Claude (MCP ``set_post``).
``first_to`` / ``first_on`` below are only the starting values, used once when a row is created, and as the last
resort when neither the database nor its saved copy can be read.

A NEW POST needs one line here; ``tests/posts/test_posts.py`` fails when a sender in the code has none.
"""
from __future__ import annotations

from dataclasses import dataclass

CHANNELS: tuple[tuple[str, str, str, str], ...] = (
    # name, kind, .env line, note
    ("telegram", "telegram", "TELEGRAM_CHAT_ID", "The Telegram bot chat"),
    ("map", "discord", "DISCORD_VEX_WEBHOOK_URL", "Map pictures and levels"),
    ("signal", "discord", "DISCORD_SIGNALS_WEBHOOK_URL", "Buy / wait / cut signals"),
    ("internal", "discord", "DISCORD_INTERNALS_WEBHOOK_URL", "Daily story read"),
    ("optionflow", "discord", "DISCORD_FLOW_WEBHOOK_URL", "Single-stock option flow"),
    ("volatility", "discord", "DISCORD_IV_WEBHOOK_URL", "Vol and fear cards"),
    ("risk", "discord", "DISCORD_RISK_WEBHOOK_URL", "Risk and breadth alerts, only when one fires"),
    ("schwab", "discord", "DISCORD_WEBHOOK_URL", "Exposure snapshots every 30 minutes"),
    ("image-reads", "discord", "DISCORD_IMAGES_WEBHOOK_URL", "Reads of pictures Mithil shares"),
    ("test", "discord", "DISCORD_TEST_WEBHOOK_URL", "Everything still being tested"),
    ("stocks", "bot", "DISCORD_BOT_TOKEN", "The stock-card bot answers here"),
)


@dataclass(frozen=True)
class Post:
    post: str
    title: str
    what: str
    code: str
    first_to: str = "telegram"
    first_on: bool = True
    runs_in: str = ""            # job names in the NAS tasks; empty = the post's own name
    sender: str = ""             # the name shown on the Discord message
    fixed: bool = False

    @property
    def jobs(self) -> tuple[str, ...]:
        return tuple(x.strip() for x in (self.runs_in or self.post).split(",") if x.strip())


J, S = "trading_intel/scheduler/jobs/", "scripts/"
P = Post
POSTS: tuple[Post, ...] = (
    # ------------------------------------------------------------ started on Discord
    P("map_pictures", "SPX map pictures", "Gamma and vanna map at the open and at 16:00", S + "cvxmap/map_discord.py", "map", runs_in="cvx_replay", sender="trading-intel MAP"),
    P("map_levels", "SPX map levels", "The lines and levels behind the map pictures", S + "cvxmap/map_discord.py", "map", runs_in="cvx_replay", sender="trading-intel MAP levels"),
    P("map_compare", "Map: main vs test", "The main map next to the test map at the same minute, 10:05, 12:05, 14:05 and 15:45", S + "cvxmap/map_compare.py", "map", runs_in="run_cvxmap.sh start", sender="trading-intel MAP test"),
    P("rolloff_card", "Gamma roll-off card", "What gamma is left after each expiry, plus today's 0DTE line by minute", S + "rolloff_card.py", "map", sender="trading-intel roll-off"),
    P("day_plan_card", "SPX day plan card", "Our plan for the day as a picture, with what changed", J + "day_plan.py", "map", runs_in="day_plan, odte_card_report, letters_digest", sender="trading-intel plan"),
    P("vol_rolloff", "Vol-control roll-off", "Which day big old moves drop out, rough fund buying or selling, what turns it", J + "vol_rolloff.py", "map", runs_in="day_plan, vol_rolloff", sender="Vol-control roll-off"),
    P("turn_watch", "Turn watch, top or bottom", "Every top and bottom sign in one card, only when one changes", J + "turn_watch.py", "signal", runs_in="safety_page, turn_watch", sender="Turn watch"),
    P("bottom_watch", "SPX bottom watch", "Watch / wait / buy / cut, only on nights with an event", J + "bottom_watch.py", "signal", sender="SPX bottom watch"),
    P("lowry", "NYSE panic or turn day", "Only on a 90% down day, or when the Lowry turn signal completes", J + "exchange_breadth.py", "signal", runs_in="exchange_breadth", sender="NYSE volume"),
    P("breadth_thrust", "Breadth signal, 700 of 1,000", "Only the day the 5-day average of rising stocks first tops 700", J + "exchange_breadth.py", "risk", runs_in="exchange_breadth", sender="Breadth signal"),
    P("breadth_washout", "Breadth washout, 300 of 1,000", "Only when the 5-day average hits 300 or less in a correction", J + "exchange_breadth.py", "risk", runs_in="exchange_breadth", sender="Breadth washout"),
    P("story", "Daily story read", "What happened, what is behind it, what to watch", J + "one_read.py", "internal", runs_in="one_read", sender="trading-intel story"),
    P("regime_strip", "Market regime score", "Credit / gamma / breadth / vol score, only when it changes", S + "safety_page.py", "internal", runs_in="safety_page", sender="Market regime"),
    P("day_loop", "SPX daily loop", "Tomorrow's plan, today's grade, what we learned", J + "day_loop.py", "internal", sender="SPX daily loop"),
    P("surface_read", "SPX surface read", "Why VIX moved + what to watch (2 cards), then how option prices moved at the same strikes (4 cards)", J + "surface_read.py", "volatility", sender="SPX surface read"),
    P("week_calls", "Weekly + monthly SPX calls", "Sunday: last calls scored, the next three questions locked", J + "week_calls.py", "internal", runs_in="sunday_edition", sender="SPX weekly calls"),
    P("stage_cards", "Weekly stage cards", "Sunday: which way each index, sector and theme is moving, 2 pictures", J + "stage_cards.py", "internal", runs_in="sunday_edition", sender="Stage cards"),
    P("fear_cards", "Weekly fear cards", "11 cards Sunday, 3 Wednesday, a rare stress alert", J + "fear_cards.py", "volatility", runs_in="sunday_edition, data_watch", sender="Fear cards"),
    P("exposure_snap", "Exposure snapshot", "Vanna view for SPX / SPY / QQQ every 30 minutes, 10:00 to 15:30", S + "cvxmap/exposure_snap.py", "schwab", runs_in="run_cvxmap.sh start", sender="trading-intel Exposure"),
    P("flow_alerts_live", "Option flow, live lines", "Big single-stock option trades as they happen", S + "flow_alerts.py", "optionflow", runs_in="whales_feed", sender="Option flow"),
    P("flow_alerts_open", "Option flow, did they open?", "09:32: which of yesterday's trades were new positions", S + "flow_alerts.py", "optionflow", runs_in="whales_feed", sender="Option flow morning"),
    P("flow_alerts_build", "Option flow, building", "16:06: names where positions keep growing", S + "flow_alerts.py", "optionflow", runs_in="whales_feed", sender="Option flow close"),
    # ------------------------------------------------------------ started on Telegram: morning
    P("letters_digest", "Daily brief", "The morning brief with the 0DTE card inside", J + "letters_digest.py"),
    P("jaguar_brief", "Jaguar brief", "Jaguar emails, checked against our tape", J + "jaguar_brief.py"),
    P("odte_card_report", "SPX 0DTE card", "The day's map card, picture and page", S + "odte_card_report.py"),
    P("day_plan", "SPX day plan text", "12:00 and 14:00 plan update", J + "day_plan.py"),
    P("week_map_report", "SPX week and month map", "The week ahead from the morning book", S + "week_map_report.py"),
    P("auction_read", "Auction and options read", "ES / NQ levels before the open", J + "auction_read.py"),
    P("vs_morning_card", "Whole-book gamma card", "VolSignals-style morning picture", S + "vs_morning_card.py"),
    P("oi_am", "Morning OI change", "Who opened what overnight, watchlist", S + "oi_am.py"),
    P("env_trade", "0DTE environment card", "Today's gamma environment and trade type", J + "env_trade.py"),
    P("gex_transition_report", "Quiet-unwind signal", "SPX dealer gamma turning quietly", J + "gex_transition_report.py"),
    P("vol_surface_cm_report", "Vol surface changes", "SPX vol by strike and time, week on week", J + "vol_surface_cm_report.py", runs_in="vol_surface_cm_report, vol_surface_report"),
    P("pos_book", "SPX position book", "Named repeat traders and big lines", J + "pos_book.py"),
    P("earnings_alignment", "Earnings week screen", "Reporters where research and flow agree", J + "earnings_alignment.py"),
    # ------------------------------------------------------------ intraday
    P("es_stream", "Wall absorption alert", "ES holding at an auction level, live", S + "cvxmap/es_stream.py", runs_in="run_cvxmap.sh esup"),
    P("letf_close_live", "Leveraged ETF close flow", "Forced buying or selling into the close", J + "letf_close_live.py"),
    P("daytrade_live", "Day trade tracker", "Breakouts working or failing", S + "daytrade_live.py"),
    P("premarket_probe", "Pre-market option check", "One-time check of the new option hours", S + "cvxmap/premarket_probe.py"),
    # ------------------------------------------------------------ evening
    P("cvx_replay", "Nightly scorecard", "SPX replay: scorecard, full report, video", S + "cvx_replay.py"),
    P("simple_card", "Scorecard re-send", "Re-sends one night's plain scorecard by hand", S + "cvxmap/simple_card.py"),
    P("two_books_card", "SPX two books card", "Today's book against the whole book", S + "two_books_card.py"),
    P("next_day_call", "Next-day call", "Size, trend-day odds and levels for tomorrow", J + "next_day_call.py"),
    P("ai_setups", "AI stock setups", "AI names with a setup tonight", J + "ai_setups.py", runs_in="desk_brief, ai_setups"),
    P("norseman_regime", "Norseman event", "A new market-regime decision point", J + "norseman_regime.py", first_on=False),
    P("norseman_report", "Norseman page", "Divergence page: weekly, or when it turns orange", S + "norseman_report.py"),
    P("safe_buy_report", "Safe for new buying?", "Daily phone card", S + "safe_buy_report.py"),
    P("safety_page", "How safe to trade?", "Safety page and breadth alert", S + "safety_page.py"),
    P("vol_fade", "VIX spike-fade signal", "When a VIX spike is ready to fade", J + "vol_fade.py"),
    P("vol_read_report", "SPX vol read", "Lakha checks and fear release", S + "vol_read_report.py"),
    P("cross_asset_vol_report", "Cross-asset vol board", "19 ETFs: which options are cheap or rich", S + "cross_asset_vol_report.py"),
    P("gamma_split_report", "Why gamma changed", "One line on what moved dealer gamma", S + "gamma_split_report.py"),
    P("tenor_gamma_report", "Gamma by expiry", "Gamma and vega by time to expiry", S + "tenor_gamma_report.py"),
    P("letf_flow_report", "Leveraged ETF flows", "Money into bull funds against bear funds", S + "letf_flow_report.py"),
    P("spx_put_buy_ratio_report", "SPX put buy ratio", "Are people buying or selling SPX puts", S + "spx_put_buy_ratio_report.py"),
    P("sell_gate_report", "0DTE sell gate", "Tomorrow's stop signs for selling premium", S + "sell_gate_report.py"),
    P("macro_rails", "Macro rails", "Credit, bond vol, VIX futures, event gate", S + "macro_rails.py"),
    P("vomma_zomma_report", "Vomma and zomma check", "Where second-order greeks are stretched", S + "vomma_zomma_report.py"),
    P("iv_grid_report", "Cheap / rich IV grid", "IV percentile by name and expiry", S + "iv_grid_report.py"),
    P("vs_flip_score", "Flip score vs VolSignals", "How close our gamma flip is to theirs", S + "vs_flip_score.py"),
    P("vol_divergence_report", "1-day vol divergence", "VIX1D against real moves and gamma", J + "vol_divergence_report.py"),
    P("aggressive_flow_report", "Aggressive options flow", "One standout name per sector", J + "aggressive_flow_report.py"),
    P("dealer_positioning_report", "Dealer positioning", "SPX and SPY greeks by price", S + "dealer_positioning_report.py"),
    P("index_bigtrades_report", "Index big trades", "SPX / SPY / QQQ trades grouped into structures", S + "index_bigtrades_report.py"),
    P("trade_grader", "Trade grader", "Grades one option trade on request", S + "trade_grader.py"),
    P("charm_score", "Charm test", "Nightly: did 0DTE charm call the afternoon? Five versions, 20 days, then a verdict", S + "cvxmap/charm_score.py", "test", runs_in="cvx_replay", sender="trading-intel test"),
    P("repeat_traders", "SPX repeat traders", "Only on news: a new repeat trader, a big strike roll, a day 3x its usual size, or one that stopped", J + "repeat_patterns.py", "test", runs_in="pos_packages, repeat_patterns", sender="SPX repeat traders"),
    P("etf_strength", "ETF strength from option walls", "Only when one of ten ETFs newly turns stronger or weaker, two sessions in a row", J + "wall_strength.py", "test", runs_in="wall_levels", sender="ETF strength"),
    P("goal_board", "Test cockpit goal board", "Nightly score of the test ideas", S + "cvxmap/test_cockpit/goal_board.py"),
    P("health_report", "Test cockpit health", "Weekly health of the test map", S + "cvxmap/test_cockpit/health_report.py"),
    # ------------------------------------------------------------ weekly
    P("sunday_edition", "Sunday edition", "The week in one page", J + "sunday_edition.py"),
    P("mag7_report", "Mag7 options", "Priced moves against real moves", S + "mag7_report.py"),
    P("weekly_swing_dossiers", "Swing earnings dossiers", "One report per name reporting soon", J + "weekly_swing_dossiers.py"),
    P("swing_scorecard_report", "Swing scorecard", "How the swing picks did", J + "swing_scorecard_report.py", runs_in="swing_scorecard_report, swing_scorecard"),
    P("swing_report", "Swing report", "Swing names and setups", J + "swing_report.py"),
    P("iv_tenor_report", "IV by expiry", "Index IV at fixed times to expiry", J + "iv_tenor_report.py"),
    P("watchlist_gex_dex_report", "Watchlist gamma and delta", "Rolling net gamma and delta per name", J + "watchlist_gex_dex_report.py"),
    # ------------------------------------------------------------ switched off 2026-11-05 (the cockpit shows them)
    P("breadth_report", "Market breadth board", "Advance-decline, highs and lows", J + "breadth_report.py", first_on=False),
    P("vol_board_report", "Vol board", "Spot, skew and fixed-strike vol", J + "vol_board_report.py", first_on=False),
    P("sector_report", "Sector report", "Sector lead / lag and fragility", J + "sector_report.py", first_on=False),
    P("flow_report", "End-of-day flow report", "Equity and index option tape", J + "flow_report.py", first_on=False),
    P("eod_vol_report", "End-of-day vol report", "Volatility summary", J + "eod_vol_report.py", first_on=False),
    P("skew_vanna_report", "Skew and vanna report", "SPX skew and dealer vanna", J + "skew_vanna_report.py", first_on=False),
    P("cockpit_report", "Cockpit report", "SPX and SPY dealer positioning page", J + "cockpit_report.py", first_on=False),
    P("vol_regime_report", "Vol regime monitor", "Index vol structure and skew", J + "vol_regime_report.py", first_on=False),
    # ------------------------------------------------------------ system messages
    P("data_watch", "Missing data alarm", "Only when a collector left a gap", J + "data_watch.py"),
    P("tape_health", "SPX tape alarm", "Only when the trade tape has a hole", J + "tape_health.py"),
    P("tas_capture_daemon", "Tape collector alarm", "Only when the tape collector cannot log in", J + "tas_capture_daemon.py", runs_in="run_tas_daemon"),
    P("pos_ledger_full", "Far-dated SPX builds", "New positions building in far expiries", J + "pos_ledger_full.py"),
    P("schwab_token_check", "Schwab login reminder", "When the weekly login is about to end", J + "schwab_token_check.py"),
    P("schwab_login_server", "Schwab login result", "Confirms the phone login", S + "schwab_login_server.py", runs_in="run_schwab.sh"),
    P("backup_db", "Backup alarm", "Only when the nightly backup fails", S + "nas/backup_db.sh", runs_in="backup_db.sh"),
    P("claude_note", "Notes Claude sends", "Sent on request from a chat", "trading_intel/mcp/telegram_tool.py", runs_in="Claude"),
    # ------------------------------------------------------------ listed only
    P("image_reads", "Reads of shared pictures", "Claude posts these by hand from a chat", "none (a chat)", "image-reads", runs_in="Claude", fixed=True),
    P("discord_bot", "Stock-card bot", "A ticker = its options pictures. swing NOW = live daily + 4-hour VWAP tile. swing = the VWAP list. It answers where you ask", S + "discord_bot.py", "stocks", runs_in="run_bot.sh", fixed=True),
)
BY_NAME = {p.post: p for p in POSTS}
BY_SENDER = {p.sender: p.post for p in POSTS if p.sender}
