"""Who owns each number (2026-12-23). Mithil 12/23 "how to audit again for every data we pull like this".

For every number we show per stock: its ONE owner column and every other stored column that holds the same thing, with the
reason it may stay. ``tests/test_number_owners.py`` fails when a table gains such a column that is not listed, so a new copy
cannot slip in. ``scripts/number_audit.py NVDA`` prints what each one holds, side by side. Reasons:
  stamp   the value at the moment of that pull or trade; the maths of that row needs it. Never shown as the number.
  raw     what a vendor or a scan sent, at its own grain; the owner is built from such rows.
  view    a database view of the owner, no second copy.
  other   a different book, method or horizon that only shares the name; must be labelled with it when shown.
  mirror  written by its job FROM the owner's number, no calculation of its own (the row needs it beside its own columns).
          ``mirror_check`` (nightly, data_watch) reports the ones that drifted.
  old     history only: no job writes it any more and no page reads it. To drop in a later migration.
  copy    the same number stored twice. TO REMOVE: this group may only get shorter (COPIES_MAX in the test).
Per-contract tables (strike / expiry) are left out: their prices and IVs belong to the contract."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

KINDS = ("stamp", "raw", "view", "other", "mirror", "old", "copy")
# tables with several rows per stock and day: the row that is the same thing as the owner's number (2026-12-23: the audit took
# "the newest row" and compared a 180-day skew with the 30-day owner)
SLICE = {"skew_snapshots": "horizon_dte = 30", "vol_richness": "horizon_dte = 30", "wall_levels": "dte_max = 60 and book = 'eod'"}
CONTRACT_COLS = {"strike", "expiry", "expiration", "iid"}


@dataclass(frozen=True)
class Number:
    label: str
    owner: str                      # table.column
    pattern: str                    # column names that may hold it
    others: dict[str, str]          # table.column -> kind


def _n(label: str, owner: str, pattern: str, **kinds: str) -> Number:
    return Number(label, owner, pattern, {c: k for k, cols in kinds.items() for c in cols.split()})


NUMBERS: tuple[Number, ...] = (
    _n("close", "equity_bars.close", r"^(close|price|spot|last|last_price|auc_close|underlying_price|.*market_price)$",
       view="desk_bars.close quotes_daily.close",
       raw="bars_1m.close bars_15m.close futures_l1_1s.last equity_bars_week_old.close",
       stamp="delta_flow.spot desk_gamma_daily.spot desk_und_daily.price dt_events.price flow_und_daily.price gex_rolling.spot "
             "gex_transition_daily.spot greeks_snapshots.spot iv_tenor_snapshots.spot map_daily.spot oi_chain_daily.spot "
             "pre_earnings_straddle.spot pull_coverage.spot sd_levels.spot sector_snapshots.spot sentiment_snapshots.price "
             "straddle_snapshots.spot swing_features.spot tilt_events.spot vol_surface_cm.spot wall_levels.spot",
       other="compass_daily.auc_close",
       copy="compass_daily.close equity_candidates.close map_daily.close desk_names.price"),
    _n("day high", "equity_bars.high", r"^(high|px_rth_high|auc_high)$", view="desk_bars.high quotes_daily.high",
       raw="bars_1m.high bars_15m.high equity_bars_week_old.high", other="compass_daily.auc_high compass_daily.px_rth_high",
       copy="map_daily.high"),
    _n("day low", "equity_bars.low", r"^(low|px_rth_low|auc_low)$", view="desk_bars.low quotes_daily.low",
       raw="bars_1m.low bars_15m.low equity_bars_week_old.low", other="compass_daily.auc_low compass_daily.px_rth_low",
       copy="map_daily.low"),
    _n("open", "equity_bars.open", r"^(open|px_open|auc_open)$", view="desk_bars.open quotes_daily.open",
       raw="bars_1m.open bars_15m.open equity_bars_week_old.open", other="compass_daily.auc_open compass_daily.px_open"),
    _n("all-time high", "compass_daily.px_ath", r"(^|_)ath$|all_time_high"),
    _n("all-time low", "compass_daily.px_atl", r"(^|_)atl$|all_time_low"),
    _n("30-day IV", "compass_daily.iv30", r"^(iv30|iv_30d|atm_iv|iv_atm|atm_iv_30d|xv_iv30|iv)$",
       raw="greeks_snapshots.iv30 greeks_snapshots.atm_iv iv_tenor_snapshots.iv_atm vol_surface_cm.iv desk_und_daily.iv",
       stamp="gex_transition_daily.atm_iv map_daily.atm_iv straddle_snapshots.iv pre_earnings_straddle.atm_iv",
       other="sd_levels.iv_30d compass_daily.xv_iv30", old="sector_snapshots.atm_iv",
       mirror="oi_chain_daily.atm_iv_30d skew_snapshots.atm_iv swing_features.atm_iv vol_richness.iv_atm"),
    _n("25-delta skew", "compass_daily.skew25", r"^(skew25|skew25_30|skew_25d|rr_?25d?|fw_skew)$", raw="greeks_snapshots.skew25_30",
       other="compass_daily.fw_skew", old="sector_snapshots.rr25",
       mirror="skew_snapshots.rr_25d swing_features.skew_25d vol_richness.skew_25d"),
    _n("net gamma", "compass_daily.gex", r"^(gex|gex_total|net_gex|total_gex|st_gex|net_gxoi|gxoi|net_gamma_dollars|gex_at_spot_bn)$",
       raw="desk_und_daily.gxoi flow_und_daily.gxoi greeks_snapshots.gex_total",
       other="sd_levels.gex_at_spot_bn desk_gamma_daily.st_gex gex_rolling.gex_total gex_transition_daily.net_gex "
             "map_daily.net_gamma_dollars desk_gamma_daily.total_gex "      # the last one: the owner's row in dollars per 1%
             "oi_chain_daily.net_gxoi",      # full chain from 12/23 on (stocks); before 11/23 strikes near the price only
       old="sector_snapshots.net_gex", mirror="swing_features.gex"),
    _n("gamma flip", "sd_levels.gamma_flip",      # SPX, SPY, QQQ; other stocks have compass_daily only
       r"^(gamma_flip|gex_flip|flip|book_flip|day_flip)$",
       other="greeks_snapshots.gex_flip map_daily.book_flip map_daily.day_flip gex_transition_daily.flip",
       old="sector_snapshots.gex_flip", copy="compass_daily.gex_flip"),
    _n("call wall", "wall_levels.call_wall", r"^call_wall$",
       old="sector_snapshots.call_wall", mirror="compass_daily.call_wall oi_chain_daily.call_wall"),
    _n("put wall", "wall_levels.put_wall", r"^put_wall$",
       old="sector_snapshots.put_wall", mirror="compass_daily.put_wall oi_chain_daily.put_wall"),
    _n("option volume, calls", "oi_chain_daily.call_volume", r"^call_volume$",
       raw="desk_und_daily.call_volume flow_und_daily.call_volume greeks_snapshots.call_volume"),
    _n("open interest, calls", "oi_chain_daily.call_oi", r"^call_oi$", raw="greeks_snapshots.call_oi"),
    _n("20-day realized vol", "quotes_daily.rv20", r"^rv20$", mirror="swing_features.rv20"),
    _n("30-day realized vol", "compass_daily.hv30", r"^(hv30|rv30|xv_rv30)$", other="compass_daily.xv_rv30"),
    _n("company size", "equity_bars.market_cap", r"^(market_cap|mkt_cap|market_cap_usd)$", copy="desk_names.market_cap"),
    _n("sector", "equity_profiles.sector", r"^sector$",
       copy="desk_names.sector equity_candidates.sector tickers.sector"),
    _n("beta", "compass_daily.fx_beta", r"^(beta|fx_beta)$", other="fundamentals_snapshots.beta", copy="desk_names.beta"),
    _n("dark share", "compass_daily.dark_ratio", r"^(dark_ratio|short_volume_ratio)$",
       raw="short_interest_snapshots.short_volume_ratio"),
    _n("float", "equity_profiles.shares_float", r"^(shares_float|float_shares)$", raw="letf_shares_snapshots.float_shares"),
    _n("stage", "equity_stages.stage", r"^(stage|sa_stage)$", other="compass_daily.sa_stage"),
)


def candidates(metadata: Any, number: Number) -> set[str]:  # noqa: ANN401
    """Every per-stock column in the database whose name says it may hold this number."""
    import re

    rx, out = re.compile(number.pattern), set()
    for name, t in metadata.tables.items():
        cols = set(t.c.keys())
        if cols & {"symbol", "root", "underlying"} and not cols & CONTRACT_COLS:
            out |= {f"{name}.{c}" for c in cols if rx.search(c)}
    return out


def copies() -> list[str]:
    """The same number stored twice, still to remove."""
    return sorted(c for n in NUMBERS for c, k in n.others.items() if k == "copy")


DAY_COL = {"skew_snapshots": "ts", "vol_richness": "ts", "swing_features": "ts", "oi_chain_daily": "ts",
           "compass_daily": "date", "quotes_daily": "date", "wall_levels": "ts"}
DRIFT = 0.005


def mirrors() -> list[tuple[str, str]]:
    """(mirror column, its owner column)."""
    return [(c, n.owner) for n in NUMBERS for c, k in n.others.items() if k == "mirror"]


def mirror_check(session: Any, day: Any) -> list[str]:  # noqa: ANN401
    """Mirrors that no longer show the owner's number on ``day``, in plain words. Names neither side has are not counted."""
    from sqlalchemy import text

    out = []
    for m, o in mirrors():
        (mt, mc), (ot, oc) = m.split("."), o.split(".")
        where = "".join(f" and {a}." + SLICE[t].replace(" and ", f" and {a}.") for a, t in (("m", mt), ("o", ot)) if t in SLICE)
        n, bad = session.execute(text(
            f"select count(*), sum(case when abs(m.{mc} - o.{oc}) > {DRIFT} * abs(o.{oc}) + 1e-9 then 1 else 0 end) "  # noqa: S608
            f"from {mt} m join {ot} o on o.symbol = m.symbol and o.{DAY_COL[ot]} = m.{DAY_COL[mt]} "
            f"where m.{DAY_COL[mt]} = :d and m.{mc} is not null and o.{oc} is not null{where}"), {"d": day}).one()
        if bad and bad > 0.02 * n:
            out.append(f"{m} shows something else than its owner {o} on {bad} of {n} names")
    return out
