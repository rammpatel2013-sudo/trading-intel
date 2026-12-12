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
  Basis "activity" = prior-close OI + today's volume (the map's official basis). It is a house proxy, NOT observed
  dealer inventory; calls +, puts − is an assumption ("modeled gamma").
- **D6 flip** — `flip_scan(book, step, em, kind)`: every crossing; official = nearest to spot inside 3 expected
  moves, strike-step grid + straight-line interpolation (the map's method). Fine grid + Brent are diagnostics.
  Each crossing carries distance (points, EMs), slope, gross, edge flag (strikes do not reach 1.5 EM beyond it).
  "Gamma flip" is only the gamma crossing; vanna / charm crossings are zero crossings.
- **D7 walls** — owner `trading_intel/greeks/wall_def.py` (`walls_from_rows`; `defs.walls` is its array form; `oi_chain_daily` holds the SQL twin, kept equal by `tests/test_wall_def.py`): official = raw OI + today's volume; the matched
  same-strike call/put OI version is shown beside it (a sensitivity view, not proof of boxes). Call wall at or
  above spot, put wall at or below, each side ranked on its own, ties to the nearer strike.
- **D8 ATM IV** — `atm_iv_at_forward` (one expiry, call/put pair at K = F), `iv_at_horizon` (total-variance
  interpolation; never extrapolates; nearest within 7 days labelled "near"; term points outside 2–200% or 2.5× off
  the median term IV are dropped). The 08:35 vendor book has broken IVs on some expiries: callers on that book use
  our own IVs from the quote mids (`market.clean_iv.book_fix`, as `get_walls` does).
- **D9 realized vol** — `realized_vol(closes, n)`: sample stdev of log returns × √252, decimal.
- **D10 books** — `book_expiries(expiries, asof, book)`: `0dte`, `next`, `week` (through this week's last trading
  day; on that day it equals 0dte — show one line), `month` (through the monthly expiry), `all`.
- **D12 expected move** — `expected_move(S, iv_h, n)`, `trading_sessions_between(start, end)` (what is left of
  today + full sessions; overnight counts).
- **D14–D17** — vomma, speed, zomma in `greeks`; exposures `volga` and `dgex_1pct` (includes the 2·S²·Γ term);
  `max_abs_level` = "max gamma level" (not a pin).

## Not claimed

OI + volume is not dealer inventory. Matched OI is not proof of boxes. A zero crossing is not a turning point by
itself. The max gamma level is not a pin. Black-76 on SPY / QQQ / stocks is an approximation of American options.

## Copies still to move onto defs (stage 4)

The three allow-lists in `tests/greeks/test_defs_registry.py` are the live to-do list (12/12: 29 files with their
own Black-Scholes, 32 flip / zero-crossing functions, 16 modules reading vendor or page files).
