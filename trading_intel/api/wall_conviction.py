"""Wall-conviction + rolling net-GEX reader for the ticker report (and MCP).

Reads banked tables only (``oi_chain_eod``, ``greeks_snapshots``,
``earnings_events``) — zero vendor calls. Fixed-strike vol comes straight from the
per-strike IV banked in ``oi_chain_eod`` (tracking ONE expiry at the wall strike),
so no option-price reconstruction is needed. The scoring is the pure
``market.wall_conviction``; this module only gathers inputs and renders a
server-side static-SVG block (phone-safe). Descriptor only (rule 4).
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from trading_intel.greeks import wall_def
from trading_intel.market import wall_conviction as wc
from trading_intel.market.house_gamma import gamma_source, gex_usd
from trading_intel.memory.models import EarningsEvent, GreeksSnapshot, OiChainEod
from trading_intel.timeutils import eastern_today, same_front_basis

log = structlog.get_logger(__name__)

_DTE_MAX = 60
# dte >= 1: the AM index book now carries today's expiry (dte 0), which rolls every day
# and would make the multi-day 'level stable' test meaningless.
_DTE_MIN = 1
_HIST_SNAPS = 15


def _day(ts: Any) -> date:
    return ts.date() if isinstance(ts, datetime) else ts


def _fixes(session: Session, sym: str, stamps: list[datetime]) -> dict[datetime, Any]:
    """2026-11-22: own IVs for every MORNING (08:35) book in the window (clean_iv.book_fix; None for EOD books).
    The 08:35 vendor IV is broken on some expiries (11/13: a 0.23% IV made a fake 7,860 call wall)."""
    out: dict[datetime, Any] = {}
    try:
        from trading_intel.market.clean_iv import book_fix
    except Exception:  # noqa: BLE001
        return out
    for t in stamps:
        try:
            f = book_fix(session, sym, t)
        except Exception as exc:  # noqa: BLE001 - never lose the wall read over the IV clean-up
            log.warning("wall_conviction.clean_iv_failed", ts=str(t), err=str(exc)[:120])
            f = None
        if f is not None:
            out[t] = f
    return out


def _book(session: Session, sym: str) -> tuple[Any, list[Any], list[datetime]]:
    """(table, conditions, last closing stamps newest first) the walls are read from: a stock's full closing chain
    (2026-12-23, same rule as the index), else the stored evening / morning books."""
    from trading_intel.chain_bank.closing import full_stamps, full_where
    from trading_intel.memory.models import GreeksChain

    if full := full_stamps(session, sym, _HIST_SNAPS):
        return GreeksChain, full_where(sym), full
    e = OiChainEod
    where = [e.symbol == sym, e.source.like("convex%")]
    return e, where, list(session.execute(select(e.ts).where(*where).group_by(e.ts).order_by(e.ts.desc())
                                          .limit(_HIST_SNAPS)).scalars())


def _window(t: Any, stamps: list[datetime]) -> Any:  # noqa: ANN401
    """The house DTE window for each stamp (greeks_chain stores no dte column)."""
    if t is OiChainEod:
        return and_(t.ts.in_(stamps), t.dte.between(_DTE_MIN, _DTE_MAX))
    return or_(*[and_(t.ts == s, t.expiry >= _day(s) + timedelta(days=_DTE_MIN),
                      t.expiry <= _day(s) + timedelta(days=_DTE_MAX)) for s in stamps])


def _walls(session: Session, sym: str,
           fixes: dict[datetime, Any] | None = None) -> tuple[list[datetime], dict[str, list[float | None]]]:
    """One call / put wall per session, oldest first. 2026-12-24: the stored wall of its owner (``wall_levels``, 60 days). A session
    the owner has no row for is read by the same function with that day's close as the price; no close = blank. Before, this page
    picked its own walls without the rule on which side of the price they sit, so it could show another strike than the Stock tab."""
    from trading_intel.market.prices import closes_on
    from trading_intel.memory.models import WallLevel as W

    t, where, found = _book(session, sym)
    last = {_day(x): x for x in sorted(found)}                       # the last book of each session
    stamps = [last[d] for d in sorted(last)]
    if stamps:  # only books on the newest one's side of the 10/22 front-expiry change
        stamps = [x for x in stamps if same_front_basis(x, stamps[-1])]
    walls: dict[str, list[float | None]] = {"call": [], "put": []}
    if not stamps:
        return [], walls
    if fixes is None:
        fixes = {}
    if not fixes and t is OiChainEod:
        fixes.update(_fixes(session, sym, stamps))   # filled in place so the caller reuses them
    best: dict[date, tuple[float | None, float | None]] = {}
    for d, book, c, p in session.execute(select(W.ts, W.book, W.call_wall, W.put_wall).where(
            W.symbol == sym, W.dte_max == _DTE_MAX, W.ts.in_([_day(x) for x in stamps]))):
        if book == "eod" or d not in best:
            best[d] = (c, p)
    for ts in [x for x in stamps if _day(x) not in best]:
        px = closes_on(session, [sym], _day(ts)).get(sym)
        f, raw = fixes.get(ts), []
        for cp, k, exp, g, oi, vol in session.execute(select(
                t.cp, t.strike, t.expiry, func.sum(t.gxoi), func.sum(t.oi), func.sum(t.volume)).where(
                *where, _window(t, [ts])).group_by(t.cp, t.strike, t.expiry)) if px else ():
            raw.append(wall_def.Raw(exp, k, cp, f.gxoi(exp, k, cp, oi, g) if f is not None else g, oi, vol or 0.0))
        res = wall_def.walls_from_rows(raw, spot=px) if raw else {}
        best[_day(ts)] = (res.get("call_wall"), res.get("put_wall"))
    for ts in stamps:
        c, p = best[_day(ts)]
        walls["call"].append(c)
        walls["put"].append(p)
    return stamps, walls


def _fixed_strike(session: Session, sym: str, strike: float, cp: str,
                  stamps: list[datetime], fixes: dict[datetime, Any] | None = None) -> dict[str, Any]:
    """IV at ONE (strike, expiry) over time + today's liquidity at the wall."""
    b, where, _ = _book(session, sym)
    rows = session.execute(select(b.ts, b.expiry, b.iv, b.oi, b.volume).where(
        *where, b.strike == strike, b.cp == cp, _window(b, stamps))).all()
    if not rows:
        return {"expiry": None, "series": [], "oi": None, "volume": None}
    last = max(r[0] for r in rows)
    today = [r for r in rows if r[0] == last]
    track = max(today, key=lambda r: r[3] or 0)[1]
    fixes = fixes or {}
    by_ts = {r[0]: (fixes[r[0]].iv(r[1], strike, r[2]) if r[0] in fixes else r[2]) for r in rows if r[1] == track}
    series = [(_day(t), by_ts.get(t)) for t in stamps if t in by_ts]
    return {
        "expiry": track,
        "series": series,
        "oi": sum(r[3] or 0 for r in today),
        "volume": sum(r[4] or 0 for r in today),
    }


