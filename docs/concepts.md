# Concept registry — one definition, one source, one calculation

Created 2026-12-12 (Single Definition Plan v4). Every number below has ONE function in
`trading_intel/greeks/defs.py`. Pages, jobs and tools import it; they do not write their own copy.
`tests/greeks/test_defs_registry.py` fails when a new copy or a new side door appears, and when an old one is
removed but still listed (so the lists only shrink).

The current MAP (cockpit Gamma / Vanna / Charm map, OI + volume, transition zones, flip and zero lines) is the
standard. Nothing here replaces it unless a side-by-side test on 10+ sessions shows equal or better results
(VolSignals flip within 5–10 points, the p1score reaction score, 0DTE flip within 1 point). New map maths shows on
the test cockpit (:8898) behind an Old/New toggle first.

## Definitions

- **Stock gamma row and unit** (2026-12-23) — `market/house_gamma.py`: `gamma_source` / `latest_row` pick the stored row
  (stocks and funds = the full chain bank, indexes = Convex), `gex_usd` is the only step from stored gamma to $ per 1% move.
  A closing pull leaves out what expired that day (`chain_bank.expiry_floor`).
- **D1 time to settlement** — `years_to_settlement(expiry, asof, family)`: calendar minutes to the contract's own
  settlement / 525,600. PM = that day's close (16:00, 13:00 on a half day), AM = 09:30. Settled = no greek.
  Calendar: `trading_intel/timeutils.py` (`EARLY_CLOSE`, `session_close`, holidays);
  `scripts/cvxmap/market_cal.py` is the cockpit's copy, kept equal by `tests/test_calendar_one_list.py`.
- **Session date** — `session_of(ts)`: the Eastern trading session a row's data belongs to (a pull before 09:30
  or on a weekend = the last completed session).
