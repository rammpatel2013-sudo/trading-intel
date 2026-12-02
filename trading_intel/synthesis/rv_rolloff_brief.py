"""Daily-brief block: realized-vol roll-off calendar (built 2026-12-02).

Realized vol is an average of how much the market moved over the last N
sessions. A big day sits inside that average for exactly N sessions, then
drops out — and measured risk falls even if nothing happens that day.
Vol-control / risk-parity funds size their stock exposure off this number, so
a big day leaving the window while the tape is calm means mechanical buying
(Doc McGraw "RV floor launchpad"; McElligott vol-control re-lever).

Pure function + renderer. The close series comes from
``daily_brief._spy_closes`` (SPY, the maintained daily-quote series — SPX
realized vol is ~identical), so no new DB query. Calm-tape assumption: every
future session is a 0% day, so the path is a FLOOR, not a forecast.
Descriptor only (FlashAlpha rule 4).
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import numpy as np

from trading_intel.synthesis.render_utils import _esc, _fmt
from trading_intel.timeutils import is_trading_session

#: (window in sessions, plain label). 21 = the 1-month window vol-control funds use.
WINDOWS: tuple[tuple[int, str], ...] = ((21, "1-month"), (10, "10-day"))
#: A day that moved this much (abs, simple return) counts as a "big day".
BIG_MOVE = 0.02
#: Sessions shown on the chart (the event list runs the full 21).
CHART_SESSIONS = 21
#: A single day this size resets the clock (the kill switch in the read).
RESET_MOVE_PCT = 3.0
_ANN = math.sqrt(252)


def _next_sessions(after: date, n: int) -> list[date]:
    out: list[date] = []
    d = after
    while len(out) < n:
        d += timedelta(days=1)
        if is_trading_session(d):
            out.append(d)
    return out


def _rv(r: np.ndarray) -> float | None:
    return float(np.std(r, ddof=1) * _ANN) if r.size >= 2 else None


def build_rv_rolloff(
    series: list[tuple[date, float]],
    *,
    vix: float | None = None,
    big: float = BIG_MOVE,
) -> dict[str, Any] | None:
    """Roll-off calendar from ascending (date, close) pairs. None when too short."""
    longest = max(w for w, _ in WINDOWS)
    if len(series) < longest + 2:
        return None
    dates = [d for d, _ in series]
    closes = np.asarray([c for _, c in series], dtype=float)
    if not np.all(np.isfinite(closes)) or np.any(closes <= 0):
        return None
    rets = np.diff(np.log(closes))
    rdates = dates[1:]
    last = dates[-1]
    fut = _next_sessions(last, longest)

    paths: dict[int, list[float | None]] = {}
    events: list[dict[str, Any]] = []
    for w, label in WINDOWS:
        base, bdates = rets[-w:], rdates[-w:]
        path = [_rv(np.concatenate([base[k:], np.zeros(k)])) for k in range(longest + 1)]
        paths[w] = path
        for k in range(1, w + 1):
            r = float(base[k - 1])
            move = math.expm1(r)
            if abs(move) < big or path[k - 1] is None or path[k] is None:
                continue
            events.append({
                "date": fut[k - 1].isoformat(),
                "window": w,
                "label": label,
                "day_out": bdates[k - 1].isoformat(),
                "move_pct": move * 100.0,
                "rv_before": path[k - 1] * 100.0,
                "rv_after": path[k] * 100.0,
            })
    events.sort(key=lambda e: (e["date"], -e["window"]))

    rv21 = paths[21]
    # The NEXT roll-off leads (events are date-sorted, 1-month window first on a tie).
    headline_ev = events[0] if events else None

    cross = None
    if vix is not None and rv21[0] is not None and rv21[0] * 100 > vix:
        for k in range(1, len(rv21)):
            if rv21[k] is not None and rv21[k] * 100 <= vix:
                cross = fut[k - 1].isoformat()
                break

    return {
        "as_of": last.isoformat(),
        "symbol": "SPY",
        "rv_now": {w: (p[0] * 100 if p[0] is not None else None) for w, p in paths.items()},
        "rv_floor": {w: min((x for x in p if x is not None), default=None) for w, p in paths.items()},
        "chart_dates": [last.isoformat()] + [d.isoformat() for d in fut[:CHART_SESSIONS]],
        "paths": {w: [(x * 100 if x is not None else None) for x in p[: CHART_SESSIONS + 1]]
                  for w, p in paths.items()},
        "events": events,
        "headline": headline_ev,
        "vix": vix,
        "vix_cross": cross,
    }


# ── render ────────────────────────────────────────────────────────────


def _md(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a} {d:%b} {d.day:02d}"


def _wd(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a} {d.month}/{d.day}"


def _short(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.month}/{d.day}"


def _chart_svg(rv: dict[str, Any]) -> str:
    dates = rv["chart_dates"]
    p21, p10 = rv["paths"].get(21) or [], rv["paths"].get(10) or []
    vix = rv.get("vix")
    vals = [x for x in p21 + p10 if x is not None] + ([vix] if vix else [])
    if not vals or len(dates) < 2:
        return ""
    w, h, l, r, t, b = 360, 190, 34, 10, 12, 30
    ymax = max(vals) * 1.1
    n = len(dates) - 1

    def x(i: int) -> float:
        return l + (w - l - r) * i / n

    def y(v: float) -> float:
        return t + (h - t - b) * (1 - v / ymax)

    def line(p: list[float | None], color: str, width: float) -> str:
        pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(p) if v is not None)
        return f'<polyline fill="none" stroke="{color}" stroke-width="{width}" points="{pts}"/>'

    grid = ""
    step = 10 if ymax > 25 else 5
    for g in range(0, int(ymax) + 1, step):
        grid += (f'<line x1="{l}" x2="{w - r}" y1="{y(g):.1f}" y2="{y(g):.1f}" stroke="#e8ecf2"/>'
                 f'<text x="{l - 4}" y="{y(g) + 4:.1f}" text-anchor="end" font-size="11" fill="#5b6673">{g}%</text>')
    ev_dates = {e["date"] for e in rv.get("events") or []}
    marks, labels, last_lab = "", "", 0
    for i, d in enumerate(dates):
        if d in ev_dates:
            marks += f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{t}" y2="{h - b}" stroke="#c0392b" stroke-dasharray="2,3"/>'
        if i == 0 or (d in ev_dates and i - last_lab >= 3):
            last_lab = i
            labels += (f'<text x="{x(i):.1f}" y="{h - b + 16}" text-anchor="middle" font-size="11" '
                       f'fill="{"#c0392b" if d in ev_dates else "#5b6673"}">{"now" if i == 0 else _short(d)}</text>')
    vline = ""
    if vix:
        vline = (f'<line x1="{l}" x2="{w - r}" y1="{y(vix):.1f}" y2="{y(vix):.1f}" stroke="#6f4bc0" '
                 f'stroke-width="2" stroke-dasharray="6,4"/>'
                 f'<text x="{l + 4}" y="{y(vix) - 5:.1f}" text-anchor="start" font-size="12" font-weight="700" '
                 f'fill="#6f4bc0">VIX {vix:.1f}</text>')
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" style="max-width:560px;display:block" '
            f'role="img" aria-label="Realized vol roll-off path">{grid}{marks}{vline}'
            f'{line(p21, "#1f7ae0", 3)}{line(p10, "#e08a1f", 2.5)}{labels}</svg>')


def rv_rolloff_html(ctx: dict[str, Any]) -> str:
    rv = ctx.get("rv_rolloff")
    if not rv:
        return ""
    ev = rv.get("events") or []
    hd = rv.get("headline")
    now21, now10 = rv["rv_now"].get(21), rv["rv_now"].get(10)
    if hd:
        lead = (f"<b>{_esc(_md(hd['date']))}</b>: the <b>{hd['move_pct']:+.1f}%</b> day from "
                f"{_esc(_md(hd['day_out']))} leaves the {_esc(hd['label'])} average → measured risk "
                f"<b>{hd['rv_before']:.0f}% → {hd['rv_after']:.0f}%</b> if the tape stays calm.")
    else:
        lead = "No big day (2%+) leaves the realized-vol windows in the next month — no roll-off tailwind."
    vix = rv.get("vix")
    vix_line = ""
    if vix and now21:
        if now21 > vix:
            when = f" — drops under VIX by {_esc(_md(rv['vix_cross']))}" if rv.get("vix_cross") else ""
            vix_line = (f"<li>Realized ({now21:.0f}%) is <b>above</b> VIX ({vix:.1f}) today{when}. "
                        f"Once realized falls under VIX, the case for paying up for options weakens → VIX tends to drift lower.</li>")
        else:
            vix_line = f"<li>Realized ({now21:.0f}%) is already under VIX ({vix:.1f}) — options price more risk than the tape shows.</li>"
    rows = "".join(
        f'<tr><td class="d"><b>{_esc(_wd(e["date"]))}</b></td><td class="d">{_esc(_wd(e["day_out"]))}</td>'
        f'<td class="{"neg" if e["move_pct"] < 0 else "pos"}"><b>{e["move_pct"]:+.1f}%</b></td>'
        f'<td class="c">{"1M" if e["window"] == 21 else "10D"}</td>'
        f'<td style="white-space:nowrap">{e["rv_before"]:.0f}→<b>{e["rv_after"]:.0f}%</b></td></tr>'
        for e in ev[:10]
    )
    table = (f'<table style="font-size:14px;margin-top:10px"><tr><th class="d">Leaves on</th><th class="d">Big day</th>'
             f'<th>Move</th><th class="c">Avg</th><th>Realized</th></tr>{rows}</table>') if rows else ""
    return f"""<h2 class="sec"><span class="n">RV</span>Realized-vol roll-off calendar</h2>
