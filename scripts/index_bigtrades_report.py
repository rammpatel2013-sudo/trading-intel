"""Index big-trades report — the biggest SPX/SPY/QQQ option prints on the
market-wide Convex tape, GROUPED INTO STRUCTURES (spreads / flies / calendars /
rolls) instead of read leg-by-leg, with dealer-positioning context, rendered to
one self-contained mobile HTML and pushed to Telegram.

Why structures, not legs: on the index tape a single desk trade prints as
several rows. Same lot size across two lines in the same instant = a pair (a
vertical, a fly, or a calendar/roll — close near, open far). The per-leg
``aggressor_side`` is which side lifted/hit THAT leg; it is NOT the trade's
direction, and summing it into "bought vs sold" is misleading (you routinely see
a roll print "sell" on both legs). So we cluster by (root, ~timestamp), classify
the structure, and only read direction on genuinely standalone outrights — and
even then flag deep-ITM/financing lines as non-directional.

Reads the LIVE tape via ``ConvexClient.time_and_sales`` (ONE market-wide call)
plus the latest EOD positioning via the ``get_profile`` reader (no extra vendor
calls). Live-only — run during/after RTH (the tape zeroes after 4pm). The pure
builders import nothing from the vendor stack, so they render offline for tests.
Descriptor only (rule 4).

Run:
    python scripts/index_bigtrades_report.py             # build + push to Telegram
    python scripts/index_bigtrades_report.py --no-push   # build only
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

# ── config ───────────────────────────────────────────────────────────────────
INDEX_ROOTS: tuple[str, ...] = ("SPX", "SPXW", "SPY", "QQQ")
PREMIUM_FLOOR: dict[str, float] = {"SPX": 250_000, "SPXW": 250_000, "SPY": 100_000, "QQQ": 100_000}
_DEFAULT_OUT = (Path(__file__).resolve().parents[1] / "reports") / f"index_bigtrades_{date.today().isoformat()}.html"
_CLUSTER_WINDOW_S = 2.0   # legs within this many seconds (same root) = one structure
_VALID_COLS = (
    "time", "symbol", "bid_price", "ask_price", "price", "theo", "size", "value",
    "exchange_sale_conditions", "aggressor_side", "spot", "delta", "gamma",
    "vega", "theta", "volatility",
)
_SWEEP_CODES = frozenset({"I"})            # ISO / intermarket sweep
_BLOCK_CODES = frozenset({"t", "m", "D"})  # negotiated / block prints on the index tape


# ── helpers ──────────────────────────────────────────────────────────────────
def _epoch(t) -> float | None:
    ts = pd.to_datetime(t, errors="coerce", utc=True)
    return None if pd.isna(ts) else ts.value / 1e9


def _dte(expiration, asof: date) -> int | None:
    exp = pd.to_datetime(expiration, errors="coerce")
    return None if pd.isna(exp) else (exp.date() - asof).days


def _tenor(dte: int | None) -> str:
    if dte is None:
        return "?"
    return ("0-1w" if dte <= 7 else "~1m" if dte <= 45 else "3-6m" if dte <= 180
            else "6-12m" if dte <= 365 else "LEAP")


def _is_financing_leg(kind: str, delta, dte: int | None) -> bool:
    """Deep-ITM call (synthetic-long / financing) or long-dated high-delta LEAP."""
    ad = abs(delta) if isinstance(delta, (int, float)) else None
    if ad is None or dte is None or kind != "call":
        return False
    return ad >= 0.85 or (ad >= 0.70 and dte >= 365)


def _fmt_prem(v: float) -> str:
    a = abs(float(v or 0))
    if a >= 1e9:
        return f"${a/1e9:.2f}B"
    if a >= 1e6:
        return f"${a/1e6:.1f}M"
    if a >= 1e3:
        return f"${a/1e3:.0f}K"
    return f"${a:.0f}"


def _sizes_matched(sizes: list[float], tol: float = 0.20) -> bool:
    s = [x for x in sizes if x]
    if len(s) < 2:
        return False
    return (max(s) - min(s)) / max(s) <= tol


# ── the core: cluster legs into structures ───────────────────────────────────
def group_structures(prints: list[dict], asof: date, window_s: float = _CLUSTER_WINDOW_S) -> list[dict]:
    """Cluster index prints by (root, ~timestamp) and classify each cluster.

    Returns a list of structure dicts, each with: kind label, legs, total premium,
    tenor, ``is_multi`` (>=2 legs), ``is_financing`` (structural/neutral), and
    ``is_directional`` (a readable outright).
    """
    rows = []
    for p in prints:
        rows.append({**p, "_t": _epoch(p.get("time")), "_dte": _dte(p.get("expiration"), asof)})
    rows.sort(key=lambda r: (str(r.get("root")), r["_t"] if r["_t"] is not None else 0.0))

    clusters: list[list[dict]] = []
    cur: list[dict] = []
    for r in rows:
        if cur and r.get("root") == cur[-1].get("root") and r["_t"] is not None \
                and cur[-1]["_t"] is not None and abs(r["_t"] - cur[-1]["_t"]) <= window_s:
            cur.append(r)
        else:
            if cur:
                clusters.append(cur)
            cur = [r]
    if cur:
        clusters.append(cur)
    return [_classify_structure(c) for c in clusters]


def _classify_structure(legs: list[dict]) -> dict:
    root = str(legs[0].get("root"))
    exps = sorted({str(l.get("expiration"))[:10] for l in legs})
    strikes = sorted({float(l["strike"]) for l in legs if isinstance(l.get("strike"), (int, float))})
    kinds = {str(l.get("opt_kind")).lower() for l in legs}
    total = sum(float(l.get("premium") or 0) for l in legs)
    dtes = [l["_dte"] for l in legs if l["_dte"] is not None]
    dte_min = min(dtes) if dtes else None
    kpref = "call" if kinds == {"call"} else "put" if kinds == {"put"} else "call/put"
    fin_leg = any(_is_financing_leg(str(l.get("opt_kind")).lower(), l.get("delta"), l["_dte"]) for l in legs)
    matched = _sizes_matched([float(l.get("size") or 0) for l in legs])

    n = len(legs)
    if n == 1:
        stype, label = "outright", None
    elif len(exps) == 1 and len(strikes) >= 2:
        base = {2: "vertical", 3: "fly", 4: "condor"}.get(len(strikes), "spread")
        stype = base
        lohi = "/".join(f"{s:,.0f}" for s in strikes)
        label = f"{lohi} {kpref} {base if base!='vertical' else 'spread'} · {exps[0]}"
    elif len(strikes) == 1 and len(exps) >= 2:
        stype = "calendar"
        label = f"{strikes[0]:,.0f} {kpref} calendar/roll · {exps[0]}→{exps[-1]}"
    elif kinds == {"call", "put"} and len(strikes) >= 2:
        stype = "risk-reversal"
        label = f"{'/'.join(f'{s:,.0f}' for s in strikes)} risk-reversal/collar · {exps[0]}"
    else:
        stype = "combo"
        label = f"{root} combo · {len(legs)} legs"

    # A multi-leg structure with a deep-ITM/financing leg = structural (neutral).
    # A single outright is directional only if near-dated, mid-delta, non-financing.
    is_directional = False
    if n == 1:
        l = legs[0]
        d = l.get("delta")
        ad = abs(d) if isinstance(d, (int, float)) else None
        is_directional = bool(
            not fin_leg and ad is not None and l["_dte"] is not None
            and l["_dte"] <= 365 and 0.15 <= ad <= 0.85
        )
    return {
        "root": root, "type": stype, "label": label, "legs": legs, "n": n,
        "premium": total, "tenor": _tenor(dte_min), "dte": dte_min,
        "expiries": exps, "strikes": strikes, "kinds": kpref,
        "is_multi": n >= 2, "size_matched": matched,
        "is_financing": fin_leg or stype in ("calendar",),
        "is_directional": is_directional,
        "has_sweep": any(str(l.get("condition") or "") in _SWEEP_CODES for l in legs),
    }


def _directional_read(outrights: list[dict]) -> tuple[int, str]:
    """Lean from standalone directional outrights only (side × call/put). Caveated."""
    lean = 0
    for s in outrights:
        l = s["legs"][0]
        side = 1 if str(l.get("aggressor_side")).lower() == "buy" else -1 if str(l.get("aggressor_side")).lower() == "sell" else 0
        cp = 1 if str(l.get("opt_kind")).lower() == "call" else -1
        lean += side * cp
    if not outrights:
        txt = "no standalone directional prints — all big flow is structures/rolls"
    elif lean <= -2:
        txt = "defensive — selling upside calls / buying downside puts (capping & hedging), not a pressed short"
    elif lean < 0:
        txt = "mildly defensive — some upside call supply"
    elif lean == 0:
        txt = "two-sided / mixed"
    elif lean >= 2:
        txt = "offensive — buying upside calls (leaning long)"
    else:
        txt = "mildly offensive"
    return lean, txt


# ── page (2026-12-04: the standard report look, trading_intel/report_style.py) ─────────
def _leg_txt(l: dict) -> str:
    k = "C" if str(l.get("opt_kind")).lower() == "call" else "P"
    return (f'{int(l.get("size") or 0):,}× {int(l["strike"]):,}{k} {str(l.get("expiration"))[:10]} · '
            f'Δ{float(l.get("delta") or 0):.2f} [{str(l.get("aggressor_side"))[:1].upper()}]')


def build_html(prints: list[dict], positioning: dict, *, asof: date, now_str: str, top: int = 22) -> str:
    from trading_intel import report_style as rs

    idx = [p for p in prints if str(p.get("root", "")).upper() in INDEX_ROOTS
           and float(p.get("premium") or 0) >= PREMIUM_FLOOR.get(str(p.get("root")).upper(), 1e9)]
    structures = group_structures(idx, asof)
    structures.sort(key=lambda s: s["premium"], reverse=True)
    multi = [s for s in structures if s["is_multi"]]
    outrights = [s for s in structures if not s["is_multi"]]
    dir_outrights = [s for s in outrights if s["is_directional"]]
    lean, lean_txt = _directional_read(dir_outrights)
    n_spread = sum(1 for s in multi if s["type"] != "calendar")
    n_roll = sum(1 for s in multi if s["type"] == "calendar")
    tone = "g" if lean > 0 else "r" if lean < 0 else "n"
    tiles = [(str(n_spread), "spreads / flies"), (str(n_roll), "rolls (financing)"), (str(len(outrights)), "outrights"),
             (str(len(dir_outrights)), "directional")]
    hero = rs.hero(f"Index big trades · SPX SPY QQQ · {now_str}", "Big dollars are structures, not bets"
                   if len(dir_outrights) <= n_spread + n_roll else "Directional prints lead the tape", tiles,
                   (f"Directional flow: {lean_txt}", tone))
    pos = [(sym, f"<b>{'LONG' if pz.get('spot', 0) >= pz.get('flip', 0) else 'SHORT'} gamma</b> · flip "
            f"{pz.get('flip', 0):,.0f} · EOD {rs.esc(str(pz.get('as_of', '')))}")
           for sym in ("SPX", "SPY") if (pz := positioning.get(sym))]
    srows = []
    for st in multi[:top]:
        tags = [st["type"]] + (["financing"] if st["is_financing"] else []) + (["sweep"] if st["has_sweep"] else []) \
            + (["size-matched"] if st["size_matched"] else [])
        srows.append(("◆", "p" if st["type"] != "calendar" else "b", f"{st['label'] or st['type']} · "
                      f"{_fmt_prem(st['premium'])}", f"{st['tenor']} · {st['n']} legs · {', '.join(tags)}"))
    legs = "".join(f'<div class="card"><b>{rs.esc(st["label"] or st["type"])}</b><br>'
                   + "<br>".join(rs.esc(_leg_txt(l)) for l in st["legs"]) + "</div>" for st in multi[:top])
    orows = []
    for st in outrights[:top]:
        l = st["legs"][0]
        side = str(l.get("aggressor_side") or "mid").lower()
        k = "C" if str(l.get("opt_kind")).lower() == "call" else "P"
        tag = "financing" if st["is_financing"] else "directional" if st["is_directional"] else ""
        orows.append(("▲" if side == "buy" else "▼" if side == "sell" else "•",
                      "g" if side == "buy" else "r" if side == "sell" else "n",
                      f"{st['root']} {int(l['strike']):,}{k} · {_fmt_prem(st['premium'])}",
                      f"{st['tenor']} · {str(l.get('expiration'))[:10]} · {int(l.get('size') or 0):,}× · "
                      f"Δ{float(l.get('delta') or 0):.2f} · IV {float(l.get('iv') or 0) * 100:.0f}% · "
                      f"{side}?{' · ' + tag if tag else ''}"
                      + (" · sweep" if st["has_sweep"] else "")))
    secs = [rs.section("Dealer positioning", "Last end-of-day book.", rs.kv(pos)) if pos else "",
            rs.section("Structures", "Spreads, flies and rolls - legs read together.",
                       (rs.rows(srows) + rs.details("Legs", legs)) if srows else '<p class="cap">None.</p>'),
            rs.section("Outrights", "Single leg. ▲/▼ = which side lifted the print, not the trade's direction.",
                       rs.rows(orows) if orows else '<p class="cap">None.</p>')]
    foot = ("Legs clustered by root within ±2 s; matched size = one structure. Financing = deep-ITM call or LEAP; roll = "
            "same strike, two expiries. Aggressor side per leg is observed but is not reliable trade direction. "
            "Descriptor only - not advice.")
    return rs.page("Index big trades", hero, secs, foot)


# ── live fetch + positioning (vendor imports inside; not needed for tests) ────
def _num(v):
    n = pd.to_numeric(v, errors="coerce")
    return float(n) if pd.notna(n) else None


def _fetch_prints(settings, *, limit: int = 300) -> list[dict]:
    from trading_intel.clients.convex import ConvexClient

    df = ConvexClient(settings).time_and_sales(None, limit=limit, orderby="value", cols=_VALID_COLS)
    out: list[dict] = []
    if df is None or df.empty:
        return out
    for _, r in df.iterrows():
        out.append({
            "time": str(r.get("time")), "symbol": r.get("symbol"), "root": r.get("root"),
            "expiration": r.get("expiration"), "strike": _num(r.get("strike")),
            "opt_kind": r.get("opt_kind"), "size": _num(r.get("size")),
            "premium": _num(r.get("premium", r.get("value"))), "condition": r.get("exchange_sale_conditions"),
            "aggressor_side": r.get("aggressor_side"), "spot": _num(r.get("spot")),
            "delta": _num(r.get("delta")), "iv": _num(r.get("iv", r.get("volatility"))),
        })
    return out


def _positioning(settings) -> dict:
    out: dict = {}
    try:
        from trading_intel.mcp import profile_tool as pt
        from trading_intel.memory.db import make_session_factory
        with make_session_factory(settings)() as s:
            for sym in ("SPX", "SPY"):
                p = pt.get_profile(s, sym)
                g = ((p or {}).get("profiles") or {}).get("gamma") or {}
                if p and p.get("found") and g.get("flip") is not None:
                    out[sym] = {"flip": g["flip"], "spot": p.get("spot"), "as_of": p.get("as_of")}
    except Exception:  # noqa: BLE001 — positioning is optional context
        pass
    return out


def build(*, settings=None, out_path: str | None = None, top: int = 22) -> str:
    from trading_intel.config import get_settings
    from trading_intel.timeutils import eastern_now

    settings = settings or get_settings()
    now = eastern_now()
    html = build_html(_fetch_prints(settings), _positioning(settings), asof=now.date(),
                      now_str=now.strftime("as of %Y-%m-%d %H:%M ET"), top=top)
    out = (Path(out_path) if out_path else _DEFAULT_OUT).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return str(out)


def run(*, settings=None, push: bool = True, top: int = 22) -> str:
    from trading_intel.config import get_settings

    settings = settings or get_settings()
    path = build(settings=settings, top=top)
    if push:
        from trading_intel.clients.telegram import TelegramClient
        TelegramClient(settings).send_document(path, caption="Index big trades — by structure (live tape)")
    return path


def main() -> None:
    import argparse

    import structlog

    ap = argparse.ArgumentParser(description="Index big-trades (structure-grouped) report → Telegram.")
    ap.add_argument("--no-push", action="store_true", help="build only; do not push")
    ap.add_argument("--top", type=int, default=22)
    args = ap.parse_args()
    structlog.configure(processors=[structlog.processors.add_log_level,
                                    structlog.processors.TimeStamper(fmt="iso"),
                                    structlog.processors.JSONRenderer()])
    print("index-bigtrades written:", run(push=not args.no_push, top=args.top))


if __name__ == "__main__":
    main()