def _chain_oi(session: Session, sym: str, ts: datetime, cp: str) -> list[float]:
    b, where, _ = _book(session, sym)
    rows = session.execute(select(func.sum(b.oi)).where(*where, b.cp == cp, _window(b, [ts]))
                           .group_by(b.strike)).scalars().all()
    return [float(x) for x in rows if x is not None]


def net_gex_series(session: Session, sym: str, *, days: int = 180,
                   iv_max: float = 2.0) -> list[dict[str, Any]]:
    """Last greeks_snapshot per day: net GEX + a stale flag (bad IV / frozen value)."""
    rows = session.execute(
        select(GreeksSnapshot.ts, GreeksSnapshot.gex_total, GreeksSnapshot.atm_iv, GreeksSnapshot.spot)
        .where(GreeksSnapshot.symbol == sym, GreeksSnapshot.source == gamma_source(session, sym)).order_by(GreeksSnapshot.ts)
    ).all()
    per_day: dict[date, tuple] = {}
    for ts, g, iv, sp in rows:
        per_day[_day(ts)] = (g, iv, sp)
    out: list[dict[str, Any]] = []
    prev = None
    for d in sorted(per_day)[-days:]:
        g, iv, sp = per_day[d]
        stale = g is None or (iv is not None and iv > iv_max) or (prev is not None and g == prev)
        out.append({"date": d, "gex": gex_usd(g, sp), "spot": sp, "stale": bool(stale)})
        prev = g
    return out


