"""Rarity flow page (created 2026-11-28, build-queue 0m) -> scripts/cvxmap/data/rare_flow.html
(http://192.168.1.211:8899/rare_flow.html).

The day's option contracts ranked by how unusual they are for that name (trading_intel.flow.rarity): score bar,
reasons, size vs OI, premium vs the name's normal day, side, strike / DTE / % OTM. Phone first, no script.
Stores nothing.

    python scripts/rare_flow_page.py [--day 2026-11-27] [--top 30] [--index] [--out path]
"""

from __future__ import annotations

import argparse
import html
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from trading_intel.flow.rarity import MIN_CLEAN, rare_flow  # noqa: E402

OUT = ROOT / "scripts" / "cvxmap" / "data" / "rare_flow.html"
GREEN, RED, GREY, ORANGE = "#2e9e4f", "#d64541", "#8a8f98", "#e08a1e"


def _usd(x: float | None) -> str:
    if x is None:
        return "-"
    a = abs(x)
    return "$" + (f"{a / 1e6:.1f}M" if a >= 1e6 else f"{a / 1e3:.0f}K")


def _x(v: float | None) -> str:
    return "-" if v is None else f"{v:.2f}x"


def card(r: dict) -> str:
    col = RED if r["score"] >= 70 else ORANGE if r["score"] >= 50 else GREY
    side_col = GREEN if (r["side"] == "bought") == (r["cp"] == "C") and r["side"] in ("bought", "sold") else (
        RED if r["side"] in ("bought", "sold") else GREY)
    k = f"{r['strike']:g}{r['cp']}"
    otm = "" if r["otm_pct"] is None else f" · {r['otm_pct']:+.1f}% OTM" if r["otm_pct"] >= 0 else \
        f" · {-r['otm_pct']:.1f}% ITM"
    why = html.escape("; ".join(r["why"]) or "nothing unusual")
    warn = "" if r["baseline_ok"] else f" <span class='muted'>(only {r['clean_sessions']} clean sessions)</span>"
    return (
        f"<div class='card'><div class='top'><b>{html.escape(r['root'])}</b> {k} {r['expiry']} "
        f"<span class='muted'>({r['dte']}d{otm})</span>"
        f"<span class='score' style='background:{col}'>{r['score']}</span></div>"
        f"<div class='bar'><div style='width:{r['score']}%;background:{col}'></div></div>"
        f"<div class='row'><span style='color:{side_col}'><b>{r['side']}</b></span> {_usd(r['notional'])} · "
        f"{r['size']:,} lots · OI {r['oi'] if r['oi'] is not None else '-'} · size/OI {_x(r['vs_oi'])} · "
        f"vs normal day {_x(r['vs_root'])}</div>"
        f"<div class='why'>{why}{warn}</div></div>"
    )


def render(res: dict) -> str:
    rows = res.get("rows") or []
    trust = ("" if res.get("trusted") else
             f"<p class='warn'>Baseline not trusted yet: {res.get('clean_sessions', 0)} clean tape sessions "
             f"(need {MIN_CLEAN}). Read 'size/OI' and 'first print' first; 'vs normal day' firms up later.</p>")
    body = "\n".join(card(r) for r in rows) or "<p class='muted'>No contracts above the floor.</p>"
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Rare flow {res.get('day')}</title>
<style>body{{font:15px/1.4 system-ui,sans-serif;margin:12px;max-width:760px;color:#222}}
h1{{font-size:20px;margin:0 0 4px}}.muted{{color:{GREY}}}.warn{{background:#fff4e0;padding:8px;border-radius:6px}}
.card{{border:1px solid #e3e5e8;border-radius:8px;padding:10px;margin:8px 0}}.top{{display:flex;gap:6px;
align-items:center;flex-wrap:wrap}}.score{{margin-left:auto;color:#fff;border-radius:12px;padding:1px 9px;
font-weight:700}}.bar{{height:6px;background:#eef0f2;border-radius:3px;margin:6px 0}}.bar div{{height:6px;
border-radius:3px}}.row{{font-size:14px}}.why{{font-size:13px;color:#444;margin-top:3px}}</style></head><body>
<h1>Rare option flow · {res.get('day')}</h1>
<p class="muted">How unusual each contract is for THAT name: size vs open interest, premium vs the name's normal
day, first print in the contract / strike, busy day for the name. 50+ rare, 70+ very rare. Descriptor only -
not a buy or sell call. {res.get('n_rare', 0)} rare of {res.get('n_scored', 0)} contracts scored · source
{res.get('source', '-')}.</p>{trust}
{body}</body></html>"""


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="rare_flow_page")
    ap.add_argument("--day")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--index", action="store_true", help="include SPX / SPY / QQQ ... roots")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    day = date.fromisoformat(a.day) if a.day else None
    with make_session_factory(get_settings())() as s:
        res = rare_flow(s, day, top=a.top, include_index=a.index)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(res), encoding="utf-8", newline="\n")
    print(f"rare_flow_page: {out} ({res.get('n_rare', 0)} rare / {res.get('n_scored', 0)}, "
          f"clean sessions {res.get('clean_sessions')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
