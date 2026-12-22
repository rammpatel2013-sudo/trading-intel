"""charm_score.py - created 2026-12-21 (Mithil: "Score and publish on discord ... test channel").

TEST ONLY. Every night: did 0DTE charm at price call the way SPX went from 12:00 / 1:00 / 2:00 PM to 3:45 PM?
Five frozen versions of the SPX dealer book (rules cs-v1, fixed 2026-12-21, do not change them while the test runs):
  map_oi   the Map on OI: open interest, dealers long every call, short every put
  map_vol  the Map on OI + vol: the same plus today's volume, same guess
  measured last night's signed position book (pos_strikes_*.json): dealers = minus customers
  closing  measured, and today's trades AGAINST a held position shrink it, never past zero (Mithil 12/21 21:31)
  ledger   the older signed ledger (ledger_YYYYMMDD.json, as it stood that morning)
"Always down" is shown beside them. Charm + = time passing makes dealers buy, so the call is up.

Inputs (all on the NAS, no vendor call): data/flow_*.ndjson, data/test/pos_strikes_*.json, data/ledger_*.json.
Output: data/test/scores/charm_score.json (one entry per day, never rewritten) + one card to the "test" channel.
Days up to 2026-12-21 are the look-back that suggested the idea; only days after it count. 20 new days, then a verdict:
WIN = right on 60%+ of its readings and on 14+ of 20 days. The post stops after the verdict.

    python scripts/cvxmap/charm_score.py                 score what is new, post
    python scripts/cvxmap/charm_score.py --no-post       score only
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
DATA = HERE / "data"
RULES = "cs-v1"
LOOK_BACK_END = "2026-12-21"
READ_AT = (720, 780, 840)            # 12:00, 1:00, 2:00 PM
END = 945                            # 3:45 PM
CLOSE = 960
NEED = 20
WIN_HIT, WIN_DAYS = 60, 14
NAMES = {"map_oi": "Map now, OI", "map_vol": "Map now, OI + vol", "measured": "Measured sides",
         "closing": "Closing method", "ledger": "Older signed ledger"}
FIELDS = ("cv", "pv", "cvb", "cvs", "pvb", "pvs")


# ---------------------------------------------------------------- maths (house definitions, r = 0 and F = price like the Map)
def charm_unit(s: float, k: float, iv: float, ty: float) -> float:
    """Dealer hedge flow per 5 minutes for ONE long contract, from the house charm; + = dealers buy."""
    from trading_intel.greeks import defs as D

    return -float(D.charm_per_unit(D.greeks(s, k, ty, iv, s, 0.0, "C")["charm"]))


def iv_curve(pts: list[tuple[float, float]], cap: float = 0.001, top: float = 1.5):  # noqa: ANN201
    """IV by strike: straight lines between strikes. Outside them it keeps rising at most 0.1 vol points per point and
    never past 1.5x the last strike's IV: a steeper line made strikes 200+ points away count, which is not real."""
    n = len(pts)
    lo = max(0.0, min(cap, (pts[0][1] - pts[5][1]) / (pts[5][0] - pts[0][0])))
    hi = max(0.0, min(cap, (pts[n - 1][1] - pts[n - 6][1]) / (pts[n - 1][0] - pts[n - 6][0])))

    def f(k: float) -> float:
        if k <= pts[0][0]:
            return min(pts[0][1] * top, pts[0][1] + (pts[0][0] - k) * lo)
        if k >= pts[-1][0]:
            return min(pts[-1][1] * top, pts[-1][1] + (k - pts[-1][0]) * hi)
        j = 0
        while pts[j + 1][0] < k:
            j += 1
        u = (k - pts[j][0]) / (pts[j + 1][0] - pts[j][0])
        return pts[j][1] * (1 - u) + pts[j + 1][1] * u
    return f


def after_closing(held: float, net: float) -> float:
    """Customers' position after today's net trades, reading only the opposing ones, as closing (never past zero)."""
    if held * net >= 0:
        return held
    return 0.0 if abs(net) >= abs(held) else held + net


def positions(book: dict, vol: dict, led: dict | None) -> dict[str, dict[float, float]]:
    """Dealer contracts by strike for each version. book[k] = {"C": (oi, customers), "P": ...}, vol[k] = today so far."""
    out: dict[str, dict[float, float]] = {n: {} for n in NAMES if n != "ledger" or led}
    for k in set(book) | set(vol):
        b, v = book.get(k, {}), vol.get(k, {})
        (co, cc), (po, pc) = b.get("C", (0, 0)), b.get("P", (0, 0))
        g = lambda f, v=v: v.get(f, 0)  # noqa: E731
        out["map_oi"][k] = co - po
        out["map_vol"][k] = co - po + g("cv") - g("pv")
        out["measured"][k] = -(cc + pc)
        out["closing"][k] = -(after_closing(cc, g("cvb") - g("cvs")) + after_closing(pc, g("pvb") - g("pvs")))
        if led:
            out["ledger"][k] = -led.get(k, 0)
    return out