- **D2 rate and forward** — `load_rate_curve(session, asof)` (FRED DGS1MO / DTB3 / DGS6MO / DGS1 in
  `macro_series`; last stored value when today's is missing, labelled), `rate_for(T, curve)`,
  `parity_forward(pairs, S, r, T)` (median near-money pairs; fallback S·e^{rT}, labelled), `carry_factor`.
- **D3 input quality** — `quote_quality(bid, ask, quote_ts, asof)`: crossed / locked / wide / stale / no price.
  A bad input gives no greek.
- **D4 greeks** — `greeks(S, K, T, sigma, F, r, cp)`: Black-76 on the forward, spot sensitivities with carry
  c = F·e^{-rT}/S held fixed. Charm per YEAR (calendar time). Equal to the cockpit feed (`cvx_live.tos_rows`) to
  1e-9 when F = S·e^{rT}.
- **D5 exposures** — `weight(oi, volume, basis)`, `exposures(S, greeks, w, cp, mult)`.
  GEX $bn per 1% move, VEX $bn per vol point, CHEX $bn per calendar day.
  Basis "activity" = prior-close OI + today's volume (the map's own basis). 2026-12-21: `sd_levels` uses
  it for the live `0dte` and `week` books (each expiry's own volume); `0dte_oi`, `week_oi`, `month` and `all` weigh open
  interest alone, so a flip can be read for either basis button and `all` never moves on volume. It is a house proxy, NOT observed
  dealer inventory; calls +, puts − is an assumption ("modeled gamma").
- **D6 flip** — `flip_scan(book, step, em, kind)`: every crossing; official = nearest to spot inside 3 expected
  moves, strike-step grid + straight-line interpolation (the map's method). Fine grid + Brent are diagnostics.
  Each crossing carries distance (points, EMs), slope, gross, edge flag (strikes do not reach 1.5 EM beyond it).
  "Gamma flip" is only the gamma crossing; vanna / charm crossings are zero crossings.
  End-of-day reader (2026-12-16): `trading_intel/greeks/house_levels.py::house_levels_at_close` reads the stored house flip (sd_levels, book all, last cash-session minute) for Safety, the market read and the one-page read - never recomputes it.
  Next-session flips (2026-12-20): `trading_intel/greeks/session_levels.py` is the ONE calculation on a stored chain and
  the ONE reader (`read`). Books `0dte_n / week_n / month_n / all_n` in `sd_levels`, written after the nightly
  every-expiry pull and again at 08:35 (SPX, SPY, QQQ); open interest only; `all` = every listed expiry. MCP:
  `get_house_levels`. Always name the book with a flip. The 0DTE card, two-books card, `get_exposure_by_strike`,
  `get_close_odds`, `get_cockpit_live` and `get_gamma_by_tenor` read it; none sums its own flip to show.
- **D7 walls** — owner `trading_intel/greeks/wall_def.py` (`walls_from_rows`; `defs.walls` is its array form; `oi_chain_daily` holds the SQL twin, kept equal by `tests/test_wall_def.py`): official = raw OI (Mithil 2026-12-21: walls and
  flips do not move on volume). Today's volume counts in the live 0DTE book only (`basis="oiv"`), and can be shown alone
  beside it (`"vol"`). The matched
  same-strike call/put OI version is shown beside it (a sensitivity view, not proof of boxes). Call wall at or
  above spot, put wall at or below, each side ranked on its own, ties to the nearer strike.
  **The put wall is always below the call wall** (Mithil 2026-12-23). Price exactly on a strike can put both there: the side with
  more gamma keeps it, the other takes its next strike. When price later falls under a stored put wall, the wall stays where it was
  until the next closing chain, so it can sit above the live price for part of a day.
  **What a wall is read from** (2026-12-23, Mithil "same rule as index", "DTE selection affects the wall"): SPX / SPY / QQQ = their newest
  stored book; a stock = its full closing chain (`chain_bank/daily.py`, every strike and expiry), the evening pull only when
  that chain missed the day. The window decides the wall: 0 / 7 / 30 / 60 days are stored in `wall_levels` (house window 60).
  **Who stores and who reads**: `jobs/wall_levels.py` writes `wall_levels`, the owner, and copies its 60-day wall to `compass_daily`
  and `oi_chain_daily`. The Compass's own evening build shows the owner's row as soon as it exists. Wall Conviction reads the owner; a session
  without a stored row is read by the same function with that day's close, no close = blank. The Stock tab's walls per single
  expiry are a SQL twin in `scripts/stock_feed.py`, kept equal by `tests/test_full_chain_walls.py`.
- **D8 ATM IV** — `atm_iv_at_forward` (one expiry, call/put pair at K = F), `iv_at_horizon` (total-variance
  interpolation; never extrapolates; nearest within 7 days labelled "near"; term points outside 2–200% or 2.5× off
  the median term IV are dropped). The 08:35 vendor book has broken IVs on some expiries: callers on that book use
  our own IVs from the quote mids (`market.clean_iv.book_fix`, as `get_walls` does).
- **D21 implied vol and skew of a finished day** (2026-12-22) — one calculation `trading_intel/vol/house_vol.py`, one chain
  reader `trading_intel/vol/house_chain.py`, one owner `compass_daily`. Our IV is solved from the closing bid / ask on the
  parity forward, out-of-the-money side only; the vendor's IV column is never read. Skew = 25-delta put IV minus
  25-delta call IV. 30 / 60 / 90 days are read between the two expiries around the date, never from a nearer expiry;
  otherwise the number is blank and `vol_why` says why. Source order: optionsdata prices → Convex prices → chain bank with
  the call / put gap taken out. `iv_tenor_snapshots`, `vol_surface_cm`, `skew_snapshots`, `vol_richness`, the index-skew row
  and `oi_chain_daily.atm_iv_30d` all read it. Live 0DTE IV on the cockpit is separate and unchanged.
  Broken wing (2026-12-23): on a chain-bank name, a 25-delta wing above 1.5x or below 1/1.5 of the at-the-money IV is one bad far
  quote, so the skew is blank (`chain_bank.WING_FAR_MAX`). Since 2026-12-23 `swing_features` and the sector report read the owner too.
- **D22 re-price spike** (2026-11-24, one place since 2026-12-24) — `scripts/cvxmap/reprice_feed.py`: `compute` = how far trades are priced
  away from the same option's trades in the 2 minutes before, against the last 30 minutes (1x = normal); `dots` = the marks on the
  Skew tab. 4x (`SPIKE_X`) = stored as a spike for the nightly tilt test; 6x (`SIGNAL_X`) = a dot and the setup step. A dot is set
  at the end of its bucket from trades up to that second and never moves. SPX: 10-second buckets, 30 points around price; NDX: 30 seconds, 0.4%.
  Built from `tas_prints` (so any day can be rebuilt), written to the cockpit file; the page draws and does no maths. It says prices
  were reset, not which way: 10 minutes later SPX was up 56% of the time against 51% for any minute, which is chance.
- **Swing features** (2026-12-24) — `jobs/swing_features.py` calculates only the name's ranks. IV, skew, gamma = `compass_daily`; realized vol =
  `quotes_daily.rv20`; close, RSI and 50-day average = stored daily closes through `prices/technicals.py`; net delta =
  `greeks_snapshots.dex_total` of the closing chain. No vendor call. Written at the end of house_vol, final after the evening compass (~20:00), then swing_signals runs.
- **D9 realized vol** — `realized_vol(closes, n)`: sample stdev of log returns × √252, decimal.
- **D10 books** — `book_expiries(expiries, asof, book)`: `0dte`, `next`, `week` (through this week's last trading
  day; on that day it equals 0dte — show one line), `month` (through the monthly expiry), `all`.
- **D12 expected move** — `expected_move(S, iv_h, n)`, `trading_sessions_between(start, end)` (what is left of
  today + full sessions; overnight counts).
- **D14–D17** — vomma, speed, zomma in `greeks`; exposures `volga` and `dgex_1pct` (includes the 2·S²·Γ term);
  `max_abs_level` = "max gamma level" (not a pin).

- **D18 price names** (2026-12-12; "D14" in the chat, renumbered) — `trading_intel/market/prices.py`. Every
  price is called by one of these names: **Live price** (freshest quote under 2 min old by its own timestamp:
  Schwab, else CVForge FMP index quote, else optionsdata.ai forward), **Calculated live price** (last close ×
  ES / NQ now ÷ ES / NQ at that close; when there is no live price), **Last pull price** (the price inside the
  minute's option chain pull = what the map maths use), **Last close**, **Today's close**, **Open**, **RTH
  high / low** (09:30–close), **Night high / low** (futures 18:00 the evening before → 09:30; cash index = futures
  minus the futures–cash gap at the last close), **Pre-market high / low** (04:00–09:30), **Day high / low** (night
  + RTH), **Forward** (maths only). Header order: Live → Calculated live → Today's close → Last close. Owner
  `scripts/cvxmap/price_feed.py` (vendor → database → page): `bars_1m` source `price_feed`, `price_source_age`,
  `compass_daily` px_*, page file `data/price.json`. Readers use `prices.price(session, symbol, name)`.
  D11's old "Convex underlying first" order is replaced by the freshest fresh source (to confirm with Mithil).
- **D18c one close** (2026-12-22, Mithil "one close, one live, one open, one ATH, one low") — `equity_bars` is the only
  home of a daily close. The price owner writes the index closes from 5 minutes after the bell (`jobs/index_close`,
  `close_src` set = provisional), the official bar replaces them. Read one with `prices.close_of(session, symbol, day)`
  or `prices.latest_close(session, symbol)`: value + day + final / provisional, or **None + the reason** when that
  day's close is not stored; never the newest older row. `tests/market/test_one_price.py` fails when a new file picks
  its own close or fetches its own daily prices. **ATH / ATL** = highest / lowest intraday price ever; **ATH close /
  ATL close** = highest / lowest closing price: `compass_daily` px_ath / px_atl / px_ath_close / px_atl_close with their day
  (`_on`), as far back as `px_hist_from`, split-adjusted, regular session only, every stock every evening (`jobs/price_marks`,
  2026-12-23). Blank when the stock's price history is on two scales. **After-hours high / low** = the close to 20:00;
  stocks' **pre-market high / low** (04:00-09:30) come from the same job once `px_ext_src` is set. One stock, all prices:
  `prices.day_card` / MCP `get_prices`.
- **D18d who owns each number** (2026-12-23, Mithil "how to audit again for every data we pull like this") —
  `trading_intel/memory/number_owners.py` lists, for every number shown per stock, its one owner column and every other
  column that holds it with the reason (stamp / raw / view / other / mirror / old / copy). A mirror is written from
  the owner with no maths of its own, and `mirror_check` compares every mirror with its owner each night (data_watch). `tests/test_number_owners.py` fails when a new
  column of that kind is not listed; the copies may only get fewer. `scripts/number_audit.py NVDA` shows them side by side.
- **D18e one home per option chain** (2026-12-23, Mithil "one home per chain", "closing pull only") —
  `trading_intel/memory/chain_homes.py` lists every place a chain may be stored: home (SPX / SPY / QQQ = `oi_chain_eod` cvx_full;
  every other name = `greeks_chain` cvforge_bank at the close), backup (optionsdata.ai), morning, minute, extra (to remove).
  Read a finished day with `chain_bank/closing.py`. A new table, writer or extra copy fails `tests/test_chain_homes.py`;
  data_watch looks at six names every night.
- **D18b one 1-minute bar** (2026-12-13) — `prices.minute_bars(session, symbol(s), start, end)` is THE reader of
  `bars_1m`: one bar per symbol-minute. Price from the first source in `BAR_PRICE_ORDER` (schwab → price_feed → od →
  fmp → cvforge_mas → schwab_quote; Mithil 12/13: "schwab first, optiondata second, fmp third and cvforge 4th"), volume
  from the first source in `BAR_VOLUME_ORDER` that has it (indexes: none, fine). A test fails on a direct read.
- **D19 units + time of day** (2026-12-13) — `defs.py`: intraday charm = dealer delta per **5 minutes**
  (`CHARM_UNIT_INTRADAY_MIN`), stored daily totals per calendar day; vanna per 1 IV point; the into-the-close read =
  the **last smooth column 15:45–15:50** (`LAST_SMOOTH_COLUMN`); the **var clock** curve `var_clock_weight`
  (w = 1 + 1.5·e^(−x/30) + e^(−(390−x)/45)), ON in the test cockpit, OFF on main (`VAR_CLOCK_ON`). Pages read them from
  `scripts/cvxmap/house_consts.js`, generated by `scripts/cvxmap/gen_house_consts.py`; no other file may write them
  (`tests/greeks/test_house_consts.py`). Mithil 12/13: "so once we change our mind we can change at one place only".
- **Auction value area for every symbol** (2026-12-13) — `compass.value_area`: volume at price when there is volume;
  **time at price** (TPO) for names with none (SPX / NDX / VIX); `compass_daily.auc_method` says which, `tpo_*` keep
  the time-at-price levels for every name.

- **D23 top and bottom signs of the S&P** (2026-12-24) — one table, `trading_intel/market/turn_checks.py` (`CHECKS`): each
  sign's rule, side, grade, test numbers and data owner. The Safety card, the Auction tab line, the Discord post and the
  saved row (`signals` TURN_WATCH) read it. A new sign is one new line there, never its own alert. Mithil 12/24: "create a
  table like this with one source of truth". Big-day hold = +3% close under the 200-day, next 3 closes at or above it.

## Not claimed

OI + volume is not dealer inventory. Matched OI is not proof of boxes. A zero crossing is not a turning point by
itself. The max gamma level is not a pin. Black-76 on SPY / QQQ / stocks is an approximation of American options.

## Copies still to move onto defs (stage 4)

The three allow-lists in `tests/greeks/test_defs_registry.py` are the live to-do list (12/12: 29 files with their
own Black-Scholes, 32 flip / zero-crossing functions, 16 modules reading vendor or page files; 12/13: 28 / 32 / 16 -
`flip_point.gex_flip` now runs on the house clock + flip engine; old-vs-standard test `claude/old-vs-standard-test-20261213.md`).
