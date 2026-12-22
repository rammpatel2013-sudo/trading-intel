"""FastMCP server — exposes the trading-intel read layer to Claude Desktop.

Composition root: instantiates ``Settings``, the session factory, and the
local ``OllamaProvider`` once, then registers the tools from
``trading_intel.mcp.tools`` against those shared resources.

The server runs locally (STDIO transport by default — what Claude Desktop
wants). Each tool call opens a short-lived session via the session
factory; nothing is held across calls.

Manual run:
    python -m trading_intel.mcp.server
    trading-intel-mcp                       # via the project script
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session, sessionmaker

from trading_intel.config import Settings, get_settings
from trading_intel.mcp import em_tools as em
from trading_intel.mcp import cockpit_live as ckl
from trading_intel.mcp import extra_tools as et
from trading_intel.mcp import tools as t
from trading_intel.mcp import profile_tool as pt
from trading_intel.mcp import index_bigtrades_tool as ibt
from trading_intel.mcp import telegram_tool as tgt
from trading_intel.mcp import exposure_tools as ext
from trading_intel.mcp import vol_tools as vt
from trading_intel.mcp import phase5_tools as p5t
from trading_intel.mcp import skew_scan_tool as sst
from trading_intel.memory.db import make_session_factory
from trading_intel.synthesis.llm import LLMProvider, OllamaProvider

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from trading_intel.clients import OptionsDataSource


def build_server(
    settings: Settings | None = None,
    *,
    llm: LLMProvider | None = None,
    session_factory: sessionmaker[Session] | None = None,
    source: OptionsDataSource | None = None,
) -> FastMCP:
    """Construct the FastMCP server with tools wired against shared resources.

    Arguments are injectable so tests can hand in a SQLite session factory and
    a stub ``LLMProvider`` without touching real Ollama or Postgres.
    """
    from fastmcp import FastMCP  # local import keeps fastmcp out of test collection

    settings = settings or get_settings()
    llm = llm or OllamaProvider(settings)
    session_factory = session_factory or make_session_factory(settings)

    mcp = FastMCP(name="trading-intel")

    # Lazy live-data source: only logs into Convex when a live tool (time & sales)
    # is actually called, so the DB-backed tools still work if Convex is down and
    # the server never blocks on a vendor login at startup.
    _src_cache: dict[str, OptionsDataSource] = {}

    def get_source() -> OptionsDataSource:
        if "src" not in _src_cache:
            if source is not None:
                _src_cache["src"] = source
            else:
                from trading_intel.clients.convex import ConvexClient

                _src_cache["src"] = ConvexClient(settings)
        return _src_cache["src"]

    @mcp.tool()
    def get_watchlist_regime(
        symbols: list[str] | None = None,
        history_days: int = 30,
        weekly_days: int = 7,
    ) -> dict[str, Any]:
        """Watchlist regime-descriptor table. Descriptors only — never a signal."""
        with session_factory() as session:
            return t.get_watchlist_regime(
                session,
                symbols,
                settings=settings,
                history_days=history_days,
                weekly_days=weekly_days,
            )

    @mcp.tool()
    def get_watchlist_flow(symbols: list[str] | None = None) -> dict[str, Any]:
        """Latest options-flow snapshot per symbol (descriptive)."""
        with session_factory() as session:
            return t.get_watchlist_flow(session, symbols, settings=settings)

    # ── EM-break / gamma burn-off system (McGraw pattern) ──────────────
    @mcp.tool()
    def get_earnings_calendar(symbol: str | None = None, days: int = 30) -> dict[str, Any]:
        """Upcoming earnings dates (banked earn_cal). Anchors the EM-break system."""
        with session_factory() as session:
            return em.get_earnings_calendar(session, symbol, days=days)

    @mcp.tool()
    def get_em_break(symbol: str) -> dict[str, Any]:
        """How far the last earnings gap broke the pre-earnings expected move."""
        with session_factory() as session:
            return em.get_em_break(session, symbol)

    @mcp.tool()
    def get_gamma_burnoff(symbol: str) -> dict[str, Any]:
        """Front-expiry gamma share, decay, phase + OPEX countdown (descriptive)."""
        with session_factory() as session:
            return em.get_gamma_burnoff(session, symbol)

    @mcp.tool()
    def get_vol_control_flow(index: str = "SPY", window: int = 21) -> dict[str, Any]:
        """Vol-control (target-vol) buying pressure from the index RV roll-off."""
        with session_factory() as session:
            return em.get_vol_control_flow(session, index, window=window)

    @mcp.tool()
    def get_cta_levels(index: str = "SPX") -> dict[str, Any]:
        """CTA trend model: 1/3/6/12-month windows, each window's flip price for the next close, score,
        position $ and flows for -5%..+5% moves (McElligott-style CTA read, public replica)."""
        with session_factory() as session:
            return em.get_cta_levels(session, index)

    @mcp.tool()
    def get_spot_vol_regime(days: int = 30) -> dict[str, Any]:
        """Spot-vol regime label (McElligott read): SPX move x VIX change x skew change -> carry rally / upside
        chase / hedged sell-off / de-grossing / controlled demolition / orderly dip, 1-day + 3-day + streak."""
        from trading_intel.market.spot_vol import read_regime

        with session_factory() as session:
            return read_regime(session, days=days)

    @mcp.tool()
    def get_systematic_flow(index: str | None = None) -> dict[str, Any]:
        """Aggregate systematic (vol-control + CTA + risk-parity) buying across indices."""
        with session_factory() as session:
            return em.get_systematic_flow(session, index)

    @mcp.tool()
    def search_knowledge(
        query: str,
        kind: str = "methodology",
        k: int = 6,
        symbols: list[str] | None = None,
    ) -> dict[str, Any]:
        """Semantic search over the PDF/docx knowledge base (pgvector)."""
        with session_factory() as session:
            return t.search_knowledge(session, llm, query, kind=kind, k=k, symbols=symbols)

    @mcp.tool()
    def get_gamma_history(symbol: str, days: int = 30) -> dict[str, Any]:
        """Per-day net-GEX / flip / regime series for one ticker. Descriptors only."""
        with session_factory() as session:
            return t.get_gamma_history(session, symbol, days=days)

    @mcp.tool()
    def get_technicals(symbol: str, days: int = 120) -> dict[str, Any]:
        """Latest technical indicators (RSI/MACD/Bollinger/ATR) + candlestick patterns."""
        with session_factory() as session:
            return t.get_technicals(session, symbol, days=days)

    @mcp.tool()
    def get_skew_history(symbol: str, horizon_dte: int = 30, days: int = 60) -> dict[str, Any]:
        """25d risk-reversal (put IV - call IV) skew series for one ticker + 252d percentile."""
        with session_factory() as session:
            return t.get_skew_history(session, symbol, horizon_dte=horizon_dte, days=days)

    @mcp.tool()
    def render_report_html(symbol: str, days: int = 180) -> dict[str, Any]:
        """Write a standalone HTML chart (price + gamma levels + GEX + skew); return its path."""
        with session_factory() as session:
            return t.render_report_html(session, symbol, days=days)

    @mcp.tool()
    def get_time_and_sales(
        symbol: str | None = None, limit: int = 50, day: int = 0
    ) -> dict[str, Any]:
        """Biggest option prints, sorted by premium: the whole market, or one name if ``symbol`` is given.

        With a symbol: our own tape (tas_prints), any hour. ``day=0`` = the name's newest session with prints
        (``trade_date`` says which), 1 = the one before it. Keeps prints from about $25k (SPX / SPY / QQQ from $1k).
        No symbol: the vendor's live market-wide tape, live only during market hours.
        """
        if symbol and symbol.strip():
            with session_factory() as session:
                return t.get_symbol_time_and_sales(session, symbol, limit=limit, day=day)
        return t.get_time_and_sales(get_source(), limit=limit, day=day)

    # ── Per-strike positioning ─────────────────────────────────────────

    @mcp.tool()
    def get_walls(symbol: str, dte_max: int = 60) -> dict[str, Any]:
        """Call-wall / put-wall (top gamma-OI strikes) from the latest EOD chain."""
        with session_factory() as session:
            return et.get_walls(session, symbol, dte_max=dte_max)

    @mcp.tool()
    def get_profile(
        symbol: str,
        span: float = 0.05,
        n_points: int = 141,
        as_of: str | None = None,
        spot_ref: float | None = None,
    ) -> dict[str, Any]:
        """Per-strike dealer gamma/charm/vanna profile by spot (0DTE + all expiry).

        ``as_of`` (YYYY-MM-DD) = the book as of that day's EOD chain (before/after
        comparisons); ``spot_ref`` pins the spot ladder so two dates share a grid.
        """
        from datetime import date as _date

        d = _date.fromisoformat(as_of) if as_of else None
        with session_factory() as session:
            return pt.get_profile(
                session, symbol, span=span, n_points=n_points, as_of=d, spot_ref=spot_ref
            )

    @mcp.tool()
    def get_straddle(symbol: str, dte_max: int = 400) -> dict[str, Any]:
        """ATM straddle price + expected-move range + day-over-day decay (latest EOD chain)."""
        with session_factory() as session:
            return et.get_straddle(session, symbol, dte_max=dte_max)

    @mcp.tool()
    def get_oi_changes(
        symbol: str, dte_max: int = 60, top: int = 15, day: str | None = None
    ) -> dict[str, Any]:
        """Biggest day-over-day open-interest changes per strike (latest EOD snapshot).

        ``day`` (YYYY-MM-DD) reads the book stamped on or before that day instead of the newest.
        For SPX far-dated builds (upside calls, far puts, block opens) use get_far_builds.
        """
        from datetime import date as _date

        d = _date.fromisoformat(day[:10]) if day else None
        with session_factory() as session:
            return et.get_oi_changes(session, symbol, dte_max=dte_max, top=top, day=d)

    @mcp.tool()
    def get_index_bigtrades(trade_date: str | None = None, limit: int = 60) -> dict[str, Any]:
        """Biggest stored INDEX option prints (SPX/SPY/QQQ), grouped into structures.

        Reads tas_prints source='convex_index'; groups size-matched legs by
        leg_group (spreads / flies / calendars / rolls), singletons as outrights.
        ``side`` is the per-leg aggressor, NOT the trade direction — never sum it.
        """
        with session_factory() as session:
            return ibt.get_index_bigtrades(session, trade_date=trade_date, limit=limit)

    @mcp.tool()
    def get_gex_term(symbol: str) -> dict[str, Any]:
        """Rolling total GEX + per-expiration term structure for one ticker (latest EOD)."""
        with session_factory() as session:
            return et.get_gex_term(session, symbol)

    @mcp.tool()
    def get_live_gex(symbol: str) -> dict[str, Any]:
        """Latest intraday per-strike net GEX profile (live gamma map) for one ticker."""
        with session_factory() as session:
            return et.get_live_gex(session, symbol)

    @mcp.tool()
    def get_intraday_flow(symbol: str) -> dict[str, Any]:
        """Intraday 0DTE/1DTE volume-weighted gamma/delta/vanna/charm build for one ticker."""
        with session_factory() as session:
            return et.get_intraday_flow(session, symbol)

    @mcp.tool()
    def get_cockpit_live(symbol: str = "SPX") -> dict[str, Any]:
        """LIVE market read from the cockpit's own files (updated every minute) - use this for
        "what is the market doing now". Price, 0DTE expected move, dealer gamma at spot (long /
        short), flip, call / put walls, today's 0DTE flow (calls & puts bought vs sold, lean),
        live 0DTE skew (25-delta risk reversal, put wing), term structure, VIX. SPX, SPY or QQQ.
        (get_live_gex / get_intraday_flow read DB tables that are no longer fed.)"""
        return ckl.get_cockpit_live(settings, symbol)

    @mcp.tool()
    def get_data_sources(concept: str = "live_volume") -> dict[str, Any]:
        """Every place live volume can be pulled from, in the order we try them, with the share of SPX 0DTE volume each
        one supplied last and when it was last healthy. Use when volume looks wrong or a feed is down."""
        from trading_intel.market.data_sources import get_data_sources as _read

        with session_factory() as session:
            return _read(session, concept)

    @mcp.tool()
    def get_cockpit_surface(symbol: str = "SPX") -> dict[str, Any]:
        """LIVE gamma / vanna by expiry and ATM IV by expiry from the cockpit's Surface feed, plus the
        measured spot-vol beta (vol points per +1% move). SPX only."""
        return ckl.get_cockpit_surface(settings, symbol)

    # ── Vol complex ────────────────────────────────────────────────────

    @mcp.tool()
    def get_vol_richness(symbols: list[str] | None = None, horizon_dte: int = 30) -> dict[str, Any]:
        """Latest IV-vs-forecast-RV richness scan per symbol (VRP percentile, rich/cheap)."""
        with session_factory() as session:
            return et.get_vol_richness(session, symbols, settings=settings, horizon_dte=horizon_dte)

    @mcp.tool()
    def get_vix(days: int = 60) -> dict[str, Any]:
        """VIX complex daily series: VIX/VVIX/MOVE, credit OAS, term structure, VRP."""
        with session_factory() as session:
            return et.get_vix(session, days=days)

    @mcp.tool()
    def get_squeezemetrics(days: int = 60, window: int = 252) -> dict[str, Any]:
        """SqueezeMetrics DIX/GEX daily series + trailing-year percentile lane (low/mid/high)."""
        with session_factory() as session:
            return et.get_squeezemetrics(session, days=days, window=window)

    @mcp.tool()
    def get_index_skew(days: int = 60) -> dict[str, Any]:
        """Index-level skew & VIX-decomposition series (Cboe SKEW, SDEX, tail-hedge score)."""
        with session_factory() as session:
            return et.get_index_skew(session, days=days)

    @mcp.tool()
    def get_iv_tenor(
        symbols: list[str] | None = None,
        tenor_dte: int | None = None,
        days: int = 90,
    ) -> dict[str, Any]:
        """Constant-maturity forward IV for index ETFs (QQQ/SPY/SPX).

        ATM IV + 15Δ/25Δ call/put wings at fixed 1M (30d) / 3M (90d) tenors, plus
        the derived 25Δ/15Δ risk reversals. ``symbols``/``tenor_dte`` optional
        filters; returns the daily series + the latest row per (symbol, tenor).
        """
        with session_factory() as session:
            return et.get_iv_tenor(session, symbols=symbols, tenor_dte=tenor_dte, days=days)

    @mcp.tool()
    def get_vol_surface_cm(symbol: str = "SPX", compare_sessions: int = 5) -> dict[str, Any]:
        """Constant-maturity delta-vol surface (the ^SPX vol-surface-changes board).

        The full smile (5Δ..50Δ ATM, both wings) at fixed forward rungs
        (7/14/21/30/60/90d) for today + a prior compare date (~weekly), so the
        vol CHANGE is same-horizon. Returns rows_now / rows_prior for the board.
        """
        with session_factory() as session:
            return et.get_vol_surface_cm(session, symbol=symbol, compare_sessions=compare_sessions)

    @mcp.tool()
    def get_confluence(
        symbol: str = "SPX", date: str | None = None, window: float = 25.0
    ) -> dict[str, Any]:
        """SPX confluence read-out: price zones where several independent level layers agree.

        Five layers — greek peaks (vomma / speed / dealer gamma zero), OI clusters,
        VIX-option strikes mapped to SPX, price memory (SMAs, swings, prior month,
        anchored VWAP), crowded strikes (22/25-delta + big index structures) — merged
        within ``window`` SPX points. KEY = 3+ layers. Includes change since the prior
        read-out and a data-gaps list. ``date`` = YYYY-MM-DD (latest when omitted).
        Reads the stored nightly JSON, computing from banked tables if missing. Read-only.
        Positioning read, not a trade signal.
        """
        with session_factory() as session:
            return et.get_confluence(session, symbol=symbol, day=date, window=window)

    @mcp.tool()
    def get_rv_rolloff(
        symbol: str = "SPY",
        window: int = 21,
        horizon: int = 10,
    ) -> dict[str, Any]:
        """Realized-vol roll-off projection: how trailing-window RV drifts as old days age out.

        Projects the trailing-``window`` (default 21d) realized vol forward
        ``horizon`` sessions on a calm-tape assumption, so you can see the
        mechanical RV floor that big past moves leave behind as they drop out of
        the window (Doc McGraw's "the June down-days age out mid-July → RV floor
        → launchpad for systematic buying"). ``symbol`` defaults to SPY
        (SPX quotes aren't refreshed daily). Descriptor only.
        """
        with session_factory() as session:
            return et.get_rv_rolloff(session, symbol=symbol, window=window, horizon=horizon)

    @mcp.tool()
    def get_vix_options(date: str | None = None) -> dict[str, Any]:
        """Stored EOD VIX-options chain (per expiry/strike/kind) + call OI share.

        Latest session by default; ``date`` (YYYY-MM-DD) reads a past session.
        """
        with session_factory() as session:
            return et.get_vix_options(session, date=date)

    # ── Research / narrative / signals ─────────────────────────────────

    @mcp.tool()
    def get_research_note(symbol: str) -> dict[str, Any]:
        """Latest narrative research note for one ticker (PDF + 10-K + FMP + regime)."""
        with session_factory() as session:
            return et.get_research_note(session, symbol)

    @mcp.tool()
    def get_research_watchlist(active_only: bool = True, limit: int = 200) -> dict[str, Any]:
        """Research-driven watchlist: tickers surfaced from uploaded reports + rationale."""
        with session_factory() as session:
            return et.get_research_watchlist(session, active_only=active_only, limit=limit)

    @mcp.tool()
    def get_flow_scorecard(
        lookback_days: int = 20,
        min_notional: float = 1_000_000.0,
        min_days: int = 2,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Accumulation/distribution scorecard from the durable option-tape roll-up."""
        with session_factory() as session:
            return et.get_flow_scorecard(
                session,
                lookback_days=lookback_days,
                min_notional=min_notional,
                min_days=min_days,
                limit=limit,
            )

    @mcp.tool()
    def get_flow_report(
        lookback_days: int = 21,
        recent_days: int = 5,
        min_notional: float = 1_000_000.0,
        top: int = 25,
    ) -> dict[str, Any]:
        """Longitudinal option-flow report: accumulation trend, contract lifecycle, new/fading.

        Extends get_flow_scorecard with the *trend* dimension off the durable
        tape roll-up (tas_daily_flow + tas_daily_contract): who is building vs
        bailing (recent-vs-prior score + net-buy streak), which exact contracts
        are being accumulated over the window, and which names are newly on or
        dropping off the board. Descriptor only.
        """
        with session_factory() as session:
            return et.get_flow_report(
                session,
                lookback_days=lookback_days,
                recent_days=recent_days,
                min_notional=min_notional,
                top=top,
            )

    @mcp.tool()
    def get_flow_intelligence(symbol: str, trade_date: str | None = None) -> dict[str, Any]:
        """Flow-intelligence drill-in for one name from the option tape: net-premium
        4-way (call-buy / put-sell / put-buy / call-sell + a bullish-minus-bearish
        tilt), institutional-vs-retail split by print size, DTE-bucket premium, the
        accumulation summary, and the most-active strikes. buy/sell is the tape
        aggressor side (not an OI-change guess). trade_date is ISO YYYY-MM-DD; the
        latest tape day is used if omitted.
        """
        from datetime import date

        from trading_intel.mcp.flow_intelligence_tool import flow_intelligence

        td = date.fromisoformat(trade_date) if trade_date else None
        with session_factory() as session:
            return flow_intelligence(session, symbol, trade_date=td)

    @mcp.tool()
    def get_signals(symbol: str | None = None, days: int = 30, limit: int = 100) -> dict[str, Any]:
        """Recent rows from the validated signals table (read-only)."""
        with session_factory() as session:
            return et.get_signals(session, symbol, days=days, limit=limit)

    @mcp.tool()
    def generate_ticker_report(symbol: str, days: int = 180) -> dict[str, Any]:
        """Generate the full positioning/flow/technicals HTML report for one ticker.

        Builds the standard report (the same one `scripts/ticker_report.py`
        produces — cards, combined line view, price/skew panels, GEX term, Vol/OI
        + day-over-day positioning, TAS top prints) and returns the saved HTML
        path under ``reports/``. Descriptive only (FlashAlpha rule 4).
        """
        from trading_intel.reports import build

        return {"symbol": symbol.strip().upper(), "path": build(symbol, days=days), "found": True}

    @mcp.tool()
    def generate_vol_surface_report(symbol: str = "SPX") -> dict[str, Any]:
        """Generate the vol-surface *changes* HTML report for an index ETF (SPX/QQQ/SPY).

        Reads the banked ``surface_snapshots`` (near-money per-STRIKE × expiry IV grid), diffs
        today vs the prior banked day (fixed-strike: each listed contract vs its own prior mark),
        and reads the multi-day FIXED-STRIKE front-week vol *footprint* (the same call / put
        strikes offered or bid day after day) to infer dealer positioning — long gamma (street
        lightening) vs short gamma / crash bid — then cross-checks it against net GEX (confirm or
        contradict). Returns the saved HTML path under ``reports/`` (surface + 3D + changes + skew
        + term + a 'The read' footprint panel + a 'How to read this' legend). The footprint/changes
        need >=2 banked days. Descriptive only (FlashAlpha rule 4) — GEX is the model, the surface
        is the receipt.
        """
        from trading_intel.reports import build_vol_surface

        path = build_vol_surface(symbol)
        return {"symbol": symbol.strip().upper(), "path": path, "uri": Path(path).as_uri(), "found": True}

    @mcp.tool()
    def generate_eod_vol_report(days: int = 252) -> dict[str, Any]:
        """Generate the EOD volatility dashboard report (HTML) and return its path.

        Doc-style end-of-day vol read: a tabbed HTML report (Summary · Decomposition
        · Term Structure · VVIX/VIX · Rabbit Hole · COR1M Map) with plain-language
        day-over-day / week-over-week commentary and a 'what to expect next day /
        next week' forward read, built from stored data (VIX/VVIX/term, the 6-factor
        decomposition, Nations VolDex/SkewDex/TailDex, COR1M/COR3M, VIXEQ/DSPX and
        the dispersion spread). Returns the saved HTML path under ``reports/`` —
        open it to view/share. Descriptive only (FlashAlpha rule 4).
        """
        from trading_intel.reports import build_eod_vol

        path = build_eod_vol(days=days, llm=llm, settings=settings)
        return {"path": path, "uri": Path(path).as_uri(), "found": True}

    @mcp.tool()
    def generate_flow_report(
        lookback_days: int = 21, recent_days: int = 5, min_notional: float = 1_000_000.0
    ) -> dict[str, Any]:
        """Generate the EOD option-tape Flow Report (HTML) and return its path.

        Longitudinal accumulation/distribution off the durable roll-up tables: a
        Key-Findings callout (top accumulators + net-buy streaks, biggest
        single-contract builds, new vs fading names), plus leaderboards and the
        repeat-contract lifecycle. Returns the saved HTML path under ``reports/``.
        Descriptive only (FlashAlpha rule 4).
        """
        from trading_intel.reports import build_flow

        path = build_flow(
            lookback_days=lookback_days,
            recent_days=recent_days,
            min_notional=min_notional,
            llm=llm,
            settings=settings,
        )
        return {"path": path, "uri": Path(path).as_uri(), "found": True}

    @mcp.tool()
    def generate_cockpit_report(symbols: list[str] | None = None) -> dict[str, Any]:
        """Generate the SPX/SPY dealer-positioning cockpit (one self-contained HTML) and return its path.

        Bakes both index payloads into a single mobile page you open from Telegram:
        gamma regime + flip, expected move, net GEX/DEX with a DTE breakdown, the
        delta-flip (zero-DEX) level, P/C + traded Δ-notional, and 25Δ risk-reversal
        skew. Reads only the Convex-fed DB (``api.positioning``) — ZERO added vendor
        calls, near-live at the scheduler cadence. ``symbols`` overrides the default
        SPX/SPY roots. Returns the saved HTML path under ``reports/``. Descriptive
        only (FlashAlpha rule 4).
        """
        from trading_intel.reports import build_cockpit

        roots = tuple(s.strip().upper() for s in symbols) if symbols else None
        path = build_cockpit(symbols=roots, settings=settings)
        return {"path": path, "uri": Path(path).as_uri(), "found": True}

    @mcp.tool()
    def generate_sector_report() -> dict[str, Any]:
        """Generate the sector lead/lag + fragility report (one self-contained HTML) and return its path.

        Ranks the 11 SPDR sectors leader→laggard on gamma stability (long γ =
        dealers dampen / stable; short γ = amplify / fragile), gamma-flip cushion,
        21-day relative momentum, and vega cheapness (ATM IV percentile), gated by
        the realized sector-correlation regime (low = dispersion, single-sector
        bets diversify) plus a sector-breadth-vs-index internals read — then flags
        LEAP-long candidates with rationale. Reads ONLY the CVForge-fed
        greeks_snapshots (SPDRs), sector_corr_snapshots, and FMP history (CVForge)
        — zero Convex calls (rule 1). Returns the saved HTML path under ``reports/``.
        Descriptive only (FlashAlpha rule 4) — flags/context, not a trade signal.
        """
        from trading_intel.reports import build_sector

        path = build_sector(settings=settings)
        return {"path": path, "uri": Path(path).as_uri(), "found": True}

    @mcp.tool()
    def generate_fotm_put_iv_report(days: int = 800) -> dict[str, Any]:
        """SPY vs far-OTM put IV — the 'protection floor → reclaim at highs → correction' tracker (HTML + summary).

        Reproduces the @exporiskprivate "SPY vs Avg IV F-OTM Puts" chart. History
        2024-10-16 → 2026-06-22 is the vendor chart digitized from the 2026-10-22
        image (``data/reference/fotm_put_iv_chart_history.csv``, used only here);
        2026-06-23 → now is our ``iv_tenor_snapshots`` SPY 25Δ-put 30d CM IV. Floor =
        IV <= 13%; WARN = IV >= 17% while SPY is within 2% of its 60d high (needs a
        full 60-session window). Returns the HTML path PLUS ``summary``: the current
        state (iv, spot, % off high, last floor, sessions since) and every floor
        episode with source (chart/db), days-to-WARN, SPY +16d/+20d from the floor
        and from the first WARN, and worst 30d. Reads the DB + that CSV only — no
        vendor calls. Descriptor only (rule 4).
        """
        from trading_intel.reports import build_fotm_put_iv

        path, summary = build_fotm_put_iv(days=days, settings=settings, with_summary=True)
        return {"path": path, "uri": Path(path).as_uri(), "found": True, "summary": summary}

    @mcp.tool()
    def get_breadth() -> dict[str, Any]:
        """S&P-wide market breadth + the Norseman Bull/Bear Line regime read.

        Returns the latest banked breadth row + short trends: the cumulative
        Advance-Decline line (+ trend), % of S&P names above their 50/200-day MA,
        new-highs/lows (+ day-by-day: hl_trend for S&P, nyse_hl_trend for every NYSE
        common stock), McClellan oscillator + summation, and the regime line —
        the Bull/Bear Line (0.90 x SPX all-time intraday high), spot
        vs the line, and the A-D-line-vs-price divergence read (state + duration).
        Reads only ``breadth_snapshots`` (banked daily by the breadth job) — no
        vendor calls. Descriptor only (rule 4). ``{found: False}`` until the
        collector has run at least once.
        """
        from trading_intel.api.breadth import build_breadth

        with session_factory() as session:
            return build_breadth(session)

    @mcp.tool()
    def get_wall_conviction(symbol: str) -> dict[str, Any]:
        """Call/put-wall conviction — Mithil's 3-condition 'does this level HOLD?' read.

        Per side: wall strike (max <=60DTE gamma-OI), (1) stable over 3 EOD snapshots,
        (2) spot within 1% of it, (3) fixed-strike IV at that exact strike/expiry over
        3 sessions (calm/offered = HOLD, bid = BREAK), earnings within 10d = WAIT,
        plus a thin-strike liquidity flag. From oi_chain_eod/greeks_snapshots/
        earnings_events only. Says hold-vs-break, never direction (rule 4).
        """
        from trading_intel.api.wall_conviction import build_wall_conviction

        with session_factory() as session:
            d = build_wall_conviction(session, symbol)
        d.pop("gex_series", None)
        for w in d.get("walls", {}).values():
            w["fsv"] = [[str(dt), iv] for dt, iv in w.get("fsv") or []]
            if w.get("fsv_expiry") is not None:
                w["fsv_expiry"] = str(w["fsv_expiry"])
        if d.get("as_of") is not None:
            d["as_of"] = str(d["as_of"])
        return d

    @mcp.tool()
    def get_tape_catalysts(symbol: str) -> dict[str, Any]:
        """Per-name tape & catalysts: volume vs 20d avg, CMF, OBV/VPT trend, 20/60d
        anchored VWAP, 60d volume profile (POC + value area), quarterly revenue trend
        (QoQ/YoY), next earnings date, and keyword-tagged news catalysts
        (regulatory / clinical / legal / capital / corporate / earnings; 13F and
        price-target churn removed). quotes_daily + CVForge FMP passthrough.
        Descriptor only (rule 4).
        """
        from trading_intel.api.tape_catalysts import build_tape_catalysts

        with session_factory() as session:
            d = build_tape_catalysts(session, symbol)
        tp = d.get("tape") or {}
        tp.pop("obv", None)
        tp.pop("closes", None)
        return d

    @mcp.tool()
    def get_chain_history(symbol: str, days: int = 250) -> dict[str, Any]:
        """Daily per-name options-chain history from the never-pruned roll-up.

        One row per session from ``oi_chain_daily`` (kept forever, unlike the
        pruned per-strike ``oi_chain_eod``): call/put OI + volume + OI change,
        put/call OI ratio, net GEX (calls − puts gxoi), net DEX/VEX, the 0–60 DTE
        call/put walls with their gxoi, ~30-DTE ATM IV, and spot. Use it to trend
        walls, positioning and IV over months. Reads DB only. Descriptor (rule 4).
        """
        from trading_intel.api.chain_history import build_chain_history

        with session_factory() as session:
            return build_chain_history(session, symbol, days=days)

    @mcp.tool()
    def get_norseman_regime() -> dict[str, Any]:
        """Norseman Market Timing regime on OUR data — his three weekend questions.

        Bull/Bear Line (0.90 x SPX all-time intraday high), distance to it, the
        test clock (sessions since the last B/BL test; a -10% is "permitted" from
        session 128), 10% weekly closes spent this bull, the breadth rails (A-D
        line / RSP / IWM) vs the last price high, the author's latest banked
        targets, and ``events_now`` = every decision point currently reached
        (PROXIMITY / TEST / VIOLATION / CLOCK_OPEN / TARGET / ASSESS_START /
        ASSESS_MATURE / LINE_MISMATCH / WEEKLY_GRADE). Reads quotes_daily,
        breadth_snapshots, newsletter_levels only. Regime read (rule 4).
        """
        from trading_intel.strategies.norseman_regime import (
            detect_events,
            read_state,
            state_payload,
        )

        with session_factory() as session:
            st = read_state(session)
            if st is None:
                return {"found": False}
            events = [
                {k: e[k] for k in ("kind", "severity", "text")} for e in detect_events(st)
            ]
            return {"found": True, **state_payload(st), "events_now": events}

    @mcp.tool()
    def get_newsletter_signals() -> dict[str, Any]:
        """Latest LEVELS + IF-THEN SCENARIOS the tracked newsletters stated.

        Per source (Doc / VolSignals / Kurt / Norseman): the concrete levels the
        author gave (gamma flip, call/put walls, Bull/Bear Line, expected move, …)
        and their conditional scenarios ("if SPX holds X → grind Y; lose X → air
        Z"). Extracted by a local-Ollama pass over the stored letter bodies. Use to
        cross-check the author's stated levels against our computed flip/walls and
        to see which if-then branch is live vs current price. Reads only
        ``newsletter_levels`` / ``newsletter_scenarios`` — no vendor calls.
        Descriptor only (rule 4). ``{found: False}`` until the extractor has run.
        """
        from trading_intel.api.newsletter import build_newsletter_signals

        with session_factory() as session:
            return build_newsletter_signals(session)

    @mcp.tool()
    def get_market_read(symbol: str = "SPX") -> dict[str, Any]:
        """The fused market read — one narrative from all four pillars.

        Reconciles REGIME (Norseman Bull/Bear Line + breadth), MECHANICS (dealer
        gamma/delta/flip + expected move), WEATHER (VIX + term structure + VVIX
        vol-of-vol), and the newsletter if-then scenarios into: the path of least
        resistance, a levels ladder, trigger conditions (ours + the authors'),
        cross-pillar fragility flags, a confluence score, and a one-line
        narrative. Reads only banked DB rows (positioning / breadth / newsletter /
        VIX) — no vendor calls. Describes the interaction of the pillars; it does
        NOT emit a trade signal (rule 4).
        """
        from trading_intel.api.market_read import build_market_read

        with session_factory() as session:
            return build_market_read(session, symbol=symbol)

    # ── Ship 2: vol / correlation / color descriptors ──────────────────

    @mcp.tool()
    def get_rv_iv_box(days: int = 60) -> dict[str, Any]:
        """Carroll-style RV/IV regime box: RV20, ATM IV, VIX, VIX3M (VX30 proxy), VRP, IV/RV ratio."""
        with session_factory() as session:
            return vt.get_rv_iv_box(session, days=days)

    @mcp.tool()
    def get_spot_vol_beta(window: int = 21, days: int = 60) -> dict[str, Any]:
        """Spot-vol beta (SPX vs VIX): rolling β, today's residual, interpretation."""
        with session_factory() as session:
            return vt.get_spot_vol_beta(session, window=window, days=days)

    @mcp.tool()
    def get_implied_correlation(days: int = 60) -> dict[str, Any]:
        """Cboe implied-correlation panel: COR1M/COR3M, VIXEQ, DSPX, slope, regime label."""
        with session_factory() as session:
            return vt.get_implied_correlation(session, days=days)

    @mcp.tool()
    def get_color_at_spot(symbol: str = "SPX", hours_ahead: float = 6.5) -> dict[str, Any]:
        """Color (dΓ/dt) at spot — dealer gamma change from time alone (OI/spot/IV frozen)."""
        with session_factory() as session:
            return vt.get_color_at_spot(session, symbol, hours_ahead=hours_ahead)

    from trading_intel.mcp import tenor_tools  # Tenor tab tools (2026-11-09)
    tenor_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import posbook_tool  # signed SPX position book + VolSignals label score (2026-11-30)

    posbook_tool.register(mcp, settings, session_factory)
    from trading_intel.mcp import event_tools  # hedge response / close odds / CPI days (2026-11-10)
    event_tools.register(mcp, settings, session_factory)

    # ── Ship 2: exposure board (#88) ─────────────────────────────────────

    @mcp.tool()
    def get_exposure_by_strike(symbol: str = "SPX", dte_max: int = 60) -> dict[str, Any]:
        """Per-strike DEX/GEX profile: net + call/put split, walls, flip level."""
        with session_factory() as session:
            return ext.get_exposure_by_strike(session, symbol, dte_max=dte_max)

    @mcp.tool()
    def get_vol_drift(symbol: str = "SPX") -> dict[str, Any]:
        """Intraday vol drift: realized vol from live ticks vs 0DTE ATM IV."""
        with session_factory() as session:
            return ext.get_vol_drift(session, symbol)

    @mcp.tool()
    def get_net_premium_drift(symbol: str = "SPX", days: int = 5) -> dict[str, Any]:
        """Cumulative call vs put notional over trailing days — flow bias read."""
        with session_factory() as session:
            return ext.get_net_premium_drift(session, symbol, days=days)

    @mcp.tool()
    def get_net_drift(
        symbol: str = "SPX", day: str = "", expiry: str = "0dte", until: str = "", every: int = 5
    ) -> dict[str, Any]:
        """Intraday net drift from our tape: running call vs put premium bought minus sold (0DTE OTM by
        default; expiry="all" for every expiry), spot on the same clock, divergence marks. until="HH:MM" ET
        cuts the summary; every=N thins the series to one row per N minutes. Descriptor only."""
        from trading_intel.mcp import net_drift_tool as ndt

        with session_factory() as session:
            return ndt.get_net_drift(session, symbol, day, expiry=expiry, until=until, every=every)

    @mcp.tool()
    def get_rare_flow(day: str = "", top: int = 25, min_notional: float = 250_000, include_index: bool = False
                      ) -> dict[str, Any]:
        """Rarity flow (Rhodie-style): the day's option contracts ranked by how unusual they are FOR THAT NAME -
        size / open interest, premium vs the name's normal tape day, busy-name day, first print in the contract,
        new strike. Score 0-100 (>=50 rare, >=70 very rare) + reasons. Works intraday (raw tape) and on past days.
        Index roots left out unless include_index. 'trusted' is False until 20 clean tape sessions. Descriptor only."""
        from datetime import date as _date

        from trading_intel.flow.rarity import rare_flow

        with session_factory() as session:
            d = _date.fromisoformat(day) if day else None
            res = rare_flow(session, d, top=top, min_notional=min_notional, include_index=include_index)
            res["page"] = "http://192.168.1.211:8899/rare_flow.html"
            return res

    @mcp.tool()
    def get_theme_baskets(day: str = "") -> dict[str, Any]:
        """Theme baskets (AI capital, AI software, cyber, defense, medical AI, photonics, robotics, critical
        minerals, shipping & energy): equal-weight 1/5/20-day return vs SPY, rotation quadrant (leading /
        weakening / lagging / improving), % above 20/50-day average, signed option $ delta 1d/5d, call share,
        IV30 / skew 5-day change, best / worst member. Members in trading_intel/themes/__init__.py. Descriptor only."""
        from datetime import date as _date

        from trading_intel.themes.board import board

        with session_factory() as session:
            res = board(session, _date.fromisoformat(day) if day else None)
            res["page"] = "http://192.168.1.211:8899/themes.html"
            return res

    @mcp.tool()
    def get_gap_intel(day: str = "", min_gap: float = 1.0, top: int = 25) -> dict[str, Any]:
        """Morning gaps (from the 09:20 gap_intel pull, stored pre-market minute bars): names gapping up / down vs
        the prior close with gap in ATRs (big for THIS name at 1+), pre-market volume vs average day, prior
        session's option tape ($ delta, call share, same way as the gap or not), nearest call / put wall,
        earnings (AMC / BMO), theme basket. Universe = themes + earnings + top tape names. Descriptor only."""
        from datetime import date as _date

        from trading_intel.market.gaps import gaps
        from trading_intel.timeutils import eastern_today

        with session_factory() as session:
            res = gaps(session, _date.fromisoformat(day) if day else eastern_today(), min_gap=min_gap, top=top)
            res["page"] = "http://192.168.1.211:8899/gaps.html"
            return res

    @mcp.tool()
    def get_quiet_builds(day: str = "", symbol: str = "SPX") -> dict[str, Any]:
        """Strikes where SPX open interest grew by 1,500+ in a session with no single print over 100 lots
        (a line being built quietly in small clips). From the position book + our tape. Descriptor only."""
        from datetime import date as _date

        from trading_intel.positions import lines

        with session_factory() as session:
            return lines.quiet_builds(session, _date.fromisoformat(day) if day else None, symbol=symbol)

    @mcp.tool()
    def get_big_lines(day: str = "", symbol: str = "SPX", top: int = 8) -> dict[str, Any]:
        """The contracts that carry most of the dealers' SHORT gamma in the position book: share of all short
        gamma, $ per 1%, ES per 1%, OI and its change, alert when a line's OI fell 10%+ . Descriptor only."""
        from datetime import date as _date

        from trading_intel.positions import lines

        with session_factory() as session:
            return lines.big_lines(session, _date.fromisoformat(day) if day else None, symbol=symbol, top=top)

    @mcp.tool()
    def get_hedge_split(day: str = "") -> dict[str, Any]:
        """How many ES contracts dealers bought or sold from one session to the next, split into price move /
        implied vol (each contract's own same-strike IV change) / time passing / new trades - the four buckets
        VolSignals publishes - plus the sticky-strike multiplier (same-strike vol change / VIX change).
        From our signed position book. Descriptor only."""
        from datetime import date as _date

        from trading_intel.positions import vs_reads

        with session_factory() as session:
            return vs_reads.hedge_split(session, _date.fromisoformat(day) if day else None)

    @mcp.tool()
    def get_test_balance(day: str = "") -> dict[str, Any]:
        """Next session's test / balance strikes from the 0DTE + 1DTE signed book: test = biggest dealer-SHORT gamma
        strike within 2% (hedging pushes price away until it breaks), balance = dealer-LONG (flows converge, late
        pin), fishbone flag (alternating signs = no read), red flag (stair-step of dealer-short calls above spot).
        Scored nightly in reports/vs_reads/levels_score.json before any cockpit line. Descriptor only."""
        from datetime import date as _date

        from trading_intel.positions import vs_reads

        with session_factory() as session:
            return vs_reads.test_balance(session, _date.fromisoformat(day) if day else None)

    @mcp.tool()
    def get_vix_expiry_ladder(day: str = "") -> dict[str, Any]:
        """Next VIX settlement: VIX options in the money at each settle level and the dealers' futures-equivalent
        side (inferred from OI + IV changes; our VIX tape is unsigned). Flag at 3,000+ (VolSignals: dealers long
        ITM = S&P lower on settlement day 6/6). Descriptor only."""
        from datetime import date as _date

        from trading_intel.positions import vs_reads

        with session_factory() as session:
            return vs_reads.vix_expiry(session, _date.fromisoformat(day) if day else None)

    tgt.register(mcp, settings)
    p5t.register(mcp, settings, session_factory)
    sst.register(mcp, settings, session_factory)
    from trading_intel.mcp import equity_tools  # equity / swing side E1-E6 (2026-11-14)
    equity_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import desk_tools  # desk brief (TTWD-style), 2026-11-14
    desk_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import card_tools  # SPX 0DTE map card (2026-11-14)
    card_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import close_flow_tools  # leveraged-ETF close flow (2026-11-19)
    close_flow_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import etf_board_tools  # ETF board (2026-11-19)
    etf_board_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import skew_board_tools  # skew board (2026-12-02, 0088)
    skew_board_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import grader_tools  # trade grader + finder (2026-12-02)
    grader_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import stage_scan_tools  # stage scan (2026-12-02, 0089)
    stage_scan_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import safety_tools  # how safe to trade? (2026-12-03)
    safety_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import lean_tools  # flow lean + 63-session calendar (2026-12-04)
    lean_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import bars_tools  # intraday candles get_bars (2026-12-04)
    bars_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import auction_tools  # auction and options read, ES / NQ (2026-12-05)
    auction_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import one_read_tools  # one-page market read, cockpit Read tab (2026-12-16)
    one_read_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import unusual_tools  # unusual contracts, MOD-like flow (2026-12-05, 0099)
    unusual_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import posts_tools  # what we send, where, and the switch (2026-12-20, 0117)
    posts_tools.register(mcp, settings, session_factory)
    from trading_intel.mcp import week_calls_tools  # weekly / monthly SPX calls: read + record a judgment view (2026-12-20)
    week_calls_tools.register(mcp, settings, session_factory)

    return mcp


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.LOG_LEVEL)
    log = logging.getLogger("trading_intel.mcp")
    log.info("Starting trading-intel MCP server (env=%s)", settings.APP_ENV)
    mcp = build_server(settings)
    mcp.run()  # defaults to STDIO transport — what Claude Desktop expects


if __name__ == "__main__":
    main()