def charm_at(pos: dict[float, float], s: float, iv, minute: int) -> float:  # noqa: ANN001
    ty = max(CLOSE - minute, 1) / 525600
    return sum(p * charm_unit(s, k, iv(k), ty) for k, p in pos.items() if p)


# ---------------------------------------------------------------- one day
def _min(t: str) -> int:
    return int(t[:2]) * 60 + int(t[3:5])


def read_minutes(path: Path) -> tuple[list[tuple[int, float]], dict[int, dict]]:
    """SPX price by minute, and at each reading time: price, IV by strike, today's volume so far (a strike that left
    the window, or a vendor zero, keeps its last value)."""
    px: list[tuple[int, float]] = []
    vol: dict[float, dict[str, float]] = {}
    got: dict[int, dict] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if '"SPX"' not in line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("s") != "SPX" or not o.get("x"):
                continue
            m = _min(o["t"])
            if not 570 <= m <= CLOSE:
                continue
            px.append((m, float(o["x"])))
            for q, k in enumerate(o["k"]):
                v = vol.setdefault(float(k), dict.fromkeys(FIELDS, 0.0))
                for f in FIELDS:
                    a = o.get(f)
                    z = a[q] if a and q < len(a) else None
                    if z and z > v[f]:
                        v[f] = float(z)
            for w in READ_AT:
                if w <= m <= w + 4 and w not in got:
                    s, iv = float(o["x"]), []
                    for q, k in enumerate(o["k"]):
                        a, b = (o["ci"][q], o["pi"][q]) if k >= s else (o["pi"][q], o["ci"][q])
                        if (a or 0) > 0 or (b or 0) > 0:
                            iv.append((float(k), float(a if (a or 0) > 0 else b)))
                    if len(iv) >= 8:
                        got[w] = {"m": m, "x": s, "iv": iv, "vol": {k: dict(v) for k, v in vol.items()}}
    return px, got


def book_for(day: str, folder: Path) -> tuple[dict | None, str]:
    """Last night's signed book for the contracts expiring ``day``; only the session right before it counts."""
    from trading_intel.timeutils import is_trading_session

    prev = dt.date.fromisoformat(day) - dt.timedelta(days=1)
    while not is_trading_session(prev):
        prev -= dt.timedelta(days=1)
    p = folder / f"pos_strikes_{prev:%Y%m%d}.json"
    if not p.is_file():
        return None, f"no position book from {prev:%b} {prev.day}"
    f = json.loads(p.read_text(encoding="utf-8"))
    want = {i for i, e in enumerate(f["expiries"]) if e["e"] == day and e.get("root") != "SPX"}
    out: dict[float, dict] = {}
    for r in f["rows"]:
        if r[0] in want:
            out.setdefault(float(r[1]), {})["C" if r[2] else "P"] = (float(r[3]), float(r[4]))
    return (out, "") if out else (None, "the position book has no contracts for that day")


def ledger_for(day: str, data: Path) -> dict[float, float] | None:
    p = data / f"ledger_{day.replace('-', '')}.json"
    if not p.is_file():
        return None
    out: dict[float, float] = {}
    for r in json.loads(p.read_text(encoding="utf-8")).get("rows") or []:
        if r.get("exp") == day:
            out[float(r["k"])] = out.get(float(r["k"]), 0.0) + float(r.get("raw") or 0)
    return out or None


def score_day(day: str, data: Path = DATA) -> dict:
    """{"day", "reads": [{"t", "x", "y", "charm": {version: value}}]} or {"day", "skip": why}."""
    from trading_intel.timeutils import session_close_min

    if session_close_min(dt.date.fromisoformat(day)) < CLOSE:
        return {"day": day, "skip": "half day"}
    flow = data / f"flow_{day.replace('-', '')}.ndjson"
    if not flow.is_file():
        return {"day": day, "skip": "no minute file"}
    book, why = book_for(day, data / "test")
    if not book:
        return {"day": day, "skip": why}
    px, got = read_minutes(flow)
    late = [x for m, x in px if END - 5 <= m <= END]
    if not late or len(got) < len(READ_AT):
        return {"day": day, "skip": "minutes missing between noon and 3:45"}
    led, reads = ledger_for(day, data), []
    for w in READ_AT:
        g = got[w]
        iv = iv_curve(g["iv"])
        reads.append({"t": w, "x": round(g["x"], 2), "y": round(late[-1], 2),
                      "charm": {n: round(charm_at(p, g["x"], iv, g["m"]), 2) for n, p in positions(book, g["vol"], led).items()}})
    return {"day": day, "reads": reads}


