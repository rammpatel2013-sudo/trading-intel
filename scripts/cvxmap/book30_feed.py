"""30-day dealer book feed for the TEST cockpit (2026-11-25) -> data/book30_live.json.

Mithil 11/24: "0DTE same, Week = true week, All = 30 days pull; every book OI + volume live", width +-300 pts.
The Convex minute pull now carries 26 expiries at +-4.2% (cvx_collect.py), so this needs NO extra vendor call:
cvx_live.py hands it the newest decoded idx pull and it writes, per symbol and per listed expiry up to 31
calendar days out (same-day expiry included), every strike within +-4.2% of price:
    cOI / pOI           start-of-day open interest (the vendor's OI is fixed for the session)
    cV / pV             today's volume so far
    cVb cVs pVb pVs     the vendor's measured buy / sell split of that volume (day-cumulative)
    cIVv / pIVv         the vendor's own IV (decimal; whole-day clock like the live week rows - the page
                        re-expresses it to the real time left, as it does for live Week IV)
Columnar per expiry so the file stays small (~0.5 MB raw, ~0.1 MB gzipped by serve_cvx).

Read ONLY by the test cockpit's "Books 30d" toggle (tg_books.js). The production Map never reads it (MAP rule):
production live.json is unchanged. Fully guarded inside cvx_live.py: a failure here is logged and skipped.
"""
import datetime
import json
import os

STEP = {"SPX": 5.0, "SPY": 1.0, "QQQ": 1.0}
RANGE = 0.042
MAX_DTE = 31


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    return v if v == v and abs(v) != float("inf") else 0.0


def _iv(x):
    v = _num(x.get("volatility"))
    if v > 5:          # percent -> decimal (defensive; the chain endpoint serves decimals)
        v /= 100.0
    return round(v, 5) if 0.005 < v < 5 else 0


def build(dec, today, ts, exp_date, endpoint):
    """dec = cvx_live.decode(rec); exp_date(head) -> 'YYYY-MM-DD'; endpoint(ed, fam) -> expiry time string."""
    out = {"ts": ts, "rule": "b30-v0", "syms": {}}
    for sym, step in STEP.items():
        d = dec.get(sym)
        if not d or not d.get("exps"):
            continue
        spot = _num(d.get("spot"))
        if not spot:
            continue
        n = max(1, int(round(spot * RANGE / step)))
        centre = round(spot / step) * step
        lo, hi = centre - n * step, centre + n * step
        kinds = d.get("kind") or ["PM"] * len(d["exps"])
        groups = []
        for (head, book), kind in zip(d["exps"], kinds):
            if kind not in ("PM", "AM", "unknown"):
                continue                                 # mixed groups are never used (cvx_live rule)
            fam = "AM" if kind == "AM" else "PM"
            try:
                ed = exp_date(head)
                dte = (datetime.date.fromisoformat(ed) - today).days
            except Exception:
                continue
            if dte < 0 or dte > MAX_DTE or (fam == "AM" and dte < 1):
                continue
            g = {"e": ed, "set": fam, "exp_t": endpoint(ed, fam), "dte": dte, "k": [],
                 "cOI": [], "pOI": [], "cV": [], "pV": [], "cVb": [], "cVs": [], "pVb": [], "pVs": [],
                 "cIVv": [], "pIVv": []}
            for k in sorted(book):
                if not (lo <= k <= hi):
                    continue
                c, p = book[k]
                g["k"].append(k)
                g["cOI"].append(_num(c.get("oi")))
                g["pOI"].append(_num(p.get("oi")))
                g["cV"].append(_num(c.get("volm")))
                g["pV"].append(_num(p.get("volm")))
                g["cVb"].append(_num(c.get("volm_buy")))
                g["cVs"].append(_num(c.get("volm_sell")))
                g["pVb"].append(_num(p.get("volm_buy")))
                g["pVs"].append(_num(p.get("volm_sell")))
                g["cIVv"].append(_iv(c))
                g["pIVv"].append(_iv(p))
            if g["k"]:
                groups.append(g)
        out["syms"][sym] = {"spot": spot, "step": step, "lo": lo, "hi": hi, "exps": groups}
    return out


def write(data_dir, obj):
    p = os.path.join(data_dir, "book30_live.json")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(tmp, p)
    return p
