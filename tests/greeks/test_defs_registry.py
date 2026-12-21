"""Single Definition Plan stage 2 (2026-12-12): no NEW copies, no NEW side doors.

docs/concepts.md names the ONE function per concept (trading_intel/greeks/defs.py). This test scans the code:
  * BS_COPIES   files that write their own Black-Scholes d1 (log(S/K) + ... 0.5 sigma^2 ...)
  * FLIP_COPIES functions named *flip* / *zero_cross* / *zero_gamma* outside defs
  * SIDE_DOORS  trading_intel modules that read vendor files (reports/optionsdata) or cockpit page JSON instead of
                the database (decision 4: one loader per vendor, everything else reads the owner tables)
Each list is today's snapshot (12/12). A file NOT on its list fails the test (a new copy). A file on the list that
no longer matches also fails ("remove it from the list") - so the lists can only shrink as callers move to defs.
The cockpit page (cvx_cockpit.html) is checked by its own LOCK; scripts/cvxmap/test_cockpit is skipped.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
D1 = re.compile(r'log\(\s*[\w\.\[\]"]+\s*/\s*[\w\.\[\]"]+\s*\)\s*\+\s*\(?[^\n]{0,60}(0\.5|/\s*2)', re.S)
FLIP = re.compile(r"def\s+(\w*(flip|zero_gamma|zero_cross|gamma_zero)\w*)\s*\(")
SIDE = re.compile(r"reports[/\\\\]optionsdata|optionsdata/|cvxmap[/\\\\]data[/\\\\]\w+\.json|data/live\.json|ti\.json")
OWNER = "trading_intel/greeks/defs.py"
# THE one loader per vendor (decision 4) - allowed to read vendor files; nothing else may be added
LOADERS = {"trading_intel/scheduler/jobs/od_chain_load.py"}

BS_COPIES = {
    "scripts/alt_score.py",
    "scripts/cvx_replay.py",
    "scripts/cvxmap/cvx_live.py",
    "scripts/cvxmap/focus_live.py",
    "scripts/cvxmap/gapread.py",
    "scripts/cvxmap/straddle_feed.py",
    "scripts/cvxmap/vix_map.py",
    "scripts/cvxmap/wide_feed.py",
    "trading_intel/auction/levels.py",
    "trading_intel/equity/trade_card.py",
    "trading_intel/greeks/black_scholes.py",
    "trading_intel/greeks/delta_flip.py",
    "trading_intel/market/clean_book.py",
    "trading_intel/market/clean_iv.py",
    "trading_intel/market/close_paper.py",
    "trading_intel/market/confluence_greeks.py",
    "trading_intel/market/decay_line.py",
    "trading_intel/market/es_options.py",
    "trading_intel/market/opt_levels.py",
    "trading_intel/market/vomma_zomma.py",
    "trading_intel/market/week_map.py",
    "trading_intel/mcp/cockpit_live.py",
    "trading_intel/positions/book.py",
    "trading_intel/positions/book_read.py",
    "trading_intel/positions/vs_reads.py",
    "trading_intel/positions/whale_board.py",
    "trading_intel/vol/rr_history.py",
    "trading_intel/vol/vol_tab.py",
}
FLIP_COPIES = {
    "scripts/alt_score.py:flip_root",
    "scripts/alt_score.py:t1_flip",
    "scripts/cockpit_report.py:flips",
    "scripts/cvxmap/p1score.py:doc_flip",
    "scripts/cvxmap/p1score.py:flip_tests",
    "scripts/cvxmap/vix_map.py:zero_cross",
    "scripts/stock_feed.py:flip_checks",
    "scripts/vs_profile_feed.py:flips",
    "trading_intel/auction/levels.py:flip",
    "trading_intel/dashboard/force_attribution_data.py:_gamma_flip",
    "trading_intel/dashboard/forward_cone_data.py:_gamma_flip",
    "trading_intel/dashboard/gex_surface.py:spot_flip_overlay",
    "trading_intel/dashboard/styling.py:flip_distance_pct",
    "trading_intel/dashboard/styling.py:flip_proximity_color",
    "trading_intel/dashboard/styling.py:flip_state",
    "trading_intel/dashboard/ticker_data.py:snapshot_spot_flip",
    "trading_intel/dashboard/watchlist_metrics.py:flip_distance",
    "trading_intel/flows/cta.py:flip_levels",
    "trading_intel/greeks/delta_flip.py:dex_flip",
    "trading_intel/greeks/flip_point.py:gex_flip",
    "trading_intel/greeks/tenor_buckets.py:zero_cross",
    "trading_intel/market/confluence_greeks.py:zero_crossings",
    "trading_intel/market/decay_line.py:flips",
    "trading_intel/market/es_options.py:zero_cross",
    "trading_intel/market/map_block.py:gamma_flip",
    "trading_intel/market/opt_levels.py:flip_from_profile",
    "trading_intel/mcp/cockpit_live.py:_flip",
    "trading_intel/mcp/event_tools.py:_flip_near",
    "trading_intel/positions/book_read.py:zero_cross",
    "trading_intel/strategies/skew.py:gen_index_skew_regime_flip",
    "trading_intel/synthesis/daily_brief_map_render.py:_flips",
    "trading_intel/synthesis/zero_dte.py:_flip",
}
SIDE_DOORS = {  # data_watch only WRITES its own page file; listed so the scan stays simple
    "trading_intel/posts/routes.py",       # 2026-12-20: saved copy of the post list (where posts go) - no market number
    "trading_intel/equity/stage_breadth.py",
    "trading_intel/market/confluence_build.py",
    "trading_intel/mcp/tenor_tools.py",
    "trading_intel/scheduler/jobs/auction_read.py",
    "trading_intel/scheduler/jobs/compass.py",
    "trading_intel/scheduler/jobs/contracts_sync.py",
    "trading_intel/scheduler/jobs/convexity.py",
    "trading_intel/scheduler/jobs/data_watch.py",
    "trading_intel/scheduler/jobs/etf_board.py",
    "trading_intel/scheduler/jobs/focus_card.py",
    "trading_intel/scheduler/jobs/ledger_checks.py",
    "trading_intel/scheduler/jobs/pos_packages.py",
    "trading_intel/scheduler/jobs/skew_tilt.py",
    "trading_intel/scheduler/jobs/stage_breadth.py",
    "trading_intel/scheduler/jobs/stage_scan.py",
    "trading_intel/scheduler/jobs/vol_tab.py",
    "trading_intel/scheduler/jobs/one_read.py",   # 2026-12-16: writes its own page file, reads auction_read.json
}


def _files():
    for base in ("trading_intel", "scripts"):
        for p in (ROOT / base).rglob("*.py"):
            rel = p.relative_to(ROOT).as_posix()
            if "/archive/" in rel or "/test_cockpit/" in rel or rel == OWNER:
                continue
            # 2026-12-12: a copy of the repo inside a scratch folder (old ship packages, e.g.
            # scripts/cvxmap/test_gexchg/gbtest/tests/...) is not code - real code never nests tests/ scripts/ trading_intel/
            if any(seg in rel.split("/")[1:-1] for seg in ("tests", "scripts", "trading_intel")):
                continue
            yield rel, p.read_text(encoding="utf-8", errors="ignore")


def _scan():
    d1, fl, sd = set(), set(), set()
    for rel, s in _files():
        if D1.search(s):
            d1.add(rel)
        for m in FLIP.finditer(s):
            fl.add(f"{rel}:{m.group(1)}")
        if rel.startswith("trading_intel") and rel not in LOADERS and SIDE.search(s):
            sd.add(rel)
    return d1, fl, sd


def _check(found, allowed, what):
    new = sorted(found - allowed)
    gone = sorted(allowed - found)
    assert not new, f"new {what} - import trading_intel.greeks.defs instead (docs/concepts.md): {new}"
    assert not gone, f"these no longer have their own {what} - remove them from the list: {gone}"


def test_no_new_black_scholes_copies():
    _check(_scan()[0], BS_COPIES, "Black-Scholes copy")


def test_no_new_flip_copies():
    _check(_scan()[1], FLIP_COPIES, "flip / zero-crossing copy")


def test_no_new_side_doors():
    _check(_scan()[2], SIDE_DOORS, "vendor-file / page-JSON reader")


def test_defs_is_the_owner():
    s = (ROOT / OWNER).read_text(encoding="utf-8")
    for name in ("def years_to_settlement", "def parity_forward", "def greeks", "def exposures", "def flip_scan",
                 "def walls", "def iv_at_horizon", "def realized_vol", "def book_expiries", "def expected_move",
                 "def load_rate_curve", "def session_of"):
        assert name in s
    reg = (ROOT / "docs" / "concepts.md").read_text(encoding="utf-8")
    assert "trading_intel/greeks/defs.py" in reg
