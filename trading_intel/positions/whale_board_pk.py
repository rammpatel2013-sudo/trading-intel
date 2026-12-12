"""whale_board_pk.py - created 2026-12-11. Whales tab: the symbol families and the tape package finder (pure, no DB).

Mithil 12/11 00:12 "Add es spy qqq nq n etf" + "Yes": SPX, SPY, QQQ, NDX (cash NQ) and the ETFs we record. ES / NQ
options are not here (no data). A package = legs of the same expiry, call / put and size printed within PAIR_S seconds
at different strikes; boxes, deep in-the-money financing and synthetics are left out (whale_board.financing / box rule).
"""

from __future__ import annotations

from datetime import date

from trading_intel.positions.players import fingerprint
from trading_intel.positions.whale_board import (
    BIG_LOTS,
    BIG_PREMIUM,
    confidence,
    dear_cheap,
    financing,
    leg_nets,
    package_vote,
    shape_key,
    when_profile,
)

# ------------------------------------------------------------------ symbols (2026-12-11, Mithil "Add es spy qqq nq n etf")
# SPX = position book + tape; SPY / QQQ / NDX / ETFs = tape only (tas_prints from 2026-09-22), repeat players found from
# the tape itself. ES / NQ options: no data (Schwab serves the futures only) - not here. Each family: option roots,
# oi_chain_eod symbol + sources (OI / IV, Convex day buy / sell), smallest print read, "today" and "big position" sizes
# (premium $, then lots for SPX / underlying notional $ = lots x 100 x spot for the rest) - per name, never vs SPX.
_SPX_CHAIN = {"chain": "SPX", "oi_src": ("convex_eod", "convex_eod_set"), "cvx_src": ("cvx_full", "cvx_full_set")}
FAMILIES: dict[str, dict] = {
    "SPX": {"roots": ("SPX", "SPXW"), "group": "SPX", **_SPX_CHAIN, "floor": 100,
            "today": (5_000_000, 1000), "big": (BIG_PREMIUM, BIG_LOTS)},
    "SPY": {"roots": ("SPY",), "group": "SPY", "chain": "SPY", "oi_src": ("convex_am",), "cvx_src": ("cvx_full",),
            "floor": 500, "today": (2_000_000, 5e8), "big": (10_000_000, 2e9), "notional": True},
    "QQQ": {"roots": ("QQQ",), "group": "QQQ", "chain": "QQQ", "oi_src": ("convex_am",), "cvx_src": ("cvx_full",),
            "floor": 500, "today": (2_000_000, 5e8), "big": (10_000_000, 2e9), "notional": True},
    "NDX": {"roots": ("NDX", "NDXP"), "group": "NDX", "chain": None, "oi_src": (), "cvx_src": (),
            "floor": 20, "today": (2_000_000, 5e8), "big": (10_000_000, 2e9), "notional": True},
}
ETFS = ("IWM", "DIA", "SMH", "SOXX", "GLD", "SLV", "GDX", "GDXJ", "TLT", "IEF", "HYG", "LQD", "IBIT", "ETHA", "TQQQ",
        "SQQQ", "SOXL", "UPRO", "SPXL", "TNA", "TSLL", "NVDL", "XLF", "XLE", "XLK", "XLV", "XLI", "XLY", "XLP", "XLU",
        "KRE", "XBI", "XOP", "USO", "UNG", "EEM", "EFA", "EWZ", "EWY", "EWT", "FXI", "KWEB", "ASHR", "ARKK", "IGV",
        "RSP", "VXX", "UVXY", "COPX", "URA")
CHAIN_ETFS = ("IWM", "SMH", "TQQQ")     # ETFs with an end-of-day chain (oi_chain_eod convex_eod) - the rest: tape only
for _r in ETFS:
    FAMILIES[_r] = {"roots": (_r,), "group": "ETF", "chain": _r if _r in CHAIN_ETFS else None,
                    "oi_src": ("convex_eod",), "cvx_src": (),
                    "floor": 300, "today": (1_000_000, 2e8), "big": (5_000_000, 1e9), "notional": True}
ROOT_FAMILY = {r: f for f, c in FAMILIES.items() for r in c["roots"]}


# ------------------------------------------------------------------ packages from the tape (any family)
PAIR_S = 2                  # legs of one package print within 2 s


def _pair(prints: list[dict]) -> list[dict]:
    """Prints (sorted by ts) -> raw packages: same expiry, call/put, size, within PAIR_S s, different strikes = a spread;
    call + put at the same strike and size = a synthetic (financing) -> dropped; a lone print stays a single."""
    used: set[int] = set()
    out: list[dict] = []
    for i, a in enumerate(prints):
        if i in used:
            continue
        mate = None
        for j in range(i + 1, len(prints)):
            b = prints[j]
            if (b["ts"] - a["ts"]).total_seconds() > PAIR_S:
                break
            if j in used or b["expiry"] != a["expiry"] or b["size"] != a["size"]:
                continue
            if b["cp"] != a["cp"] and b["strike"] == a["strike"]:
                mate = -j - 1
                break
            if b["cp"] == a["cp"] and b["strike"] != a["strike"]:
                mate = j
                break
        if mate is not None and mate < 0:
            used.update((i, -mate - 1))
            continue
        used.add(i)
        if mate is None:
            out.append({"a": a, "b": None})
            continue
        used.add(mate)
        out.append({"a": a, "b": prints[mate]})
    return out


