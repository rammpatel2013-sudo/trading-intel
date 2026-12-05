"""Far-dated index option flow from our tape (2026-12-05) - pure logic, no database. Job: scheduler/jobs/far_flow.py.

Mithil 12/05: "lots of volume come for monthly / quarterly during day time, specifically end of month"; "we will start
seeing q flow end in March by mid Dec, aren't we missing those?". The live minute pull stops at 26 expiries (~36 days),
but the tape (tas_prints, $5k floor) already holds every far-dated print with its quote position and spread tags
(12/04: ~90-100% of far-dated SPX volume; 11/30-12/04: 275k contracts / $6.2B on the Mar-19-2027 expiry alone).
No extra vendor pull.

Per symbol family (SPX = SPX + SPXW + SPXO, SPY, QQQ) and expiry more than ``MIN_DTE`` days out, over the last few sessions:
    buy / sell contracts and premium  - every non-financing print by its own quote position (lad-v2, the ladder rule)
    unsigned                          - mid / outside / no quote (left out of buy / sell, shown so nothing hides)
    spread share                      - share of contracts printed as spread legs
    net by session                    - buy - sell per session, oldest first
Packages: spread-leg prints joined one side per package (lad-v1, trading_intel/positions/tape_sign.packages), the
biggest ones listed with their shape and legs; a package with every leg 3%+ in the money (box / financing type - the
11/30 SPX +7000C / +8000P rolls) is counted in ``deep_itm``, not listed. A description of who traded what - not a signal.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from trading_intel.positions import tape_sign

MIN_DTE = 31
FAMILY = {"SPX": "SPX", "SPXW": "SPX", "SPXO": "SPX", "SPY": "SPY", "QQQ": "QQQ"}
TOP_PKGS = 12
ITM = 0.03   # a package whose every leg is 3%+ in the money is counted, not listed (box / financing type)
SHAPE = {"vertical": "vertical", "ratio": "ratio", "fly": "butterfly", "condor": "condor", "iron_fly": "iron fly",
         "iron_condor": "iron condor", "iron_inverted": "iron (inverted)", "call+put": "call + put"}


def _k(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def legs_text(legs: dict) -> str:
    """{(k, cp): signed lots} -> '+6000P / -5500P' sorted by strike."""
    return " / ".join(f"{'+' if v > 0 else '-'}{_k(k)}{cp}" for (k, cp), v in sorted(legs.items()))


def build(prints: list[dict], sessions: list[date]) -> dict[str, Any]:
    """prints: dicts with fam, trade_date, expiry, strike, cp, ts, size, price, quote_loc, side, spread_leg,
    is_financing (far-dated only). Returns the far_flow.json body (without asof)."""
    sess_ix = {d: i for i, d in enumerate(sessions)}
    agg: dict = defaultdict(lambda: {"buy": 0, "sell": 0, "unsigned": 0, "buy_prem": 0.0, "sell_prem": 0.0,
                                     "spread": 0, "total": 0, "net": [0] * len(sessions)})
    spreads: dict = defaultdict(list)
    for p in prints:
        if p.get("is_financing"):
            continue
        key = (p["fam"], p["expiry"])
        a = agg[key]
        sz = int(p["size"])
        prem = float(p.get("price") or 0) * sz * 100
        a["total"] += sz
        if p.get("spread_leg"):
            a["spread"] += sz
            spreads[(p["fam"], p["expiry"], p["trade_date"])].append(p)
        s = tape_sign.leg_side(p)
        if s > 0:
            a["buy"] += sz
            a["buy_prem"] += prem
        elif s < 0:
            a["sell"] += sz
            a["sell_prem"] += prem
        else:
            a["unsigned"] += sz
        i = sess_ix.get(p["trade_date"])
        if i is not None:
            a["net"][i] += s * sz
    out: dict[str, Any] = {"sessions": [d.isoformat() for d in sessions], "min_dte": MIN_DTE, "syms": {}}
    last = sessions[-1] if sessions else None
    for (fam, exp), a in sorted(agg.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        s = out["syms"].setdefault(fam, {"exps": [], "pkgs": []})
        s["exps"].append({"e": exp.isoformat(), "dte": (exp - last).days if last else None, "buy": a["buy"],
                          "sell": a["sell"], "unsigned": a["unsigned"], "buy_prem": round(a["buy_prem"]),
                          "sell_prem": round(a["sell_prem"]),
                          "spread_pct": round(100.0 * a["spread"] / a["total"], 1) if a["total"] else None,
                          "net": a["net"]})
    pk: dict = defaultdict(list)
    deep: dict = defaultdict(lambda: {"n": 0, "lots": 0})
    for (fam, exp, d), ps in spreads.items():
        price = {(float(p["strike"]), p["cp"]): float(p.get("price") or 0) for p in ps}
        spots = sorted(float(p["spot"]) for p in ps if p.get("spot"))
        spot = spots[len(spots) // 2] if spots else None
        got, _ = tape_sign.packages(ps)
        for ts, name, legs in got:
            if spot and all((k <= spot * (1 - ITM)) if cp == "C" else (k >= spot * (1 + ITM)) for k, cp in legs):
                deep[fam]["n"] += 1                       # every leg deep ITM: box / financing type, not a view
                deep[fam]["lots"] += int(max(abs(v) for v in legs.values()))
                continue
            lots = max(abs(v) for v in legs.values())
            debit = sum(v * price.get(k, 0.0) for k, v in legs.items()) * 100
            pk[fam].append({"d": d.isoformat(), "t": ts.strftime("%H:%M") if hasattr(ts, "strftime") else "",
                            "e": exp.isoformat(), "shape": SHAPE.get(name, name), "legs": legs_text(legs),
                            "lots": int(lots), "side": "bought" if debit > 0 else "sold" if debit < 0 else "even",
                            "prem": round(abs(debit))})
    for fam, rows in pk.items():
        rows.sort(key=lambda r: (-r["prem"], -r["lots"]))
        out["syms"].setdefault(fam, {"exps": [], "pkgs": []})["pkgs"] = rows[:TOP_PKGS]
    for fam, v in deep.items():
        out["syms"].setdefault(fam, {"exps": [], "pkgs": []})["deep_itm"] = v
    return out
