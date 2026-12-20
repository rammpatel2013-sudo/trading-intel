"""vanna_book - created 2026-12-19. Dealer vanna on three books, scored against VolSignals (the truth for now).

Mithil 12/19 ("VolSignals is truth for now, keep scoring in background as before"; audit in project doc
claude/hedge-split-vanna-audit-20261219.md). Vanna here = how many ES dealers trade when every option's implied vol
goes up 1 point (parallel, sticky strike), at the close, with each contract's CLOSING IV (book_data.close_ivs).
Sign = our hedge sign: + = dealers BUY ES when vol rises (dealers short vanna); - = dealers SELL when vol rises and
BUY when vol falls (dealers long vanna - what VolSignals shows every time).

Books (all from pos_book_daily):
  naive  - every open contract, dealers long calls / short puts (customers short calls, long puts)
  signed - only what our tape measured (cust_pos); <10% of OI
  mixed  - signed + the unsigned rest of OI on the naive side
``vs_sized`` = naive x labels.VANNA_VS_SCALE - the number pages show until a book matches VolSignals.
Descriptor only (CLAUDE.md rule 4): nothing here writes to ``signals``.
"""

from __future__ import annotations

import statistics
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.positions import book_data as D
from trading_intel.positions import labels as LB
from trading_intel.positions import vs_reads as V

BUMP = 0.01  # +1 vol point


def books(rows: list[dict]) -> dict[str, dict[tuple, float]]:
    """``rows`` = pos_book_daily rows (root, expiry, strike, cp, oi, cust_pos, known) -> customer contracts per book."""
    out: dict[str, dict[tuple, float]] = {"naive": {}, "signed": {}, "mixed": {}}
    for r in rows:
        key = (r["root"], r["expiry"], float(r["strike"]), r["cp"])
        oi, pos, kn = float(r.get("oi") or 0.0), float(r.get("cust_pos") or 0.0), float(r.get("known") or 0.0)
        side = -1.0 if r["cp"] == "C" else 1.0  # naive: customers short calls, long puts
        if oi:
            out["naive"][key] = side * oi
        if pos:
            out["signed"][key] = pos
        mix = pos + side * max(0.0, oi - kn)
        if mix:
            out["mixed"][key] = mix
    return out


def es_per_vol_pt(pos: dict[tuple, float], ivs: dict[tuple, float], spot: float, asof: date) -> float:
    """ES dealers trade when every IV goes up 1 point (contracts with no IV keep their delta)."""
    up = {k: v + BUMP for k, v in ivs.items()}
    return V.dealer_es(pos, up, spot, asof) - V.dealer_es(pos, ivs, spot, asof)


def load_rows(session: Session, d: date) -> list[dict]:
    q = text("SELECT root, expiry, strike, cp, oi, cust_pos, known, spot FROM pos_book_daily "
             "WHERE symbol = 'SPX' AND date = :d")
    out = []
    for r in session.execute(q, {"d": d}):
        m = dict(r._mapping)
        m["expiry"] = D._exp(m["expiry"])
        out.append(m)
    return out


def read(session: Session, d: date, *, scale: float | None = None) -> dict[str, Any]:
    """The three books' vanna at session d's close + the VolSignals-sized read."""
    rows = load_rows(session, d)
    if not rows:
        return {"found": False, "date": d.isoformat(), "why": "no position book for this session"}
    ivs, src = D.close_ivs(session, d)
    spot = D.close_on(session, d) or next((float(r["spot"]) for r in rows if r.get("spot")), None)
    if not ivs or not spot:
        return {"found": False, "date": d.isoformat(), "why": "no closing IVs or no close"}
    b = books(rows)
    v = {name: round(es_per_vol_pt(p, ivs, spot, d)) for name, p in b.items()}
    k = LB.VANNA_VS_SCALE if scale is None else scale
    vs_sized = round(v["naive"] * k)
    return {"found": True, "date": d.isoformat(), "spot": round(spot, 2), "iv_src": src, **v, "scale": k,
            "vs_sized": vs_sized, "read": plain(vs_sized)}


def plain(es: float | None) -> str:
    if es is None:
        return "no read"
    if es < 0:
        return f"vol down 1 pt -> dealers buy about {abs(es):,.0f} ES; vol up -> they sell"
    return f"vol up 1 pt -> dealers buy about {es:,.0f} ES; vol down -> they sell"


def score(session: Session, newest: date | None = None) -> dict[str, Any]:
    """Every VolSignals vanna point we have a book for: sign right? size ratio? + the scale it implies now."""
    days = {}
    for d, vs in sorted(LB.VS_VANNA_ES.items()):
        r = read(session, d, scale=LB.VANNA_VS_SCALE)
        if not r.get("found"):
            days[d.isoformat()] = {"vs": vs, "found": False, "why": r.get("why")}
            continue
        row = {"vs": vs, "found": True, "spot": r["spot"], "iv_src": r["iv_src"]}
        for name in ("naive", "signed", "mixed", "vs_sized"):
            ours = r[name]
            row[name] = ours
            row[f"{name}_sign_ok"] = (ours < 0) == (vs < 0) and ours != 0
            row[f"{name}_x"] = round(ours / vs, 2) if vs else None
        days[d.isoformat()] = row
    done = [x for x in days.values() if x.get("found")]
    summary = {}
    for name in ("naive", "signed", "mixed", "vs_sized"):
        xs = [x[f"{name}_x"] for x in done if x.get(f"{name}_x") is not None]
        summary[name] = {"sign_right": sum(1 for x in done if x[f"{name}_sign_ok"]), "of": len(done),
                         "median_size_x": round(statistics.median(xs), 2) if xs else None}
    ratios = [x["vs"] / x["naive"] for x in done if x.get("naive")]
    out = {"rule": "dealer ES per +1 vol pt at the close; VolSignals = truth (12/19)", "days": days,
           "summary": summary, "scale_in_use": LB.VANNA_VS_SCALE,
           "scale_now": round(statistics.median(ratios), 3) if ratios else None}
    if newest is not None:
        out["newest"] = read(session, newest)
    return out