# ---------------------------------------------------------------- the score
def right(charm: float, r: dict) -> bool:
    return (charm >= 0) == (r["y"] > r["x"]) if r["y"] != r["x"] else False


def tally(days: list[dict]) -> dict[str, dict]:
    """Per version: readings, right, days, days with most readings right, how often it said up."""
    out = {}
    for n in [*NAMES, "down"]:
        t = {"n": 0, "ok": 0, "days": 0, "good": 0, "up": 0}
        for d in days:
            rs = [r for r in d.get("reads", []) if n == "down" or n in r["charm"]]
            if not rs:
                continue
            c = [(-1.0 if n == "down" else r["charm"][n]) for r in rs]
            ok = [right(v, r) for v, r in zip(c, rs, strict=True)]
            t["n"] += len(ok)
            t["ok"] += sum(ok)
            t["days"] += 1
            t["good"] += sum(ok) * 2 > len(ok)
            t["up"] += sum(v >= 0 for v in c)
        t["hit"] = round(100 * t["ok"] / t["n"]) if t["n"] else None
        out[n] = t
    return out


def verdict(new: dict[str, dict]) -> list[str]:
    """Versions that pass on their first 20 new days."""
    return [n for n in ("measured", "closing", "ledger")
            if new[n]["days"] >= NEED and new[n]["hit"] >= WIN_HIT and new[n]["good"] >= WIN_DAYS]


def split(store: dict) -> tuple[list[dict], list[dict]]:
    ds = [store["days"][d] for d in sorted(store["days"]) if "reads" in store["days"][d]]
    old = [d for d in ds if d["day"] <= LOOK_BACK_END]
    return old, [d for d in ds if d["day"] > LOOK_BACK_END][:NEED]


