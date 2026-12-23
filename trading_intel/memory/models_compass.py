"""Compass tables (2026-11-20, Macro view). Both DERIVED and rebuildable from owner tables:

compass_daily   one row per name per session: the Compass read (return, sigma-move vs options, HV10 / HV30,
                IV30 + its 1-year rank, carry, term, skew, Bollinger %B, dark short ratio, $ premium,
                walls / flip) plus the scanner hits of that day (``flags``), so every scanner can be scored later.
                2026-11-22 (0075): + volume shelves (vp_*: 3-month / 1-year busiest price and 70% value area from
                daily bars), dollar volume + its rank (dv_*), signed option tape from tas_daily_flow (tas_*), and the
                convexity buckets as scanner flags (cx_up / cx_down / cx_rich / cx_avoid). ONE per-name daily table:
                every per-name read goes here (single source of truth) - no side tables that copy these numbers.
Created by the hand-written migration ``0068_compass`` (never autogenerate); auction_daily (the bars_1m auction
read: VWAP +- sigma, volume profile POC / VAH / VAL, initial balance, day type, open / close vs value, poor high /
low) folded into compass_daily columns by 0076 (one row per name per session - CLAUDE.md hard rule 8). Descriptors only (rule 4).
Units: returns / ratios as fractions, vols as decimals (0.25 = 25%), sigma_move in sigmas, premium in USD.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from trading_intel.memory.models import Base

# auction (from bars_1m) - compass_daily columns since 0076 (auction_daily folded in). Map: C.auction() key -> column
AUCTION_COLS = {"open": "auc_open", "high": "auc_high", "low": "auc_low", "close": "auc_close", "vwap": "vwap",
                "vwap_sd": "vwap_sd", "poc": "poc", "vah": "vah", "val": "val", "ib_high": "ib_high", "ib_low": "ib_low"}
COMPASS_FLOATS = (
    "close ret1 ret5 ret20 sigma_move hv10 hv30 iv30 iv_rank carry ts_30_90 skew25 skew_rank bb_pctb "
    "dark_ratio dark_z prem_usd prem_x20 call_share gex gex_flip call_wall put_wall "
    # 2026-11-22 (0075): volume shelves from daily bars, dollar volume, signed option tape (tas_daily_flow)
    "vp_poc_3m vp_val_3m vp_vah_3m vp_poc_1y vp_val_1y vp_vah_1y dv_usd dv_x20 "
    "tas_prem_usd tas_buy_pct tas_net_delta_usd tas_net_cp_usd "
    # 2026-12-02 (0088, skew board): 60-day skew + its 1-year rank, IV60, 30-day skew as a share of IV30, option
    # liquidity (20-session average contracts a day, today's open interest)
    "skew25_60 skew_rank60 iv60 skew_pct opt_vol20 opt_oi "
    # 2026-12-22 (0121, one IV / skew owner): IV90 and the two 30-day 25-delta wings behind skew25
    "iv90 put25_30 call25_30"
).split()


class CompassDaily(Base):
    __tablename__ = "compass_daily"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    grp: Mapped[str | None] = mapped_column(String(16))          # grid group (Indices, Bonds ...) or 'stock'
    iv_src: Mapped[str | None] = mapped_column(String(16))       # cvforge_bank / convex_eod / hv20
    flags: Mapped[str | None] = mapped_column(String(400))       # comma list of scanner ids hit that day
    dv_rank: Mapped[int | None] = mapped_column(Integer)          # today's $ volume rank in the bars window (1 = top)
    dv_days: Mapped[int | None] = mapped_column(Integer)          # days ranked
    dv_last_comp: Mapped[date | None] = mapped_column(Date)       # last earlier day with $ volume >= today's
    # auction read of the session from bars_1m (0076; was auction_daily) - written by the compass "auction" step
    day_type: Mapped[str | None] = mapped_column(String(12))        # trend / normal / neutral
    open_vs_value: Mapped[str | None] = mapped_column(String(8))    # above / in / below the prior value area
    close_vs_value: Mapped[str | None] = mapped_column(String(8))   # above / in / below today's value area
    poor_high: Mapped[bool | None] = mapped_column(Boolean)
    poor_low: Mapped[bool | None] = mapped_column(Boolean)
    auc_minutes: Mapped[int | None] = mapped_column(Integer)         # 1-minute bars used
    # 0111 (2026-12-13, auction for every symbol): which profile made poc/vah/val ('volume', or 'time' = time at
    # price for names with no traded volume, e.g. SPX / NDX / VIX), plus the time-at-price levels for every name
    auc_method: Mapped[str | None] = mapped_column(String(8))
    tpo_poc: Mapped[float | None] = mapped_column(Float)
    tpo_vah: Mapped[float | None] = mapped_column(Float)
    tpo_val: Mapped[float | None] = mapped_column(Float)
    # ETF board numbers (0077; was etf_board_daily) - written ONLY by the etf_board job for its 48 ETFs
    mo3: Mapped[int | None] = mapped_column(Integer)                 # momentum count -3..3 (etf_board/calc.py)
    board_minutes: Mapped[int | None] = mapped_column(Integer)       # 1-minute bars behind buy/sell $
    rot_read: Mapped[str | None] = mapped_column(String(16))        # hidden-rotation call (0080; etf_board/rotation.py)
    rot_score: Mapped[int | None] = mapped_column(Integer)           # legs + RS, -5..+5
    impl_corr_30d: Mapped[float | None] = mapped_column(Float)       # sector implied correlation (0083; etf_board)
    impl_corr_cover: Mapped[float | None] = mapped_column(Float)     # fund weight behind it (0..1)
    # where skew25 / skew25_60 / iv30 / iv60 came from (0088): 'bank' = the nightly chain bank,
    # 'hist' = the one-time history pull (CVForge daily option closes, jobs/skew_history.py)
    # 2026-12-22 (0121): 'own' = our IV from the closing chain's PRICES (jobs/house_vol.py; iv_src own_od / own_cvx says
    # whose prices), which wins over 'bank'; vol_why = why a vol number is blank
    skew_src: Mapped[str | None] = mapped_column(String(8))
    vol_why: Mapped[str | None] = mapped_column(String(120))
    computed_at: Mapped[datetime | None] = mapped_column(DateTime)


BOARD_FLOATS = ("buy_usd sell_usd bsr strength building price_vol stretch mo1 mo2 relvol chg_open corr10_qqq "
                "corr20_qqq").split()
# factor model (0078; was equity_stock_factors) - written ONLY by the equity_daily job: style exposures (z-scores vs
# the S&P 1500 that day) + fx_resid = the stock's own move that day (return not explained by market/sector/styles)
FACTOR_COLS = {s: f"fx_{s}" for s in ("momentum", "size", "value", "beta", "volatility", "quality", "growth", "resid")}
for _c in (*COMPASS_FLOATS, *AUCTION_COLS.values(), *BOARD_FLOATS, *FACTOR_COLS.values()):
    setattr(CompassDaily, _c, mapped_column(_c, Float, nullable=True))

# batch5 (2026-12-01, 0086): all-stock technical study, written ONLY by the tech_study job (maths:
# market/tech_study.py) - every stock with equity_bars, so most of these rows carry no Compass read (grp NULL).
# Ripster 5/12 + 34/50 clouds daily (_d) / weekly (_w), MA slopes, Fibonacci in the 126-session swing, 20-day breaks.
TECH_INTS = ("c512_d", "c3450_d", "c3450_days", "c512_w", "c3450_w")
TECH_FLOATS = ("cloud_dist", "slope20", "slope50", "slope200", "swing_hi", "swing_lo", "fib_pos", "fib_near",
               "fib_near_px", "hi20", "lo20", "atr14", "relvol", "dv20")
TECH_BOOLS = ("above200", "swing_up", "bo20", "bd20")
TECH_COLS = {c: f"tc_{c}" for c in (*TECH_INTS, *TECH_FLOATS, *TECH_BOOLS, "setup")}
for _c in TECH_INTS:
    setattr(CompassDaily, f"tc_{_c}", mapped_column(f"tc_{_c}", Integer, nullable=True))
for _c in TECH_FLOATS:
    setattr(CompassDaily, f"tc_{_c}", mapped_column(f"tc_{_c}", Float, nullable=True))
for _c in TECH_BOOLS:
    setattr(CompassDaily, f"tc_{_c}", mapped_column(f"tc_{_c}", Boolean, nullable=True))
CompassDaily.tc_setup = mapped_column("tc_setup", String(24), nullable=True)


# stage scan (2026-12-02, 0089): written ONLY by the stage_scan job (maths: equity/sata.py) - every liquid NYSE +
# Nasdaq stock. sa_w / sa_d = our 0-10 stage score on weekly / daily bars, sa_stage = 2A / 2 / 2B / 2B- / 3 / 4A /
# 4 / 4B / 1 / 1/3, sa_mrs = weekly Mansfield RS vs SPY (%), sa_next = the price that changes the stage.
STAGE_COLS = ("sa_w", "sa_d", "sa_stage", "sa_mrs", "sa_next")
CompassDaily.sa_w = mapped_column("sa_w", Integer, nullable=True)
CompassDaily.sa_d = mapped_column("sa_d", Integer, nullable=True)
CompassDaily.sa_stage = mapped_column("sa_stage", String(4), nullable=True)
CompassDaily.sa_mrs = mapped_column("sa_mrs", Float, nullable=True)
CompassDaily.sa_next = mapped_column("sa_next", Float, nullable=True)
# 2026-12-10 (0100, Stock tab): flip-watch checks (scripts/stock_feed.py) + the night's local-AI read of the name
CompassDaily.fw_drop = mapped_column("fw_drop", Boolean, nullable=True)
CompassDaily.fw_skew = mapped_column("fw_skew", Boolean, nullable=True)
CompassDaily.fw_calls = mapped_column("fw_calls", Boolean, nullable=True)
CompassDaily.fw_n = mapped_column("fw_n", Integer, nullable=True)
CompassDaily.ai_read = mapped_column("ai_read", Text, nullable=True)
CompassDaily.ai_at = mapped_column("ai_at", DateTime, nullable=True)
CompassDaily.ai_model = mapped_column("ai_model", String(40), nullable=True)
# 2026-12-10 (0104, cross-asset vol board): written ONLY by scripts/cross_asset_vol_report.py for its ~19 ETFs
# (vol/cross_asset.py). Vols as decimals, percentiles 0-100, xv_term in vol points (6-month minus 1-month IV).
XV_FLOATS = ("xv_iv30", "xv_rv30", "xv_iv_pct", "xv_iv_z", "xv_spread_pct", "xv_cone", "xv_term")
for _c in XV_FLOATS:
    setattr(CompassDaily, _c, mapped_column(_c, Float, nullable=True))
CompassDaily.xv_signal = mapped_column("xv_signal", String(24), nullable=True)
# 2026-12-12 (0110, D18 price names): the day marks, written ONLY by scripts/cvxmap/price_feed.py 5 minutes after the
# close (trading_intel/market/prices.py). Close stays in equity_bars. Night = futures 18:00 the evening before -> 09:30
# (cash index = futures minus the futures-cash gap at the last close); day = night + RTH.
PX_FLOATS = ("px_open", "px_rth_high", "px_rth_low", "px_night_high", "px_night_low", "px_pre_high", "px_pre_low",
             "px_day_high", "px_day_low")
for _c in PX_FLOATS:
    setattr(CompassDaily, _c, mapped_column(_c, Float, nullable=True))
# 2026-12-23 (0123): what was stored nowhere, for every stock. Written ONLY by jobs/price_marks (evening, started by the
# price owner). px_post_* = the close -> 20:00. px_ext_src set = pre-market and after-hours of that day are final (the
# vendor's 04:00-20:00 minute bars; a blank high / low then means nobody traded). px_ath .. = the records since px_hist_from,
# split-adjusted; *_on = the day (before 2023 the Monday of the week).
PX_REC_FLOATS = ("px_post_high", "px_post_low", "px_ath", "px_ath_close", "px_atl", "px_atl_close")
PX_REC_DATES = ("px_ath_on", "px_ath_close_on", "px_atl_on", "px_atl_close_on", "px_hist_from")
for _c in PX_REC_FLOATS:
    setattr(CompassDaily, _c, mapped_column(_c, Float, nullable=True))
for _c in PX_REC_DATES:
    setattr(CompassDaily, _c, mapped_column(_c, Date, nullable=True))
CompassDaily.px_ext_src = mapped_column("px_ext_src", String(12), nullable=True)
# 2026-12-19 (0114, near-dated vanna): written ONLY by trading_intel/greeks/vanna_near.py (nightly, start of stock_feed).
# vn_near = $bn dealer delta per +1 IV pt from contracts 1-8 days out (house VEX, naive sign, OI); vn_near_oi = $ per
# near contract; vn_z = vs the name's own prior 15 sessions; vn_room = vn_z <= -0.85. Descriptor - NOT an up signal
# (12/19 test, claude/nve-near-test-20261219.md): low = little near positioning holding the price, moves either way.
VN_FLOATS = ("vn_near", "vn_near_oi", "vn_z")
for _c in VN_FLOATS:
    setattr(CompassDaily, _c, mapped_column(_c, Float, nullable=True))
CompassDaily.vn_room = mapped_column("vn_room", Boolean, nullable=True)
# 2026-12-21 (0118, anchored VWAP swing scan): written ONLY by scripts/stock_vwap.py (nightly, end of stock_feed) for every
# stock with daily bars. Maths: market/avwap.py. av_ytd / av_high / av_low / av_vol = the average price paid since Jan 1 /
# the 52-week high / the 6-month low / the 6-month biggest-volume day; av_state TURN / AT LINE / ABOVE / BELOW / MIXED;
# av_n = rising lines the dip touched; av_stop; av_5up = 5-day average not falling. Descriptor, no edge in the 12/21 test.
AV_FLOATS = ("av_ytd", "av_high", "av_low", "av_vol", "av_stop")
for _c in AV_FLOATS:
    setattr(CompassDaily, _c, mapped_column(_c, Float, nullable=True))
CompassDaily.av_state = mapped_column("av_state", String(8), nullable=True)
CompassDaily.av_n = mapped_column("av_n", Integer, nullable=True)
CompassDaily.av_5up = mapped_column("av_5up", Boolean, nullable=True)
