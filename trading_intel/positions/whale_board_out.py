"""whale_board_out.py - created 2026-12-11 (split from whale_board_data.py). Builds data/whale_board.json for the cockpit
Whales tab from the day's history cache + today's live packages, every family (SPX book + SPY / QQQ / NDX / ETF tape).

Each item carries ``fam`` (SPX, SPY, QQQ, NDX or the ETF's root) and ``group`` (SPX, SPY, QQQ, NDX, ETF) - the page's
symbol row filters on group. Pure (no DB, no files). Display only.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from trading_intel.positions import whale_board as W
from trading_intel.positions import whale_board_pk as P
from trading_intel.timeutils import eastern_now

CADS = ("daily", "weekly", "monthly", "quarterly", "one-off")
ONE_OFF_PER_GROUP = 25      # biggest one-off shapes kept per group (SPX, SPY, QQQ, NDX, ETF); repeat players all kept
RECENT = 5                  # latest sightings shown per player


def _c(conf: dict) -> dict:
    """Confidence as the page needs it (keeps the JSON small)."""
    return {"side": conf.get("side", 0), "label": conf.get("label", "Unknown")}
WHALES_MAX = 60


def _group(fam: str) -> str:
    return (P.FAMILIES.get(fam) or {}).get("group", "ETF")


def _sightings(hist: dict) -> list[dict]:
    """SPX book sightings + every family's tape rows, one list, each with fam / group / date_d."""
    out = []
    for x in hist.get("sightings") or []:
        if not x.get("financing"):
            out.append({**x, "fam": "SPX", "group": "SPX", "root": "SPX", "date_d": date.fromisoformat(x["date"])})
    for rows in (hist.get("tape") or {}).values():
        for x in rows:
            out.append({**x, "player_slug": x.get("shape"), "group": _group(x["fam"]),
                        "date_d": date.fromisoformat(x["date"])})
    return out


def _is_line(x: dict) -> bool:
    if x["fam"] == "SPX":
        return "votes" in x and ((x.get("premium_usd") or 0) >= W.BIG_PREMIUM or (x.get("lots") or 0) >= W.BIG_LOTS)
    return bool(x.get("big"))


def _player(key: str, xs: list[dict], sess: list[date], names: dict) -> dict:
    cad = W.cadence([x["date_d"] for x in xs], sess)
    recent = sorted(xs, key=lambda z: z["date"], reverse=True)[:RECENT]
    sample = recent[0]
    slug = sample.get("player_slug") or ""
    tw: dict[str, float] = defaultdict(float)
    for x in xs:
        for b, v in ((x.get("when") or {}).get("share") or {}).items():
            tw[b] += v * float(x.get("lots") or 0)
    tot = sum(tw.values())
    name = names.get(slug) if sample["fam"] == "SPX" else None
    if not name:
        name = (None if slug.startswith("auto-") or sample["fam"] != "SPX" else slug) or W.describe(key, sample)
        if sample["fam"] != "SPX":
            name = f"{sample.get('root') or sample['fam']} {name}"
    return {
        "when": None if not tot else W.when_label({b: v / tot for b, v in tw.items()}),
        "key": key, "fam": sample["fam"], "group": sample["group"], "name": name, "named": bool(names.get(slug)),
        "cadence": cad, "n": len(xs), "last": recent[0]["date"],
        "premium_m": round(sum((x.get("premium_usd") or 0) for x in xs) / 1e6, 1),
        "lots": round(sum((x.get("lots") or 0) for x in xs)),
        "recent": [{"date": x["date"], "structure": x.get("structure"), "cp": x.get("cp"), "expiry": x.get("expiry"),
                    "dear": x.get("dear"), "cheap": x.get("cheap"), "lots": x.get("lots"),
                    "premium_m": None if not x.get("premium_usd") else round(x["premium_usd"] / 1e6, 1),
                    "votes": x.get("votes") or {"book": x.get("side") or 0},
                    "conf": _c(x.get("conf") or W.confidence(x.get("votes") or {"book": x.get("side") or 0})),
                    "oi": x.get("oi")} for x in recent]}


