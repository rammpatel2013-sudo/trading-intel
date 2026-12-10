"""vix_zones (2026-12-10): graded, dated VIX demand / supply zones for the VIX map page (vixmap.html).

Mithil 12/10 "i want ourvix to looks like this" (vendor VIX map: "A Demand 20.50-20.70 · 300K <- Aug 11",
13 zones, A / B / C grades, the date each zone formed, "zones from Jul 13 · 109 sessions").

INPUT   every stored vixmap_YYYYMMDD.json before today that carries "tp" (vix_map.py: each minute's VIX option
        contracts placed at the VIX price they traded, 0.05 bins) and "rng" (that day's VIX low / high) - or "tpf",
        the same at the front-future price, with that day's front-future range from px (the page's default price).
        The VIX index has no volume of its own; option contracts traded while VIX sat at a price stand in for it.
ZONES   all days summed by price. Up to ZONE_N (30) zones, strongest first: each starts at the busiest price not yet
        used, grows one bin at a time toward the busier neighbour while that bin holds >= ZONE_EDGE of the peak,
        at most ZONE_MAX_W wide; a peak closer than ZONE_GAP to a kept zone is skipped.
DATE    "day" = the session that put the most contracts inside the zone (when it formed).
GRADE   "touches" = later stored sessions whose VIX range went into the zone. A = 0-1 (fresh, price has barely
        come back), B = 2-4, C = 5 or more (worn: visited many times). The page adds today's range.
KIND    left to the page: above the current VIX = Supply, below = Demand (the vendor's rule). "buy_pct" (share of
        the signed contracts that were bought) is kept for the hover card.
Display only; nothing here is a signal.
"""
from __future__ import annotations

import json
import os

BIN = 0.05
ZONE_N = 30            # the page shows the ones in view (up to 13, like the vendor)
ZONE_EDGE = 0.5
ZONE_MAX_W = 0.20
ZONE_GAP = 0.20
MAX_DAYS = 250
GRADE_A = 1          # touches <= 1 -> A
GRADE_B = 4          # touches <= 4 -> B, else C


def _key(y: float) -> float:
    return round(round(y / BIN) * BIN, 2)


def grade(touches: int) -> str:
    return "A" if touches <= GRADE_A else ("B" if touches <= GRADE_B else "C")


def zones2(days: list[dict]) -> dict:
    """days = [{"day", "tp": {"lv", "n", "b", "s"}, "rng": [lo, hi]}], OLDEST first -> {"days", "from", "to", "bin",
    "zones": [{"lo", "hi", "poc", "n", "buy_pct", "day", "touches", "grade"}]} (strongest first). Pure."""
    tot: dict[float, list[float]] = {}
    per: dict[float, dict[str, float]] = {}
    for d in days:
        tp = d.get("tp") or {}
        lv, n = tp.get("lv") or [], tp.get("n") or []
        b, s = tp.get("b") or [0] * len(lv), tp.get("s") or [0] * len(lv)
        for i, y in enumerate(lv):
            k = _key(y)
            a = tot.setdefault(k, [0.0, 0.0, 0.0])
            a[0] += n[i] or 0
            a[1] += b[i] or 0
            a[2] += s[i] or 0
            pd = per.setdefault(k, {})
            pd[d["day"]] = pd.get(d["day"], 0.0) + (n[i] or 0)
    out: dict = {"days": len(days), "from": days[0]["day"] if days else None,
                 "to": days[-1]["day"] if days else None, "bin": BIN, "zones": []}
    if not tot:
        return out
    used: list[tuple[float, float]] = []
    for y in sorted(tot, key=lambda q: (-tot[q][0], q)):
        peak = tot[y][0]
        if not peak > 0 or len(out["zones"]) >= ZONE_N:
            break
        if any(lo - ZONE_GAP <= y <= hi + ZONE_GAP for lo, hi in used):
            continue
        lo = hi = y
        while hi - lo + 2 * BIN <= ZONE_MAX_W + 1e-9:
            cand = []
            yl, yh = _key(lo - BIN), _key(hi + BIN)
            if yl in tot and not any(a - 1e-9 <= yl <= b + 1e-9 for a, b in used):
                cand.append((tot[yl][0], yl, "lo"))
            if yh in tot and not any(a - 1e-9 <= yh <= b + 1e-9 for a, b in used):
                cand.append((tot[yh][0], yh, "hi"))
            cand = [c for c in cand if c[0] >= ZONE_EDGE * peak]
            if not cand:
                break
            _, yy, side = max(cand)
            if side == "lo":
                lo = yy
            else:
                hi = yy
        n = b = s = 0.0
        byday: dict[str, float] = {}
        q = lo
        while q <= hi + 1e-9:
            a = tot.get(_key(q))
            if a:
                n, b, s = n + a[0], b + a[1], s + a[2]
                for dd, v in per.get(_key(q), {}).items():
                    byday[dd] = byday.get(dd, 0.0) + v
            q = _key(q + BIN)
        used.append((lo, hi))
        zlo, zhi = round(lo - BIN / 2, 3), round(hi + BIN / 2, 3)
        born = max(sorted(byday), key=lambda dd: byday[dd]) if byday else None
        touches = 0
        if born is not None:
            for d in days:
                r = d.get("rng")
                if d["day"] > born and r and r[0] <= zhi and r[1] >= zlo:
                    touches += 1
        out["zones"].append({"lo": zlo, "hi": zhi, "poc": y, "n": round(n),
                             "buy_pct": round(100 * b / (b + s)) if b + s else None,
                             "day": born, "touches": touches, "grade": grade(touches)})
    return out


def zones2_from_dir(data_dir: str, ymd: str, max_days: int = MAX_DAYS, key: str = "tp") -> dict:
    """zones2() over the stored vixmap_YYYYMMDD.json files BEFORE ymd that carry `key` (newest max_days).
    key "tp" = volume at the VIX index price, "tpf" = at the front-future price (its own day range from px)."""
    try:
        names = sorted(f for f in os.listdir(data_dir)
                       if f.startswith("vixmap_") and f.endswith(".json") and f[7:15].isdigit() and f[7:15] < ymd)
    except OSError:
        names = []
    days: list[dict] = []
    for f in reversed(names):
        if len(days) >= max_days:
            break
        try:
            with open(os.path.join(data_dir, f), encoding="utf-8") as fh:
                j = json.load(fh)
        except (OSError, ValueError):
            continue
        if j.get(key) and j.get("rng"):
            rng = j["rng"]
            if key == "tpf":
                fw = [p[2] for p in j.get("px") or [] if len(p) > 2 and p[2]]
                if not fw:
                    continue
                rng = [min(fw), max(fw)]
            days.append({"day": j.get("day") or f[7:15], "tp": j[key], "rng": rng})
    return zones2(days[::-1])