def build_wall_conviction(session: Session, symbol: str, *, today: date | None = None) -> dict[str, Any]:
    sym = symbol.strip().upper()
    today = today or eastern_today()
    fixes: dict[datetime, Any] = {}
    stamps, walls = _walls(session, sym, fixes)
    from trading_intel.market.book_spot import latest_price

    got = latest_price(session, sym)
    spot_row = got[0] if got else None
    ev = session.execute(
        select(EarningsEvent.date).where(EarningsEvent.symbol == sym, EarningsEvent.date >= today)
    ).scalars().all()
    e_days = wc.earnings_days(today, list(ev))
    out: dict[str, Any] = {"symbol": sym, "spot": spot_row, "earnings_in_days": e_days,
                           "as_of": _day(stamps[-1]) if stamps else None, "walls": {},
                           "iv_source": ("own IVs from the 08:35 quote mids on %d of %d books" % (len(fixes), len(stamps))
                                         if fixes else "vendor")}
    for side, cp in (("call", "C"), ("put", "P")):
        hist = walls.get(side) or []
        strike = next((w for w in reversed(hist) if w is not None), None)
        fs = _fixed_strike(session, sym, strike, cp, stamps, fixes) if strike is not None else {
            "expiry": None, "series": [], "oi": None, "volume": None}
        rank = wc.oi_rank(fs["oi"], _chain_oi(session, sym, stamps[-1], cp)) if stamps and strike else None
        read = wc.read_wall(side, spot=spot_row, wall_history=hist,
                            fsv_series=[v for _, v in fs["series"]],
                            earnings_in_days=e_days, oi_rank_value=rank, wall_volume=fs["volume"])
        out["walls"][side] = {**read.as_dict(), "history": hist, "fsv": fs["series"],
                              "fsv_expiry": fs["expiry"], "oi_rank": rank,
                              "wall_oi": fs["oi"], "wall_volume": fs["volume"]}
    out["gex_series"] = net_gex_series(session, sym)
    return out


# ── rendering (server-side static SVG; no <script>, phone-safe) ─────────────
_VCOL = {"HOLD": "#3fb950", "BREAK": "#f85149", "WAIT": "#e3b341", "NO READ": "#8b949e"}


def _line_svg(points: list[tuple[int, float | None, bool]], *, w: int = 540, h: int = 120,
              zero: bool = False, col: str = "#58a6ff") -> str:
    """points = (x_index, y, stale). Solid runs for fresh, dashed amber for stale."""
    ys = [y for _, y, _ in points if y is not None]
    if len(ys) < 2:
        return "<p class='muted'>not enough history</p>"
    lo, hi = min(ys + ([0.0] if zero else [])), max(ys + ([0.0] if zero else []))
    rng = (hi - lo) or 1.0
    n = max(p[0] for p in points) or 1

    def xy(i: int, y: float) -> str:
        return f"{8 + i / n * (w - 16):.0f},{h - 6 - (y - lo) / rng * (h - 12):.0f}"

    segs, cur, cur_stale = [], [], None
    for i, y, st in points:
        if y is None:
            continue
        if cur_stale is not None and st != cur_stale and cur:
            segs.append((cur_stale, cur))
            cur = [cur[-1]]
        cur.append(xy(i, y))
        cur_stale = st
    if cur:
        segs.append((cur_stale, cur))
    dash = ' stroke-dasharray="4 3"'
    lines = "".join(
        f'<polyline points="{" ".join(pts)}" fill="none" stroke="{"#e3b341" if st else col}" '
        f'stroke-width="1.6"{dash if st else ""}/>'
        for st, pts in segs if len(pts) > 1)
    zl = ""
    if zero and lo < 0 < hi:
        zy = h - 6 - (0 - lo) / rng * (h - 12)
        zl = f'<line x1="0" x2="{w}" y1="{zy:.0f}" y2="{zy:.0f}" stroke="#555" stroke-width="0.8"/>'
    lab = (f'<text x="4" y="11" font-size="10" fill="#8b949e">{hi:,.0f}</text>'
           f'<text x="4" y="{h - 2}" font-size="10" fill="#8b949e">{lo:,.0f}</text>')
    return f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}">{zl}{lines}{lab}</svg>'


