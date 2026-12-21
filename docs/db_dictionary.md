# Database dictionary — trading-intel

Written 2026-11-19 (DB foundation wave A1) from the 2026-11-14 schema contract and the live-DB check
of 2026-11-15. `tests/test_db_dictionary.py` fails when an ORM table has no row here, or a row names
a table the ORM no longer has — add the row in the same ship as the migration.

Kind: raw · raw† = our math on a live pull not stored in full (can't rebuild — treat as raw) ·
derived (rebuildable) · LLM · report · retired (writer stopped, table kept for history).

## Rules for every NEW table / column

1. One owner table per concept — reuse it, add columns or a view; never copy data into a new table.
2. Natural key enforced as PK or UNIQUE (`NULLS NOT DISTINCT` when a key column can be NULL).
3. Writers upsert `ON CONFLICT` on the natural key, so jobs are re-runnable.
4. Daily time key = `date` (DATE, US session date, Eastern).
5. Intraday `ts` = naive Eastern wall-clock, written only via `timeutils.eastern_now()` /
   `eastern_today()`. Never `datetime.now()`, `utcnow()` or `date.today()` — NAS containers run UTC.
   `tests/test_clock_rules.py` enforces this.
6. `ingested_at` on new tables, Eastern, via `eastern_now()`.
7. Late/revised data keeps `available_date` — no look-ahead.
8. `symbol` uppercase, no prefix (`SPX`, not `^SPX`); option root in `root` (`SPXW`). Option
   contracts are keyed by the 21-char OCC symbol; vendor ids are stored beside it (A2).
9. `source` column wherever more than one vendor can fill a table.
10. Units in column names when not obvious (`_usd`, `_pct`, `_shares`); IV as decimal;
    + gamma = dealers long.
11. Raw is never dropped.
12. Alembic only (hand-written, never `--autogenerate`), one migration per ship, working downgrade.
    After each migration ship run `python scripts/schema_drift.py` (report only).

13. ONE derived row per symbol per session: `compass_daily` (CLAUDE.md hard rule 8). Per-name daily numbers we
    compute are columns there (compass/enrich.py), never a new per-symbol daily table and never a copy.
    `tests/test_db_rules.py` enforces rules 1, 2, 6, 12, 13 + kind/source here (ratchet: listed legacy tables
    may only shrink). Audit + fix list: project doc `claude/db-foundation-audit-20261122.md`.

Every scheduled job run is logged to `pipeline_runs` by `python -m trading_intel.scheduler.track <job>`
(what `scripts/nas/run_job.sh` calls).

Known type drift (report 2026-11-19, not fixed — renaming/retyping costs more than it buys):
`greeks_chain.ts`, `greeks_snapshots.ts`, `signals.ts`, `documents.ingested_at` are `timestamptz`
in the DB but naive in the ORM; the server TimeZone is UTC. `documents.ingested_at` now writes an
aware UTC instant. `themes.scope` is VARCHAR in the DB, Enum in the ORM.

## Tables (103)

### Options chains and greeks

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `oi_chain_eod` | contract per day (~180 DTE wide; SPX `cvx_full*` = every expiry ±50% + signed day volume vol_buy/vol_sell/val_buy/val_sell, 2026-11-21; 2026-12-10: a stock's adjusted-root contracts (MOD1 next to MOD) go under source `adj_<source>` so they no longer overwrite the plain contract - readers' `convex%` filters skip them, greeks/roots.py); 2026-12-12: optionsdata.ai full chain (every expiry, every strike) under source `od_full:<root>` (root kept apart: SPX AM vs SPXW PM), ts = the session close, from the ONE loader od_chain_load - readers of all roots use `od_full%` | symbol+ts+source+expiry+strike+cp | `ts` timestamp | oi_chain_eod | Convex | raw; kept 365 days (`cvx_full*` kept) |
| `oi_chain_daily` | symbol per day: OI, volume, walls, ATM IV | symbol+ts | `ts` date | oi_chain_daily | from oi_chain_eod | derived |
| `wall_levels` | THE owner table for call / put walls (0106, 2026-12-11): per name x book day x book kind ('am' / 'eod') x DTE window (0, 7, 30, 60): call wall, put wall, their gamma-OI, the magnet (biggest strike either side), spot, matched OI removed; 0107 (2026-12-12) basis + matched_call_wall / matched_put_wall. One definition (greeks/wall_def.py): official = raw OI + today's volume, the matched same-strike call/put OI view beside it (sensitivity, not proof of boxes; rows before 12/12 hold the 12/11 matched rule), call wall at or above spot, put wall at or below | symbol+ts+book+dte_max | `ts` date (book day); `ingested_at` Eastern | wall_levels (nightly, after oi_chain_daily) | from oi_chain_eod (newest convex book per name) | derived |
| `pull_coverage` | What each vendor pull holds (0108, 2026-12-12, Single Definition Plan stage 5): per source x symbol x pull stamp - expiries loaded vs listed, first / last expiry, strike span and % of spot, rows. Read by data_watch's coverage check (SPX / SPY / QQQ full chain: no more than 1 listed expiry missing, strikes to +-20%), never drawn on the map | source+symbol+ts | `ts` = the session close the pull belongs to (Eastern); `ingested_at` Eastern | od_chain_load (end of od_nightly 16:20) | optionsdata.ai full-chain files (the ONE loader) | derived |
| `od_chain_snap` | The live optionsdata.ai near chain every 15 minutes (0109, 2026-12-12, Mithil "database also key"): per pull stamp x symbol x root x expiry x strike, call and put side by side - OI, volume, IV, mid, vendor gamma. +-10% of spot, expiries to 60 days. Inputs only: house greeks come from trading_intel/greeks/defs.py. Every minute of the same pull is also kept on disk in scripts/cvxmap/data/od_near/YYYYMMDD.ndjson.gz (never deleted) | ts+symbol+root+expiry+strike | `ts` = the pull minute (Eastern, naive) | od_near.py (cvxmap-odnear, 09:25-16:05; OD_SNAP_EVERY_MIN, default 15) | optionsdata.ai live chain | raw |
| `sd_levels` | The house-definition map numbers every minute (0109, 2026-12-12, decision 4 "map numbers also saved to the DB"): per minute x symbol x book (0dte / week / month / all) - gamma flip (official crossing inside 3 expected moves), edge + zone flags, vanna zero, max gamma level, GEX at spot, gross, expected move, IV used, sessions to the horizon ; 2026-12-13 books `pg_orig` / `pg_std` = the cockpit page's own SPX levels per 15-min slot (main MAP = "Original" / test standard: gamma zero and vanna zero nearest spot, into-the-close pin in max_gamma), from the nightly replay read-outs; 2026-12-19 book `0dte_p945` = the 9:45 plan: the 0DTE book + IV held fixed at the first pass after 09:45, clock moved forward - vanna_zero every 5 minutes to 15:50 (ts = the minute the point is FOR, note = when it was made, spot = spot then); 2026-12-20 (0116, vanna regime, Mithil 12/20 05:12) vex_near_bn / vex_all_bn / vex_near_oi / vex_c|p_near|all_bn (house VEX $bn per IV pt, near = settles 1-8 days, OI weight, naive sign), chex_* the same for charm ($bn per day), gex_calls_bn / gex_puts_bn (size of each side, $bn per 1%), oi_near / oi_all, iv_7d / iv_30d (D8 ATM IV) - filled ONLY by trading_intel/greeks/vanna_regime.py: on book `all` each minute (sd_live) and on book `am835` = one row per session from the 08:35 SPX book (ts = that day 08:35; scheduler/jobs/vanna_regime_am.py, back-filled 7/28; intraday back-fill 12/01-12/19 from the stored 30-minute greeks_chain pulls) | ts+symbol+book | `ts` = the minute (Eastern, naive) | sd_live.py (cvxmap-sdlive); pg_* books: health_report.py (cvxmap-testbot, 23:30); am835 book: index_walls_am step vanna_regime_am (08:35) | od_near + live.json + last night's od_full far legs; pg_*: data/test/replay read-outs | derived |
| `price_source_age` | The delay log of every live price source (0110, 2026-12-12, D18 price names; Mithil "need to know ... how delay quote is"): per minute x source (schwab / cvforge / od) x name - calls answered / failed, median and max age in seconds (our clock minus the source's own timestamp) | ts+source+symbol | `ts` = the minute (Eastern, naive) | price_feed.py (cvxmap-price) | Schwab quotes, CVForge FMP quote, optionsdata.ai forward | raw |
| `greeks_chain` | contract per snapshot (+ option root, underlying price, day VWAP / close; 2026-12-10: chain_snapshot writes a stock's adjusted-root contracts as source `adj_convex` with their root (MOD1) - before that they could overwrite the plain contract under root ''; cvforge_bank readers keep the plain root, greeks/roots.py) | symbol+ts+source+root+expiry+strike+cp | `ts` timestamptz | chain_snapshot, chain_bank (source cvforge_bank, hourly 10:05–16:05, ~1,550 names), focus_live (source convex_focus, every 5 min, up to 4 focus names, first 4 expiries), chain_bank_min (source convex_min, 0082: SPX/SPY/QQQ same-day expiry ±20 strikes every minute + the whole Convex minute pull, 0–36 days ±4.2%, every 30 min; adds bid / ask / vol_buy / vol_sell); es_stream (source od_min, 2026-12-10: NDX + NDXP nearest two expiries within ±5% of the forward every 5 min - OI, today's volume, gamma, IV, bid / ask; the live Auction tab's NDX levels) | Convex; CVForge; optionsdata.ai (od_min) | raw; no prune yet (13 GB + ~1.5 GB/day from the chain bank; convex_min ≈ 0.25M rows / ~60 MB a day) |
| `greeks_snapshots` | symbol per snapshot: GEX/DEX/VEX/CHEX totals (+ cvforge_bank rows: IV30/IV60/IV90, term, 25Δ skew at 30 and 60 days (0088), call/put OI + $ premium; from 2026-12-11 (chain_bank.ATM_PAIR_SINCE) the ATM behind IV30/60/90 = call/put PAIR average per strike, before = strike average - thin names step at that date; from 2026-12-10 plain option root only) | symbol+ts+source | `ts` timestamptz | greeks_snapshot, index_greeks_snapshot, sector_greeks, chain_bank (hourly), focus_live (convex_focus, every 5 min) | Convex; CVForge for sector ETFs | raw† |
| `compass_daily` | name per session: THE one per-name daily read — Compass read (sigma-move, HV, IV30 + rank, carry, term, skew, %B, dark short ratio, $ premium, walls) + volume shelves (vp_*, 0075) + dollar volume and its rank (dv_*) + signed option tape (tas_*) + the session auction from bars_1m (VWAP ± σ, POC / VAH / VAL, initial balance, day type, open/close vs value, poor high/low; 0076, was auction_daily) + factor-model style exposures fx_momentum..fx_growth and the own move fx_resid (0078, was equity_stock_factors) + scanner hits incl. convexity flags cx_up/cx_down/cx_rich/cx_avoid + the all-stock technical study tc_* (Ripster 5/12 + 34/50 clouds daily/weekly, MA slopes, Fibonacci, 20-day breaks, setup label; 0086 batch5 - every stock with equity_bars, so most such rows have grp NULL) + skew board (0088): skew25_60 / skew_rank60 / iv60 / skew_pct / opt_vol20 / opt_oi / skew_src ('bank' nightly, 'hist' = one-time 1-year history rows, grp NULL, only iv30 / iv60 / skew25 / skew25_60 filled, never over a bank value) + stage scan (0089, 2026-12-02): sa_w / sa_d (our 0-10 stage score, weekly / daily) / sa_stage (2A, 2, 2B, 2B-, 3, 4A, 4, 4B, 1, 1/3) / sa_mrs (weekly Mansfield RS vs SPY, %) / sa_next (price that changes the stage) for every liquid NYSE + Nasdaq stock and (2026-12-03) the Stages-page ETFs (grp NULL outside the Compass) + (0100, 2026-12-10, Stock tab) fw_drop / fw_skew / fw_calls / fw_n (flip-watch checks, scripts/stock_feed.py; watch-only, no edge) and ai_read / ai_at / ai_model (the night's local-Ollama read of the name, JSON lines with ledger tags) + (0104, 2026-12-10, cross-asset vol board) xv_iv30 (own pair-average 1-month ATM IV, back-filled from the stored closing chains since 2026-11-20) / xv_rv30 (close-to-close + Yang-Zhang) / xv_iv_pct / xv_iv_z / xv_spread_pct / xv_cone / xv_term / xv_signal for the board's ~19 ETFs only + (0110, 2026-12-12, D18 price names) px_open / px_rth_high / px_rth_low / px_night_high / px_night_low / px_pre_high / px_pre_low / px_day_high / px_day_low = the day marks, written only by price_feed.py 5 min after the close (rows created with grp NULL for names not in the Compass) + (0111, 2026-12-13, auction for every symbol) auc_method ('volume', or 'time' = time-at-price value area for names with no traded volume such as SPX / NDX / VIX) and tpo_poc / tpo_vah / tpo_val (time-at-price levels for every name, written by the compass auction step) + (0114, 2026-12-19, near-dated vanna) vn_near ($bn dealer delta per +1 IV pt from contracts settling 1-8 days out, house VEX, naive sign, OI) / vn_near_oi ($ per near contract) / vn_z (vs the name's own prior 15 sessions) / vn_room (vn_z <= -0.85: room to move, either way - descriptor, not an up signal, claude/nve-near-test-20261219.md), written only by trading_intel/greeks/vanna_near.py | symbol+date | `date` date | compass (16:35, 18:50); equity_daily (fx_* only); tech_study (tc_* only, after exchange_breadth on "breadth" 18:xx); stage_scan (sa_* only, after tech_study); skew_history (one-time back-fill, 'hist' rows only); cross_asset_vol_report (xv_* only, ~19 ETFs, "TI compass late" 18:50); price_feed (px_* only) | from equity_bars, greeks_snapshots, oi_chain_daily, finra_short_volume, bars_1m, tas_daily_flow, flow_und_daily (board), equity_stages, earnings_events | derived |
| `focus_names` | focus name per trading day (max 4: Mithil's picks from the cockpit box; changeable until the 16:00 close that day; live from the next minute) | day+symbol (and day+slot) | `day` date | serve_cvx (cockpit box, POST /api/focus) | Mithil | raw |
| `live_gex` | near-money contract per intraday refresh | symbol+ts+strike+cp+expiry | `ts` timestamp | live_gex | Convex | raw; pruned nightly |
| `intraday_flow` | 0DTE/1DTE contract per 5-min cycle | symbol+ts+source+expiry+strike+cp | `ts` timestamp | intraday_flow | Convex | raw; pruned |
| `gex_rolling` | symbol per day: total GEX to ~180 days | symbol+ts+source | `ts` timestamp | gex_rolling | Convex | raw† |
| `gex_term` | expiry per gex_rolling row | symbol+ts+source+expiration | `ts` timestamp | gex_rolling | Convex | raw† |
| `surface_snapshots` | listed strike per expiry per day | symbol+ts+expiry_date+strike | `ts` date | surface_snapshots | Convex | raw |
| `vix_options_chain` | VIX option contract per day | ts+expiration+strike+opt_kind | `ts` date | vix_options | Convex | raw |
| `pre_earnings_straddle` | symbol per earnings date: ATM straddle | symbol+earnings_date | `earnings_date` | pre_earnings_straddle | Convex | raw† |
| `equity_call_iv` | symbol per day: call IV for the trade card | date+symbol | `date` | equity_daily | CVForge | raw† |
| `desk_gamma_daily` | symbol per day: short-term vs total gamma | date+symbol | `date` | desk_brief | CVForge | raw† |
| `sector_snapshots` | sector ETF per day: RR, walls, IV grid | as_of+symbol+source | `as_of` date | sector_greeks | CVForge | raw† |

### Option flow and tape

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `tas_prints` | one large option print; `session` gth/pre/rth/post/curb since 11/20 (GTH after 20:15 -> next trade_date); `bid` / `ask` = the print's own quote at trade time, kept since 2026-12-19 (0113; NULL before) | ts+symbol+price+size+source (NULLS NOT DISTINCT) | `ts` naive ET, `trade_date` | tas_capture_daemon | Convex tas | raw; kept 365 days in Postgres, then archived per session to reports/archive/tas_prints/ (gzip CSV, row-count checked) before delete — prune_tas_prints (2026-11-22) |
| `tas_session_flow` | root × session (gth/pre/rth/post/curb) per day: prints, contracts, call/put, buy/sell notional, net $ delta | trade_date+session+root | `trade_date` | tas_daily_rollup | from tas_prints.session | derived; kept forever |
| `tas_crowd_minute` | SPX/SPXW (+VIX/VIXW since 11/20) minute × contract × size bucket, all sessions | trade_date+minute+root+expiry+strike+cp+bucket | `trade_date`, `minute` | tas_capture_daemon | Convex tas | raw (summed) |
| `tas_unusual_contract` | unusual single-stock contract per day (rule v1: >= 100 lots, >= 3x OI before today, >= 5% of the name's normal day) - totals from EVERY print, growing each poll; next-day OI read; context (trend, levels, earnings, confluence 0-5, MOD-like score 0-8, next-day / 5-day stock move) filled by scripts/unusual_feed.py; 2026-12-07 history: source `eod_chain` rows = the same rule on the end-of-day chain back to 2026-06-18 (trading_intel/flow/unusual_history.py; premium = volume x closing mid, no minute / trades / spread legs) - live rows are `convex_tape` and never overwritten | trade_date+root+expiry+strike+cp | `trade_date` | tas_capture_daemon (+ unusual_contracts --eod fills oi_next) + unusual_feed (morning catch-up of the previous session, `--history` back-fill) | Convex tas, OI from greeks_chain cvforge_bank, normal day from compass_daily.opt_vol20; history from oi_chain_eod convex_eod + greeks_chain cvforge_bank + tas_prints sides (2026-12-10: on bank days a chain name that also lists an adjusted root (MOD1) is read from the bank, root-keyed; `unusual_feed --redo-adjusted` rebuilt those names from 2026-11-20) | raw† for convex_tape (all prints are not stored); eod_chain rows can be rebuilt |
| `flow_alert` | big single-stock option prints of one contract that day (market-cap tier floor $100K micro .. $2M mega), SORTED: kind single / vert / rr / roll / leg from partner prints (same stock, +-1 s, 0.45-2.2x size), sure-side share, bull / bear direction; `posted_ts` = live line sent to Discord #optionflow; `oi_prev` / `oi_next` / `oi_read` = OCC open interest before / after the day (2026-12-20, 0115) | trade_date+root+expiry+strike+cp | `trade_date` | scripts/flow_alerts.py (whales feed every minute; `--backfill` rebuilds labels) | from tas_prints + equity_bars.market_cap; OI from optionsdata.ai (else greeks_chain cvforge_bank) | derived (labels rebuildable); oi_next raw |
| `tas_daily_flow` | root per day: buy/sell premium, $ delta | trade_date+root | `trade_date` | tas_daily_rollup | from tas_prints | derived |
| `tas_daily_contract` | contract per day | trade_date+root+expiry+strike+cp (NULLS NOT DISTINCT) | `trade_date` | tas_daily_rollup | from tas_prints | derived |
| `flow_snapshots` | symbol per snapshot: premium, P/C tilt | symbol+ts+source | `ts` timestamp | flow_snapshot | Convex | raw† |
| `delta_flow` | symbol per 5-min: cumulative $ delta | symbol+ts+source | `ts` timestamp | none (retired 2026-11-19) | Convex | retired; last row 6/04 |
| `desk_und_daily` | symbol per day: option volume split | date+symbol | `date` | desk_snapshot | Convex app | raw |
| `pos_days` | contract per day: customer buy/sell volume | symbol+trade_date+expiry+strike+right | `trade_date` | scripts/cvxmap/pos_ledger.py | Convex raw NDJSON | derived |
| `pos_ledger` | contract per morning: running signed position | symbol+as_of_date+expiry+strike+right | `as_of_date` | scripts/cvxmap/pos_ledger.py | from pos_days | derived |
| `pos_packages` | SPX spread package event per session (vertical / calendar; a roll = 2 linked rows): legs, lots, net price, side decided once per package, action open / close / roll_close / roll_open / unknown from the next-session OI change. Since 2026-12-19 (0113) also `source = 'structure'` rows = WHOLE packages from every session of the day (fly / bfly / condor / iron / ratio / calendar / straddle / rr / multi / box = financing): `legs` JSON [[root, expiry, strike, cp, lots, vwap, sign]], `position_key` (expiry+strike+cp+size ratio, no side) links adds and closes, `net` = debit price, `vote` = price vs mid in half-spreads, `side` +1/-1/0; the position book reads only the 2-leg rows | symbol+trade_date+pkg_key | `trade_date` | pos_packages (chained before TI flow bank od 17:25; `--structures-only` for a backfill) | from tas_prints + oi_chain_eod OI + greeks_chain convex_min quotes | derived |
| `decay_line_marks` | session × mark (10:00 / 13:00 / 15:50) × variant (N naive / W near-money / L signed ledger + near-money): where decay of the week's expiring SPX options flips dealers buy ↔ sell, hedge at spot (ES), and the score (SPX moved the hedge's way into the close) — background test, nothing on the cockpit | trade_date+mark+variant | `trade_date` | decay_line_score (chained after pos_packages in TI flow bank od 17:25; redoes last 5 sessions) | from oi_chain_eod 08:35 book + pos_ledger + tas_prints spot + equity_bars close | derived |
| `close_paper_marks` | session × paper test × mark: z16 (15:30 — SPX above / below its zero line projected to the close; pred = toward the line) and mid (14:00 / 15:00 — buyers' Call/Put Centre midpoint, last 30 min of today's expiry) with spot, level, official close, direction hit, \|close − level\| vs \|close − spot\| — background test, nothing on the cockpit | trade_date+test+mark | `trade_date` | close_paper (TI flow bank od 17:25; redoes last 5 sessions) | from oi_chain_eod 08:35 book (convex_am) + tas_prints + equity_bars close | derived |
| `pos_book_daily` | SPX contract per session: OI-anchored customer position estimate — size from the OI change (exact), side from single-leg tape (quote-weighted) + package legs + strike-vs-ATM IV fallback; re-anchored to OI daily (never drifts); `seed_oi` = OI open when first seen (never signed); `confidence` = measured share of OI; dealer gamma $/1% (dealers = −customers) + naive book for compare; `player_slug` = named trader on the line | date+symbol+root+expiry+strike+cp | `date` (session whose trades are included) | pos_book (chained after index_walls_am, 08:xx — the OI made by session T lands in the next 08:35 book) | from oi_chain_eod (convex_am / convex_am_set) + tas_prints + pos_packages | derived |
| `tape_coverage_daily` | session × root (`SPX*` = SPX+SPXW): prints, contracts, % of our own 20-session median (vs_median_pct; holes left out) and the Convex closing-book SPX volume (coverage_pct = share of it, stored only since 2026-12-04), first/last print ET, empty RTH half-hours, status ok / light (whole market light vs its own normal, e.g. a holiday) / thin (capture short) / hole | date+root | `date` | tape_health (chained after pos_packages in TI flow bank od 17:25; Telegram only when not ok) | from tas_prints + oi_chain_eod (convex_eod) | derived |
| `pos_full_ledger` | SPX contract after a session, EVERY expiry, AM + PM settled: running customer net (`pos` = Convex vol_buy − vol_sell summed, never capped — the sign test) and `pos_cap` (carried-in position capped at that morning's OI, then + the day's net — display guard, not a correction); dealers = −customers; contract dropped after its expiry day | trade_date+settle+expiry+strike+cp | `trade_date` (book after this session's flow) | pos_ledger_full (chained right after oi_chain_eod in "trading-intel daily"; catches up every missing day) | from oi_chain_eod (cvx_full / cvx_full_set, since 2026-11-23) | derived |
| `pos_full_health` | morning × group (all / pm / am / pm_0_30 / dte_0 … dte_91p) × book (pos / pos_cap): yesterday's full-chain book against this morning's OI — impossible size % (share of book in contracts above OI), excess %, OI coverage % (same definitions as pos_ledger's health) | as_of_date+grp+book | `as_of_date` (the morning scored) | pos_ledger_full | from pos_full_ledger + oi_chain_eod (cvx_full / cvx_full_set) | derived |
| `pos_tape_ledger` | rule (leg = lad-v2, every print by its own quote · pkg = lad-v1, one side per spread package) × SPX contract after a session, EVERY expiry, AM + PM: the day's customer net from OUR tape (`net`), Convex's net for the same contract (`cvx_net`), that morning's OI, running `pos` and OI-capped `pos_cap`; dealers = −customers | trade_date+rule+settle+expiry+strike+cp | `trade_date` (book after this session's flow) | pos_ledger_tape (after pos_ledger_full in "trading-intel daily"; catches up every missing day) | from tas_prints (SPX / SPXW / SPXO, $5k floor) + oi_chain_eod (cvx_full / cvx_full_set) | derived |
| `pos_tape_health` | morning × rule × group × book: yesterday's tape book against this morning's OI (same measures as pos_full_health) + `agree_cvx_pct` (pos rows: share of that session's tape size whose sign matches Convex's net on the same contract) | as_of_date+rule+grp+book | `as_of_date` (the morning scored) | pos_ledger_tape | from pos_tape_ledger + oi_chain_eod (cvx_full*) + tas_prints | derived |
| `od_positions` | OptionsDepth "0DTE Per-Strike Positioning" chart × as-of time × strike (chart Net / C / P; Net = C + P): Total Customers net position in contracts — `open_pos` = start of day, `current_pos` = at the chart's as-of time; read by pixel + OCR from Doc's Discord #breakdown-by-strike charts (a second sign-tagged source beside Convex / our tape) | expiry+as_of+chart+strike | `expiry` (0DTE session date) | scripts/od_positions_load.py (on demand, after a Discord harvest) | OptionsDepth via Doc's Options Gelt Discord charts | raw |
| `flow_players` | one named repeat trader (JPM Collar, Year-End Put Whale, 0DTE Whale, Weekly Put-Spread Seller, …; `auto-<fingerprint>` for unknown repeaters): name (Mithil edits — never overwritten), description, status named / unnamed / single, first/last seen, sightings | slug | — | pos_book (seeds + refresh from sightings); `pos_book --name SLUG "Name"` | from flow_player_sightings + trading_intel/positions/players.py rules | derived + manual names |
| `flow_player_sightings` | one time a player was seen: package / single-leg build / big 0DTE print with structure, legs, DTE, % OTM, lots, customer side, action, premium, clips, fingerprint. Since 2026-12-19 also one row per whole structure position per day (`ref` = 'S\|' + position hash; the slug is kept from the position's first sighting, so adds and closes stay on one trader) | date+player_slug+ref | `date` | pos_book; pos_packages (structures) | from pos_packages + pos_book_daily + tas_prints | derived |
| `flow_und_daily` | symbol per day: option flow, ~50 fields (buy/sell $ / contracts / delta / gamma / vega, call/put, ratios, no-side volume, share day_volume) | date+symbol | `date` | flow_bank 16:25 | Convex und screener + index rows by name | raw |
| `flowchart_15s` | symbol per 15 s: flownet, vflownet, call/put bought-sold, call/put gxoi/dxoi/vxoi/txoi, prop1-4 | symbol+ts | `ts` naive ET, `trade_date` | flow_bank 16:25 | Convex flowchart (today only) | raw |
| `od_flow_daily` | symbol × expiration (NULL = all) × right × category (regular/spread/eth/eth_spread) × side (buy/sell/undecided) | date+symbol+expiration+right+category+side (NULLS NOT DISTINCT) | `date` | flow_bank --steps od_flow 17:25 | optionsdata.ai files from od_nightly | raw |

### Vol, skew and VIX

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `iv_tenor_snapshots` | symbol × tenor per day: constant-maturity IV | symbol+ts+tenor_dte | `ts` date | iv_tenor_snapshots | Convex | raw† |
| `vol_surface_cm` | symbol × day × tenor × delta × wing | symbol+ts+dte+delta+side | `ts` date | vol_surface_cm | Convex | raw† |
| `skew_snapshots` | symbol × day × horizon: RR, fly | symbol+ts+horizon_dte | `ts` date | skew_snapshots | stored chain | derived |
| `vol_richness` | symbol × day × horizon: IV vs RV | symbol+ts+horizon_dte | `ts` date | vol_richness | stored data | derived |
| `index_skew_daily` | one day: SKEW, SDEX, RR, VVIX, tail score, COR1M/3M/10D/90D, VIXEQ, DSPX (Cboe official closes since 2026-11-22) | date | `date` | index_skew | Cboe + own | raw + derived |
| `vix_data` | one day: VIX term, VVIX, credit, MOVE, VXN, RVX (12/10) | date | `date` | vix_snapshot | Cboe, FRED, FMP via CVForge | raw |
| `macro_series` | FRED series per observation (daily T10Y3M / DGS10 / DTB3 / BAA10Y, weekly ICSA / IC4WSA / NFCI / STLFSI4, monthly SAHMREALTIME / UNRATE; 0103, 2026-12-10, Swing Go/No-Go recession checks) + available_date = FRED realtime_start | series_id+date | `date` date | macro_series (chained on "TI compass late" 18:50, before safety_page) | FRED | raw |
| `vix_expirations` | VIX monthly settlement date | expiration | `expiration` | vix_expirations | calendar math | derived |
| `vix_signal_snapshots` | one day: VIX overshoot vs SPX move | date | `date` | vol_tab | own | derived |
| `tilt_events` | one Skew-tab tilt event: calls / puts richer than normal for that minute near the day's high / low / middle, a quadrant change, or a dealer re-price spike, with SPX 15 and 30 min later and at the close (chg_close, 0087; `calls_rich_late` = calls rich after 15:00 near the high, scored to the close) | date+symbol+minute+kind | `date` | skew_tilt (nightly, rule tilt-v0) | own: minute log + tas_prints | derived |
| `straddle_snapshots` | symbol per day: 0DTE straddle % of spot | symbol+date | `date` | vol_tab | replay / map_daily | derived |
| `squeezemetrics_daily` | one day: DIX + GEX | date | `date` | squeezemetrics | SqueezeMetrics | raw |

### Map, dealer state, signals, jobs

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `map_daily` | symbol per session: MAP card + grade (+ card sigma, grade v2 JSON since 0084) | symbol+date | `date` | map_store, map_grade | own | derived |
| `gex_transition_daily` | symbol per day: gamma transition | symbol+ts | `ts` date | gex_transition | own | derived |
| `beta_reset_daily` | one day: low-beta break × high-beta hold × credit (HYG/IEI, 2026-12-01) | date | `date` | beta_reset | FMP bars (SPX, SPLV, SPHB, HYG, IEI) + Cboe COR | derived |
| `signals` | one triggered signal | none (2 per day is legit for some types) | `ts` timestamptz | strategies/* only | own | derived |
| `signal_outcomes` | signal: target/stop hit, R | signal_id | — | em_break_validation | own | derived |
| `pipeline_runs` | one scheduled job run: status, rows, error | id | `run_date`, `started_at` naive ET | scheduler/track.py | own | raw (ops) |

### Reference (symbol and contract masters)

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `symbol_map` | one symbol: our spelling + convex / cvforge / od (+ od_iid) / fmp / finra / yahoo spellings + asset type (stock / etf / index) + tags (alt_etf_selects) + trades_24h | symbol | — | symbol_map_sync (17:20, after contracts_sync); contracts_sync sets od_iid | clients.symbols rules over equity_bars, tickers, desk_names, equity_profiles | derived (rebuildable) |
| `contracts` | one listed option, OCC 21-char key + optionsdata iid, Polygon/CVForge ticker, dxfeed/Convex symbol, settlement, exercise, multiplier, first/last seen | occ (+ unique od_iid) | `first_seen` / `last_seen` date | contracts_sync (17:20) | optionsdata.ai nightly files reports/optionsdata/YYYYMMDD | raw (rebuildable from the files) |

### Prices, breadth and market

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `equity_bars` | symbol per day: OHLCV + cap (S&P 1500; since 0063 also every quotes_daily / desk_bars symbol, cap empty; since batch5 2026-12-01 every NYSE + Nasdaq common stock, ~5,300, cap empty; since 2026-12-03 the ~85 Stages-page ETFs incl. leveraged, cap empty) | symbol+date | `date` | equity_daily, equity_backfill; quotes_daily + desk_brief + exchange_breadth also write it (never overwrite); stage_scan (ETF list in equity/stage_etfs.py: OHLCV upsert of the last week, market_cap never touched) | FMP via CVForge | raw — owner of daily bars |
| `dt_events` | intraday break event on the trading list (opening range / prior-day / HOD-LOD / failed break / wall hold-test) + paper-track outcome % (ret_30 / ret_60 / ret_close / mfe / mae) | day+symbol+kind+ts | `day` | scripts/daytrade_live.py (events, "TI day trade" 09:29); daytrade_score (outcomes) | CVForge FMP quote; bars_1m / FMP 1-min | derived† (live quotes not stored) |
| `wall_reads` | trading-list name every ~5 min: next-Friday-expiry call / put wall (optionsdata gamma $ OI), ATM + wall-strike IV, bid / ask / mid / day volume, contract iids, 3-condition hold read | symbol+ts+expiry | `day` | scripts/daytrade_live.py | optionsdata.ai /chains | raw |
| `od_minute` | option contract per minute: IV / mid / delta / bid / ask, for the contracts wall_reads used that day | iid+ts | `ts` | daytrade_score (chained on "TI focus card" 16:30) | optionsdata.ai series | raw |
| `desk_bars` | symbol per day: OHLCV (outside S&P 1500) | symbol+date | `date` | desk_brief | FMP via CVForge | VIEW since 0065 over equity_bars (old rows kept in desk_bars_old) |
| `quotes_daily` | symbol per day: OHLCV + RV20/60 (watchlist symbols) | symbol+date | `date` | — (VIEW; the quotes_daily job writes equity_bars) | from equity_bars; rv20/rv60 computed in SQL | VIEW since 0065 (old rows kept in quotes_daily_old, drop after a week) |
| `breadth_snapshots` | one day: A/D, %>MA, NH-NL, McClellan | ts+source | `ts` date | breadth | own | derived |
| `external_nhnl` | one day: new highs/lows | date | `date` | equity_daily | thetrading.tools | raw |
| `sector_corr_snapshots` | one day: sector-ETF correlation | as_of+source | `as_of` | sector_corr | FMP bars | derived |
| `finra_short_volume` | symbol per day: short volume | date+symbol | `date` | finra_dix, desk_backfill | FINRA | raw |
| `finra_dix_daily` | one day: our DIX | date | `date` | finra_dix | own | derived |
| `short_interest_snapshots` | symbol per day: SVR, settled SI | symbol+ts+source | `ts` date | short_interest_snapshots | FINRA | raw |
| `bars_1m` | symbol per minute: OHLCV (ETFs; every chain-bank name; since 0105 also ES / NQ futures, front month continuous, volume in contracts, source `schwab`) | symbol+ts+source | `ts` naive ET (bar start) | flow_bank 16:25; chain_bank hourly (~1,550 names); letf_close_live every 2 min in the last hour (LETFs + ^GSPC/^NDX as SPX/NDX); es_stream (cvxmap-es, 08:00-17:00: Schwab CHART_FUTURES each minute + /pricehistory back to the 18:00 open at start-up); price_feed (cvxmap-price, 2026-12-12 D18: source `price_feed` = the Live price as 1-minute bars for SPX / NDX 09:30-close and SPY / QQQ / on-screen stocks 04:00-20:00, volume empty) | FMP historical-chart/1min via CVForge; Schwab (ES / NQ) | raw |
| `bars_15m` | symbol per 15 minutes, 24 hours: OHLCV of ES / NQ futures (front month, continuous) + SPX / NDX cash index (basis) | symbol+ts+source | `ts` naive ET (bar start) | futures_bars (inside auction_read every run; `--days 70` back-fill) | FMP historical-chart/15min via CVForge (ESUSD, NQUSD, ^GSPC, ^NDX) | raw |
| `futures_l1_1s` | ES / NQ futures per second (0105, 2026-12-10): last / bid / ask / sizes, the day's total volume, contracts added that second and their rough BUY / SELL split (last at the ask = buy, at the bid = sell, between = tick rule; Schwab lumps each second's trades, no per-trade tape) | symbol+ts+source | `ts` naive ET (second received) | es_stream (cvxmap-es, started 08:00 by run_cvxmap.sh esup, stopped 17:05) | Schwab LEVELONE_FUTURES stream | raw |
| `letf_close_flow` | fund group per 2-min pass in the last hour (SPX / NDX / SEMI / TECH / MAG7 / SINGLE / RUT / DJI / FIN / BTC / GOLD / SILVER / OTHER / VIX, + VOLCTL = same-day vol-control re-size, model): leveraged-ETF forced-rebalance $, futures, flip level, per-fund JSON | grp+ts | `ts` naive ET | letf_close_live | from bars_1m + letf_shares_snapshots | derived |
| `letf_shares_snapshots` | LETF per day: shares outstanding | symbol+ts | `ts` date | letf_flows (CVForge since 2026-11-19); letf_close_live (first pass of the day, if no row yet) | FMP via CVForge | raw |

### Equity swing side

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `equity_members` | one index-membership interval | symbol+index_code+start_date (NULLS NOT DISTINCT) | — | equity_weekly | FMP via CVForge | raw |
| `etf_holdings` | ETF × holding per weekly snapshot: weight % (board ETFs that hold stocks; since 2026-12-03 also the Stages-page ETFs and leveraged funds' underlyings) | etf+symbol+as_of | `as_of` date | etf_board (collect, weekly); stage_scan (equity/stage_etfs.py, weekly per fund) | FMP etf/holdings via CVForge | raw |
| `equity_profiles` | one company profile | symbol | — | equity_weekly; stage_scan (2026-12-02: every NYSE + Nasdaq common stock from FMP company-screener - inserts new names, fills empty name / sector / industry / exchange, never overwrites) | FMP via CVForge | raw |
| `equity_fundamentals` | fiscal quarter per symbol | symbol+period_end | `period_end` | equity_weekly | FMP via CVForge | raw — owner |
| `equity_factor_returns` | factor per day | date+factor | `date` | equity_daily | own | derived |
| `equity_gate_daily` | one day: market gate | date | `date` | equity_daily | own | derived |
| `equity_candidates` | symbol × list per day | date+symbol+list_name | `date` | equity_daily | own | derived |
| `equity_stages` | member per day: stage (1A–4C, Candle Stage rules) + stage number + xATR + weekly 30-week stage + Mansfield RS | date+symbol | `date` | stage_breadth (in the 18:00 breadth task) | from equity_bars | derived (rebuildable) |
| `fundamentals_snapshots` | symbol per week: ratios + z-scores | symbol+ts | `ts` date | factor_scores | FMP via CVForge | raw + derived |
| `sentiment_snapshots` | symbol per week: 13F, ratings, targets | symbol+ts | `ts` date | sentiment | FMP via CVForge | raw |
| `estimate_snapshots` | symbol per week: next EPS/revenue est. | symbol+ts | `ts` date | estimate_snapshots | FMP via CVForge | raw |
| `swing_features` | symbol per day: feature vector | symbol+ts | `ts` date | scripts/swing_features.py | CVForge | raw† |
| `earnings_events` | symbol per earnings date | symbol+date | `date` | earnings_calendar | Convex app | raw |
| `kpi_snapshots` | symbol per quarter: call KPIs | symbol+period_label | `ts` date | kpi_snapshots | FMP + Ollama | LLM |
| `desk_names` | one optionable name | symbol | — | desk_brief | FMP | raw |
| `desk_picks` | date × source × symbol × role | date+source+symbol+role | `date` | desk_brief, MCP | own + posted | derived + manual |
| `desk_brief_daily` | one day: desk brief | date | `date` | desk_brief | own | report |

### Research, text and LLM output

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `tickers` | one watchlist symbol | symbol | — | watchlist scripts | .env + ingest | manual |
| `research_notes` | symbol per day: note; letter bodies | symbol+as_of | `as_of` | research_notes, letters_fetch | EDGAR, FMP, Gmail + Ollama | LLM |
| `surface_reports` | symbol per day: narrative | symbol+as_of | `as_of` | none (retired 2026-11-19) | Ollama | retired |
| `am_summaries` | one day: AM summary | date | `date` | none (retired 2026-11-19) | Ollama | retired |
| `newsletter_levels` | source × day × level | source+as_of+name | `as_of` | letters_fetch | Gmail + Ollama | LLM |
| `newsletter_scenarios` | source × day × scenario (also OUR_PLAN = our SPX day plan, DOC_PLAN = Doc's letter parsed for the side-by-side; kind meta/level/if, role, level, level_hi, labels, 0112) | source+as_of+idx | `as_of` | letters_fetch; day_plan (OUR_PLAN / DOC_PLAN) | Gmail + Ollama; morning SPX/SPY/QQQ book + minute chain + ES auction (day_plan) | LLM; derived (day_plan) |
| `jaguar_trades` | one Jaguar trade (position) | trade_date+symbol+structure | `trade_date` | letters_fetch (jaguar/trade_store.py); scripts/jaguar_trades_load.py (JSON from the daily email read) | Gmail: Jaguar MPT + JaguarLive emails, rule-based parse | manual |
| `documents` | one ingested document (source `ninya` = Ninya research-sheet PDFs, path `ninya/<drive_id>/<date> <bank> - <title>`) | sha256 | `ingested_at` timestamptz | pdf_pipeline, filings_fetch, letters_fetch (letters/ninya) | PDFs, EDGAR, Ninya Google Sheet + Drive | raw |
| `chunks` | one text chunk + embedding (ninya: chunk 0 = the sheet row, `date` = report date; embedding filled at night by letters_tag) | document_id+chunk_idx | `date` | pdf_pipeline, sync_knowledge, letters_fetch / letters_tag (letters/ninya) | documents | derived |
| `watchlist_entries` | symbol per source doc | symbol+source_doc_id (NULLS NOT DISTINCT) | — | research ingest | PDFs + Ollama | LLM |
| `filing_holdings` | fund × quarter × CUSIP | cik+period+cusip | — | filings_fetch | FMP, EDGAR | raw |
| `themes` | one theme name | name | — | research ingest | Ollama | LLM |
| `theme_observations` | one theme sighting | none (re-sightings are kept) | `date` | research ingest | Ollama | LLM |

### What we send and what the NAS runs

| Table | One row = | Key | Time key | Writer | Source | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| `post_routes` | one thing we send to Discord or Telegram (0117, 2026-12-20): `send_to` (channel names) + `enabled` = THE switch, read at every send (trading_intel/posts/routes.py); plus title, what, code file, the jobs it runs in, last send. Changed only by the `posts` job or the MCP tool `set_post`; never write a channel in code | post | `changed_at` | jobs/posts.py, mcp/posts_tools.py (switch); posts/routes.py (last send) | Mithil's choice; texts from posts/registry.py | manual |
| `post_channels` | one destination: a Discord channel or the Telegram chat, with the NAME of its .env line (never the address) (0117) | name | — | jobs/posts.py | Mithil + .env line names | manual |
| `dsm_tasks` | one task of the Synology Task Scheduler: on / off, time, days, command (0117). A copy; the NAS scheduler is the truth | task_id | `ingested_at` | scripts/nas/dsm_sync.sh -> jobs/dsm_tasks.py (end of backup_db.sh, 03:15) | synoschedtask on the NAS | raw |

Dropped 2026-11-19 (migration 0059): `flow_buckets`, `alerts_sent` — never written, 0 rows.
