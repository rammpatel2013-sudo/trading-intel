"""page_v2.py - created 2026-12-04. The EOD option-flow report in the standard report look (trading_intel/report_style.py).

Mithil 12/04: "do for all. standard format" / "good visual so it should not take long to read or see trend". Same
data as before (trading_intel.flow.report.build_flow_report, one query, equity and index as two pages); the tables
became charts: one bar chart of who is building / unwinding (score, with net $ delta), the watchlist the same way,
the biggest contract builds as short lines, rotation as chips; the long tables and text findings are folded away.
The old page stays in scripts/flow_report.render_html. Descriptor only (rule 4).
"""

from __future__ import annotations

import html
from datetime import date
from typing import Any

from trading_intel import report_style as rs
from trading_intel.flow.report import _INDEX_ROOTS

_SIDE = {"equity": "Equity (single names)", "index": "Index / ETF"}


def _idx(root: object) -> bool:
    return str(root or "").upper() in _INDEX_ROOTS


def _money(v: float | None) -> str:
    return "–" if v is None else ("−\u2060" if v < 0 else "") + "$" + rs.big(abs(float(v)))


def _day(s: str) -> str:
    try:
        return date.fromisoformat(s[:10]).strftime("%a %m/%d")
    except ValueError:
        return s


def _f(x: object) -> float | None:
    try:
        return None if x is None else float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _score_bars(rows: list[dict[str, Any]], label: str, n: int = 8) -> str:
    """Bars of |score| for one side; text = score · net $ delta · days in a row."""
    if label == "accumulation":
        pick = [r for r in rows if r.get("label") == label][:n]
    else:
        pick = sorted((r for r in rows if r.get("label") == label), key=lambda r: r.get("recent_score") or 0)[:n]
    items = []
    for r in pick:
        sc = _f(r.get("recent_score")) or 0.0
        st = int(r.get("streak_days") or 0)
        items.append((str(r["root"]), abs(sc), "g" if label == "accumulation" else "r",
                      f"{sc:+.0f} · {_money(_f(r.get('net_dollar_delta')))}" + (f" · {abs(st)}d" if abs(st) >= 2 else "")))
    return rs.hbars(items, lab_w=52) if items else ""


def _contract_rows(rows: list[dict[str, Any]], as_of: str, n: int) -> str:
    out = []
    for c in rows[:n]:
        exp = str(c.get("expiry") or "")
        side = c.get("build_side")
        k = c.get("strike")
        strike = f"{float(k):,.0f}" if _f(k) is not None else str(k)
        sx = c.get("structure") or ("multi-leg" if (c.get("leg_share") or 0) > 0 else "")
        share = c.get("leg_share")
        small = f"{c.get('days_seen')} days · net Δ\u00a0{_money(_f(c.get('cum_net_dollar_delta')))}"
        if sx:
            small += f" · {sx}" + (f" {float(share):.0%}" if sx == "multi-leg" and share else "")
        if exp and as_of and exp < as_of:
            small += " · expired"
        out.append(("▲" if side == "accumulation" else "▼" if side == "distribution" else "•",
                    "g" if side == "accumulation" else "r" if side == "distribution" else "n",
                    f"{c.get('root')} {_day(exp)} {strike}{c.get('cp')} · {_money(_f(c.get('total_notional')))}", small))
    return rs.rows(out)


def render_v2(rep: dict[str, Any], *, side: str, findings: list[str] | None = None, llm_note: str | None = None) -> str:
    """One side ('equity' | 'index') as one phone page."""
    want = side == "index"
    keep = lambda root: _idx(root) == want
    as_of = str(rep.get("as_of") or "")
    trend_all = [t for t in rep.get("trend") or [] if keep(t.get("root"))]
    n_acc = sum(1 for t in trend_all if (t.get("recent_score") or 0) >= 20)
    n_dis = sum(1 for t in trend_all if (t.get("recent_score") or 0) <= -20)
    rows = rep.get(f"trend_{side}") or []
    contracts = rep.get(f"contracts_{side}") or (rep.get("contracts") if side == "equity" else []) or []
    top = next((t for t in rows if t.get("label") == "accumulation"), None)
    big_c = max(contracts, key=lambda c: c.get("total_notional") or 0, default=None)
    lead = n_acc >= n_dis
    title = (f"Buyers lead: {n_acc} names building, {n_dis} unwinding" if lead
             else f"Sellers lead: {n_dis} names unwinding, {n_acc} building")
    tiles = [(str(n_acc), "building (score ≥ 20)"), (str(n_dis), "unwinding (score ≤ −20)"),
             (str(top["root"]) if top else "–", f"top build · score {top['recent_score']:.0f}" if top else "top build"),
             (_money(_f(big_c.get("total_notional"))) if big_c else "–",
              f"biggest contract · {big_c.get('root')}" if big_c else "biggest contract")]
    hero = rs.hero(f"EOD option flow · {_SIDE.get(side, side)} · {_day(as_of)} · {rep.get('recent_days')}d vs "
                   f"{rep.get('lookback_days')}d", title, tiles,
                   ("More buying than selling", "g") if lead else ("More selling than buying", "r"))
    secs = []
    if llm_note:
        secs.append(rs.section("Read", "", f'<div class="card">{html.escape(llm_note)}</div>'))
    secs.append(rs.section("Building", "Score (0..100: net delta, persistence, buy tilt) · net $ delta · days in a row.",
                           _score_bars(rows, "accumulation")))
    secs.append(rs.section("Unwinding", "", _score_bars(rows, "distribution")))
    if side == "equity":
        wl = [t for t in rep.get("trend_watchlist") or [] if keep(t.get("root"))]
        secs.append(rs.section("Your watchlist", f"Same score, among the {rep.get('watchlist_size') or 0:,} names you "
                               "follow.", _score_bars(wl, "accumulation", 6) + _score_bars(wl, "distribution", 4)))
    secs.append(rs.section("Biggest contract builds", "Notional over the window. ▲ building, ▼ unwinding.",
                           _contract_rows(contracts, as_of, 6)
                           + rs.details(f"All {len(contracts)} builds", _contract_rows(contracts[6:], as_of, 40))))
    if side == "index":
        st = rep.get("contracts_structures") or []
        sup = rep.get("contracts_suppressed") or {}
        note = (f'<div class="card">{int(sup.get("financing") or 0)} deep-ITM / financing contracts held out '
                f'({int(sup.get("boxes") or 0)} box legs): rate financing, no direction.</div>' if sup.get("financing") else "")
        secs.append(rs.section("Not directional", "", rs.details(f"Boxes and financing legs ({len(st)})",
                                                                 note + _contract_rows(st, as_of, 25))))
    new = [x for x in rep.get("new") or [] if keep(x)][:20]
    fade = [x for x in rep.get("fading") or [] if keep(x)][:20]
    if new or fade:
        secs.append(rs.section("Rotation", "Green = new on the building board, amber = dropping off.",
                               rs.chips([(x, "g") for x in new] + [(x, "a") for x in fade])))
    if findings:
        secs.append(rs.section("More", "", rs.details("Findings as text", "".join(
            f'<div class="card">{html.escape(f)}</div>' for f in findings))))
    foot = ("Net $ delta = signed option-delta notional (bought +, sold −). Score = 0.45 net delta + 0.35 persistence "
            "+ 0.20 buy tilt. Source: tas_daily_flow / tas_daily_contract. Descriptive ranking, not a signal.")
    return rs.page(f"EOD flow {side} {as_of}", hero, secs, foot)