<div class="card"><div style="font-size:15.5px;line-height:1.55">{lead}</div>
{_chart_svg(rv)}
<div class="legend"><span><span class="sw" style="background:#1f7ae0"></span> 1-month realized {_fmt(now21, 0)}%</span>
<span><span class="sw" style="background:#e08a1f"></span> 10-day realized {_fmt(now10, 0)}%</span>
<span><span class="sw" style="background:#6f4bc0"></span> VIX</span>
<span style="color:#c0392b">┆ big day leaves</span><span class="dim">1M = 1-month avg · 10D = 10-day avg</span></div>
{table}
<ul style="font-size:14px;line-height:1.55;margin:10px 0 0 0;padding-left:18px">
<li>Realized vol = average size of daily moves. A big day leaves the average after 21 sessions (10 for the short one), so measured risk falls even if nothing happens.</li>
<li>Vol-control funds size stock holdings off this average → falling realized = <b>mechanical buying</b>, if the days stay calm.</li>
{vix_line}
<li><b>Kill switch:</b> any {RESET_MOVE_PCT:.0f}%+ day before the date becomes the new big day and the clock restarts.</li>
</ul>
<div class="note">Lines assume every coming day is flat — a floor, not a forecast. SPY closes through {_esc(rv.get("as_of"))}.</div></div>"""