def _fmt(x: float | None, dp: int = 1, suf: str = "") -> str:
    return "—" if x is None else f"{x:,.{dp}f}{suf}"


def _wall_card(side: str, d: dict[str, Any]) -> str:
    v = d.get("verdict", "NO READ")
    col = _VCOL.get(v, "#8b949e")
    chk = lambda ok: "✅" if ok else ("—" if ok is None else "❌")
    fsv = d.get("fsv") or []
    spark = _line_svg([(i, (iv * 100 if iv else None), False) for i, (_, iv) in enumerate(fsv)],
                      w=260, h=60, col="#bc8cff")
    reasons = "; ".join(html.escape(r) for r in d.get("reasons") or [])
    thin = " · <span style='color:#e3b341'>thin strike</span>" if d.get("thin") else ""
    return (
        f'<div class="card" style="border-left:3px solid {col}"><h3>{side.title()} wall '
        f'{_fmt(d.get("strike"), 0)} — <span style="color:{col}">{v}</span></h3><table>'
        f'<tr><th>1 · level stable</th><td>{chk(d.get("stable"))}</td></tr>'
        f'<tr><th>2 · spot at level</th><td>{chk(d.get("proximity") == "at")} '
        f'{html.escape(str(d.get("proximity") or ""))} ({_fmt((d.get("dist_pct") or 0) * 100, 1, "%")})</td></tr>'
        f'<tr><th>3 · fixed-strike vol</th><td>{html.escape(str(d.get("fsv_state")))} '
        f'({_fmt(d.get("fsv_change_pts"), 1, " pts")})</td></tr>'
        f'<tr><th>liquidity</th><td>OI rank {_fmt((d.get("oi_rank") or 0) * 100, 0, "%")} · '
        f'vol {_fmt(d.get("wall_volume"), 0)}{thin}</td></tr></table>'
        f'<div class="note">IV at {_fmt(d.get("strike"), 0)} · exp {d.get("fsv_expiry") or "—"}</div>{spark}'
        f'<p class="note">{reasons}</p></div>'
    )


def render_section(d: dict[str, Any]) -> str:
    if not d.get("walls"):
        return ""
    e = d.get("earnings_in_days")
    e_txt = f" · earnings in {e}d" if e is not None else ""
    cards = _wall_card("call", d["walls"]["call"]) + _wall_card("put", d["walls"]["put"])
    gs = d.get("gex_series") or []
    gsvg = _line_svg([(i, (r["gex"] / 1e6 if r["gex"] is not None else None), r["stale"])
                      for i, r in enumerate(gs)], w=1100, h=170, zero=True)
    span = f"{gs[0]['date']} → {gs[-1]['date']}" if gs else ""
    return (
        f'<h2 class="sec">Wall conviction — does the level HOLD? <span class="muted">'
        f'(as of {d.get("as_of")}{e_txt})</span></h2><div class="tw">{cards}</div>'
        '<p class="note">HOLD = stable wall + spot at it + fixed-strike vol calm/offered (dealers defend). '
        'BREAK = same but vol BID at the strike (dealers paying up, not defending). WAIT = earnings '
        'contaminates the vol read. Says hold-vs-break, never direction (rule 4).</p>'
        f'<h2 class="sec">Rolling net GEX ($M per 1% move) <span class="muted">{span} · zero line = long/short '
        'gamma flip · dashed amber = stale / bad-IV day</span></h2>' + gsvg
    )