def size_of(cfg: dict, lots: float, spot: float | None) -> float:
    """What cfg's second size limit is measured in: lots (SPX) or underlying notional $ (lots x 100 x spot)."""
    return lots * 100 * (spot or 0.0) if cfg.get("notional") else lots


def find_packages(prints: list[dict], d: date, cfg: dict, fam: str = "SPX") -> list[dict]:
    """One family's prints of day d -> its big packages / lines (one row per exact package per day, clips summed).
    Boxes, deep in-the-money financing and synthetics are left out. Size: >= cfg['today'] premium or size_of."""
    min_prem, min_lots = cfg["today"]
    agg: dict[tuple, dict] = {}
    for r in _pair(sorted(prints, key=lambda p: p["ts"])):
        a, b = r["a"], r["b"]
        if b is None:
            if size_of(cfg, a["size"], a.get("spot")) < min_lots and a["size"] * a["price"] * 100 < min_prem:
                continue
            dear, cheap, legd, legc = a["strike"], None, a, None
        else:
            dear, cheap = dear_cheap(a["cp"], a["strike"], b["strike"])
            legd, legc = (a, b) if a["strike"] == dear else (b, a)
        k = (a["expiry"], a["cp"], dear, cheap)
        g = agg.setdefault(k, {"lots": 0.0, "pv": 0.0, "q": 0.0, "t": 0.0, "clips": [], "prints": [],
                               "spot": a.get("spot") or (b or {}).get("spot"), "root": a.get("root")})
        pts = legd["price"] - (legc["price"] if legc else 0.0)
        q = package_vote(leg_nets([legd])[0], leg_nets([legc])[0] if legc else None, legc is None)
        t = package_vote(leg_nets([legd])[1], leg_nets([legc])[1] if legc else None, legc is None)
        g["lots"] += a["size"]
        g["pv"] += pts * a["size"]
        g["q"] += q * a["size"]
        g["t"] += t * a["size"]
        g["clips"].append({"t": a["ts"].strftime("%H:%M:%S"), "lots": a["size"], "pts": round(pts, 2)})
        g["prints"].append({"ts": a["ts"], "size": a["size"]})
    boxed = set()
    for (e, cp, dear, cheap), g in agg.items():
        if cp == "P" and cheap is not None:
            c = agg.get((e, "C", cheap, dear))
            if c and abs(c["lots"] - g["lots"]) <= 0.05 * max(c["lots"], g["lots"]):
                boxed.update({(e, "P", dear, cheap), (e, "C", cheap, dear)})
    out = []
    for (e, cp, dear, cheap), g in agg.items():
        if (e, cp, dear, cheap) in boxed:
            continue
        spot = g["spot"] or 0.0
        otm = (dear / spot - 1) * 100 if spot else None
        if financing(cp, otm, dear, cheap):
            continue
        prem = g["pv"] * 100
        if size_of(cfg, g["lots"], spot) < min_lots and prem < min_prem:
            continue
        votes = {"quote": (g["q"] > 0) - (g["q"] < 0), "tape": (g["t"] > 0) - (g["t"] < 0)}
        dte = (e - d).days
        st = "single" if cheap is None else "vertical"
        ev = {"cp": cp, "structure": st, "side": 0, "dte": dte, "otm": otm,
              "width": None if cheap is None else abs(dear - cheap)}
        out.append({"date": d.isoformat(), "fam": fam, "root": g["root"], "expiry": e.isoformat(), "cp": cp,
                    "dear": dear, "cheap": cheap, "strike": dear, "strike2": cheap, "structure": st,
                    "otm_pct": None if otm is None else round(otm, 2), "lots": g["lots"],
                    "avg_pts": round(g["pv"] / g["lots"], 2) if g["lots"] else None, "premium_usd": round(prem),
                    "votes": votes, "conf": confidence(votes), "dte": dte, "spot": spot or None,
                    "shape": "auto-" + fingerprint(ev), "clips": g["clips"][-12:], "n_clips": len(g["clips"]),
                    "when": when_profile(g["prints"])})
    out.sort(key=lambda r: -r["premium_usd"])
    return out


def player_key(fam: str, x: dict) -> str:
    """Repeat-player key: SPX keeps the book's key; every other family is prefixed so SPY never merges with SPX."""
    k = shape_key(x)
    return k if fam == "SPX" else f"{fam}:{k}"