def update(data: Path = DATA, today: str | None = None) -> dict:
    """Score every session not scored yet. A scored day is never rewritten; a skipped one is tried again for a week."""
    from trading_intel.timeutils import eastern_now, is_trading_session

    today = today or eastern_now().date().isoformat()
    path = data / "test" / "scores" / "charm_score.json"
    store = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"rules": RULES, "days": {}}
    if store.get("rules") != RULES:
        raise SystemExit(f"charm_score.json was made with rules {store.get('rules')}, not {RULES}")
    d, end = dt.date(2026, 11, 30), dt.date.fromisoformat(today)
    while d <= end:
        iso = d.isoformat()
        have = store["days"].get(iso)
        if is_trading_session(d) and (have is None or ("skip" in have and (end - d).days <= 7)):
            store["days"][iso] = score_day(iso, data)
        d += dt.timedelta(days=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    return store


# ---------------------------------------------------------------- the card
def headline(new: dict, n_new: int, wins: list[str]) -> str:
    if n_new >= NEED:
        return f"Passed: [{' and '.join(NAMES[w] for w in wins)}]" if wins else "{None passed}, keep the Map as it is"
    if not n_new:
        return "The count starts with the next session"
    best = max(("measured", "closing", "ledger"), key=lambda n: (new[n]["hit"] or 0, new[n]["n"]))
    return f"Day {n_new} of {NEED}: [{NAMES[best]}] leads, too early to trust" if new[best]["hit"] is not None else f"Day {n_new} of {NEED}"


def page(store: dict, day: str) -> str:
    from trading_intel.report_pages import fear_kit as k

    old, new = split(store)
    to, tn, wins = tally(old), tally(new), []
    if len(new) >= NEED:
        wins = verdict(tn)
    order = [*NAMES, "down"]
    label = {**NAMES, "down": "Always say down"}
    row, x0, x1 = 60, 366, k.W - 176
    xx = lambda v: x0 + (x1 - x0) * v / 100  # noqa: E731
    b = ""
    for i, n in enumerate(order):
        y = i * row + 8
        b += k.txt(0, y + 34, label[n], 29, k.INK, 700)
        b += k.rect(x0, y + 4, x1 - x0, 38, k.HEAD, 4)
        t, o = tn[n], to[n]
        if t["hit"] is not None:
            b += k.rect(x0, y + 4, xx(t["hit"]) - x0, 38, k.CALM if t["hit"] > 50 else k.HOT, 4)
        if o["hit"] is not None:
            b += k.seg(xx(o["hit"]), y, xx(o["hit"]), y + 46, k.INK, 5)
        b += k.txt(k.W, y + 34, f"{t['hit']}% · {t['ok']}/{t['n']}" if t["n"] else "no days yet", 27, k.INK, 800, "end")
    h = len(order) * row + 34
    b += k.seg(xx(50), 0, xx(50), h - 34, k.GOLD, 3, True) + k.txt(xx(50), h - 6, "50% = coin flip", 24, k.GOLD, 700, "middle")
    bars = k.svg(k.W, h, b, "How often each version was right on the new days")
    d = store["days"].get(day, {})
    st = "font-size: 27px; line-height: 1; padding: 10px 0; text-align: center; font-weight: 700"
    if "reads" in d:
        t12 = {720: "12:00", 780: "1:00", 840: "2:00"}
        g = f'<div style="{st}; text-align: left; color: {k.MUT}">SPX to 3:45</div>' + "".join(
            f'<div style="{st}; color: {k.MUT}">{t12[r["t"]]} {r["y"] - r["x"]:+.0f}</div>' for r in d["reads"])
        for n in NAMES:
            g += f'<div style="{st}; text-align: left; color: {k.INK}">{NAMES[n]}</div>'
            for r in d["reads"]:
                v = r["charm"].get(n)
                ok = v is not None and right(v, r)
                g += (f'<div style="{st}; color: {k.CALM if ok else k.HOT}; background: {k.SKY if ok else k.ROSE}">'
                      f'{"no data" if v is None else ("up" if v >= 0 else "down") + (" ✓" if ok else " ✗")}</div>')
        today = k.h2("Today", "what each version said, and was it right") + (
            f'<div style="display: grid; grid-template-columns: 330px repeat(3, minmax(0, 1fr)); gap: 8px">{g}</div>')
    else:
        today = k.h2("Today", "not counted") + k.para(f"{d.get('skip', 'no data').capitalize()}.")
    if len(new) >= NEED:
        so = "Use it for the afternoon lean, on the test cockpit first." if wins else "Do not use 0DTE charm for direction."
    else:
        so = f"Test only. Do not trade on it before day {NEED}. To pass: right {WIN_HIT}%+ of the time and on {WIN_DAYS}+ of {NEED} days."
    x = dt.date.fromisoformat(day)
    body = (k.h1(headline(tn, len(new), wins)) + k.para("Charm = the way time passing pushes dealers. Did it call where SPX went by 3:45 PM?")
            + k.h2("Right how often", "bar = new days, white mark = the first look-back") + bars + today + k.take("So what:", so))
    return k.card("Charm test", f"SPX 0DTE · {x:%A} {x:%b} {x.day} · test only", body,
                  f"Rules {RULES}, frozen Dec 21. Look-back: {len(old)} days to Dec 21. 3 readings a day.", 1, 1, 18)


def words(store: dict, day: str) -> str:
    old, new = split(store)
    t = tally(new)
    d = store["days"].get(day, {})
    if "reads" not in d:
        return f"**Charm test** · not counted today: {d.get('skip', 'no data')}. {len(new)} of {NEED} new days so far."
    r = d["reads"][0]
    said = [NAMES[n] for n in ("measured", "closing", "ledger") if n in r["charm"] and right(r["charm"][n], r)]
    out = [f"**Charm test, day {len(new)} of {NEED}**" if day > LOOK_BACK_END else "**Charm test, look-back day**",
           f"From noon to 3:45 PM SPX moved {r['y'] - r['x']:+.0f} points. Right at noon: {', '.join(said) or 'none of the three signed versions'}."]
    if len(new) >= NEED:
        w = verdict(t)
        out.append(f"**Verdict:** {' and '.join(NAMES[n] for n in w)} passed." if w else "**Verdict:** none passed. 0DTE charm stays off for direction.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    from trading_intel.timeutils import eastern_now

    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--date", help="YYYYMMDD, default today")
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--no-post", action="store_true")
    a = ap.parse_args(argv)
    day = dt.datetime.strptime(a.date, "%Y%m%d").date().isoformat() if a.date else eastern_now().date().isoformat()  # noqa: DTZ007
    data = Path(a.data)
    before = data / "test" / "scores" / "charm_score.json"
    done = before.is_file() and len(split(json.loads(before.read_text(encoding="utf-8")))[1]) >= NEED
    store = update(data, day)
    old, new = split(store)
    for name, t in (("look-back", tally(old)), ("new", tally(new))):
        print(f"charm_score {name}: " + " | ".join(f"{n} {v['ok']}/{v['n']} ({v['hit']}%) up {v['up']} days {v['good']}/{v['days']}" for n, v in t.items()))
    print("charm_score skipped: " + (", ".join(f"{d} {v['skip']}" for d, v in sorted(store["days"].items()) if "skip" in v) or "none"))
    if a.no_post or day not in store["days"]:
        return 0
    if done:
        print("charm_score: the 20-day test is over, nothing posted")
        return 0
    from trading_intel.posts import deliver
    from trading_intel.report_pages import fear_kit as k

    pngs, notes = k.shoot([(f"charm_test_{day.replace('-', '')}", page(store, day))], HERE.parents[1] / "reports" / "charm_test")
    for n in notes:
        print("charm_score", n)
    ok = deliver.send("charm_score", words(store, day), pngs)
    print("charm_score post", "sent" if ok else "NOT sent")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
