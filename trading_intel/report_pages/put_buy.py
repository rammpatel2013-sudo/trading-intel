"""SPX OTM put buy ratio in the standard look (2026-12-04). Data = scripts/spx_put_buy_ratio_report.build rows.

``read_line`` is passed in by the script (its read() text) so the wording stays in one place.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from trading_intel import report_style as rs


def _pct(v: float | None) -> str:
    return "–" if v is None else f"{v * 100:.0f}%"


def render(rows: list[dict[str, Any]], read_line: Callable[[dict[str, Any]], str] | None = None) -> str:
    if not rows:
        return rs.page("SPX put buy ratio", rs.hero("SPX put buy ratio", "No data", ()), [])
    r = rows[-1]
    zc = r.get("z_cvx")
    if zc is None:
        title, tone = "Not enough history yet", "n"
    elif zc >= 0.5:
        title, tone = "Customers bought more OTM puts than usual", "r"
    elif zc <= -0.5:
        title, tone = "Customers bought fewer OTM puts than usual", "g"
    else:
        title, tone = "OTM put buying about normal", "n"
    agree = r.get("agree")
    tiles = [(_pct(r.get("cvx_prem")), f"bought share (Convex) · z {rs.num(zc, 1, True)}"),
             (_pct(r.get("tape")), f"bought share (tape) · {r.get('tape_n', 0):,} prints"),
             ("–" if agree is None else ("yes" if agree else "NO"), "both on the same side?"),
             (rs.num((r.get("rr") or 0) * 100 if r.get("rr") is not None else None, 1),
              f"25Δ RR · {rs.num((r.get('d_rr') or 0) * 100, 1, True)} today")]
    line = read_line(r) if read_line else ""
    parts = line.split(". ", 1)
    pill = (parts[1].rstrip(".")[:140], tone) if len(parts) > 1 and parts[1] else None
    hero = rs.hero(f"SPX OTM put buying · {r['date']}", title, tiles, pill)
    tail = rows[-40:]
    xs = [x["date"][5:].replace("-", "/") for x in tail]
    secs = [rs.section("Read", "", f'<div class="card">{rs.esc(line)}</div>') if line else "",
            rs.section("Share of OTM put premium bought", "50% = balanced. Convex split (orange) vs quote-checked "
                       "tape (blue).", rs.lines([("Convex", "o", [x["cvx_prem"] * 100 if x.get("cvx_prem") is not None
                                                                  else None for x in tail]),
                                                ("tape", "b", [x["tape"] * 100 if x.get("tape") is not None else None
                                                               for x in tail])], xs, fmt="{:.0f}%")),
            rs.section("25Δ risk reversal (put − call IV)", "Rising = put skew steeper. Grey = SPX.",
                       rs.lines([("RR", "r", [x["rr"] * 100 if x.get("rr") is not None else None for x in tail])], xs,
                                fmt="{:.1f}", right=("SPX", "m", [x["spot"] for x in tail])))]
    hist = rs.kv((x["date"][5:], f"SPX {x['spot']:,.0f} · Convex <b>{_pct(x.get('cvx_prem'))}</b> z "
                  f"{rs.num(x.get('z_cvx'), 1, True)} · tape {_pct(x.get('tape'))} ({x.get('tape_n', 0)})")
                 for x in reversed(rows[-15:]))
    secs.append(rs.section("More", "", rs.details("Last 15 sessions", f'<div class="card">{hist}</div>')))
    foot = ("SPX OTM puts 0–11 DTE. Convex split = its buy/sell guess (mid prints included); tape = prints from $5k "
            "that traded at the bid or ask, spreads and financing removed. No vendor calls. Descriptor, not a signal.")
    return rs.page(f"SPX put buy ratio {r['date']}", hero, secs, foot)