def _cards(lines: list[dict], hist: dict, spots: dict, today: date) -> list[dict]:
    now = {**{f"SPX|{k}": v for k, v in (hist.get("now") or {}).items()}, **(hist.get("now_x") or {})}
    ivs_by: dict[tuple, dict] = {}
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for x in sorted(lines, key=lambda z: z["date"]):
        exp = date.fromisoformat(x["expiry"])
        if exp < today:
            continue
        k = (x["fam"], x["cp"], exp, x["dear"], x["cheap"])
        ivs_by.setdefault(k, {}).update({float(a): v for a, v in (x.get("ivs") or {}).items() if a and v})
        groups[k].append({"date": x["date"], "cp": x["cp"], "expiry": exp, "dear": x["dear"], "cheap": x["cheap"],
                          "lots": float(x.get("lots") or 0), "side": x["conf"]["side"], "conf": x["conf"],
                          "votes": x["votes"], "cost_pts": x.get("cost_pts"), "action": x.get("action"),
                          "oi": x.get("oi"), "root": x.get("root"),
                          "premium_m": None if not x.get("premium_usd") else round(x["premium_usd"] / 1e6, 1)})
    out = []
    for (fam, cp, exp, dear, cheap), ls in groups.items():
        spot = spots.get(fam)
        legs = [k for k in (dear, cheap) if k is not None]
        nw = {k: now.get(f"{fam}|{exp.isoformat()}|{cp}|{k:g}") or {} for k in legs}
        ivs = {**ivs_by.get((fam, cp, exp, dear, cheap), {}), **{k: v["iv"] for k, v in nw.items() if v.get("iv")}}
        card = W.whale_card(ls, spot, today, ivs, {k: v.get("oi") for k, v in nw.items()})
        card["lines"] = [{**{k: v for k, v in ln.items() if k not in ("expiry", "cp", "dear", "cheap")},
                          "conf": _c(ln["conf"])} for ln in ls]
        card["fam"], card["group"], card["root"], card["spot"] = fam, _group(fam), ls[-1].get("root") or fam, spot
        card["premium_m"] = round(sum(ln["premium_m"] or 0 for ln in ls), 1)
        card["shape"] = W.describe("", {"cp": cp, "structure": "single" if cheap is None else "vertical",
                                        "dte": (exp - today).days, "otm_pct": None if not spot else (dear / spot - 1) * 100,
                                        "strike": dear, "strike2": cheap})
        out.append(card)
    out.sort(key=lambda c: -c["premium_m"])
    return out[:WHALES_MAX]


def assemble(hist: dict, today_pk: list[dict], spot: float | None, today: date, spots: dict | None = None) -> dict:
    sess = [date.fromisoformat(x) for x in hist["sessions"]]
    names = hist.get("names") or {}
    spots = {**(hist.get("spots") or {}), **(spots or {})}
    if spot:
        spots["SPX"] = spot
    players: dict[str, list[dict]] = defaultdict(list)
    lines = []
    for x in _sightings(hist):
        if x["fam"] == "SPX":
            players[W.shape_key(x)].append(x)
            if "votes" in x:
                x["conf"] = W.confidence(x["votes"])
        else:
            players[P.player_key(x["fam"], {"player_slug": x["shape"]})].append(x)
        if _is_line(x):
            lines.append(x)
    out_players = [_player(k, xs, sess, names) for k, xs in players.items()]
    out_players.sort(key=lambda p: (-p["n"], -p["premium_m"]))
    kept, n_one = [], defaultdict(int)
    for p in sorted(out_players, key=lambda p: (p["cadence"]["label"] != "one-off", -p["premium_m"])):
        if p["cadence"]["label"] == "one-off":
            n_one[p["group"]] += 1
            if n_one[p["group"]] > ONE_OFF_PER_GROUP:
                continue
        kept.append(p)
    kept.sort(key=lambda p: (-p["n"], -p["premium_m"]))
    by_shape = {p["key"]: p for p in kept}
    for t in today_pk:
        t.setdefault("fam", "SPX")
        t["group"] = _group(t["fam"])
        p = by_shape.get(P.player_key(t["fam"], {"player_slug": t["shape"]}))
        t["player"] = p["name"] if p else None
        t["player_cadence"] = p["cadence"]["label"] if p else None
        t["conf"] = _c(t["conf"])
        cfg = P.FAMILIES.get(t["fam"]) or {}
        t["checks"] = "cvx" if cfg.get("cvx_src") else "oi" if cfg.get("chain") else None
        for k in ("strike", "strike2", "shape"):
            t.pop(k, None)
    whales = _cards(lines, hist, spots, today)
    counts_by: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    for p in kept:
        counts_by[p["group"]][p["cadence"]["label"]] += 1
    for t in today_pk:
        counts_by[t["group"]]["today"] += 1
    for c in whales:
        counts_by[c["group"]]["whales"] += 1
    tape_days = sorted(k for k, v in (hist.get("tape") or {}).items() if v)
    return {"asof": eastern_now().strftime("%Y-%m-%d %H:%M"), "date": today.isoformat(), "spot": spots.get("SPX"),
            "spots": {k: v for k, v in spots.items() if k in ("SPX", "SPY", "QQQ", "NDX")},
            "today": today_pk, "whales": whales, "players": kept,
            "counts": {c: sum(1 for p in kept if p["cadence"]["label"] == c) for c in CADS},
            "counts_by": {g: dict(v) for g, v in counts_by.items()},
            "history_from": min((x["date"] for x in hist.get("sightings") or []), default=None),
            "tape_from": tape_days[0] if tape_days else None}
