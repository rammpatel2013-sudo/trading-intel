#!/usr/bin/env python
# ruff: noqa: E501, N806, RUF100
"""vs_morning_card.py - created 2026-11-13 for Mithil (VS analysis plan, step 7).

The VolSignals-style morning card as ONE picture on Telegram (plus the HTML in reports/vs_card/):
  - the whole-book gamma profile (Full / Ex-0DTE / tape-signed) with each flip and the percentile,
  - the ES hedge table, the close odds bar, charm at price + the red flag (all from profile_SPX.json,
    written by vs_profile_feed.py a few minutes earlier),
  - the largest trades of the last session from the tape, legs of one order read together as a spread
    (same leg_group, else same millisecond), opening when open interest rose by at least half the size,
  - Balance / Tests: the biggest dealer-long strike near price and the biggest dealer-short strike above and
    below (within 2 straddles), from the tape-signed book when there is one, else the naive book.
Caption = two plain lines. Descriptor, not a signal (rule 4).

Run on the NAS (DSM Mon-Fri 08:50 = morning card, 17:40 = night-before card):
    sudo bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh vs_morning_card
    ... vs_morning_card --no-telegram     (write the files only)
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


HERE = Path(__file__).resolve().parent
REPO = HERE.parent
for p in (str(REPO), str(HERE), str(HERE / "cvxmap")):
    if p not in sys.path:
        sys.path.insert(0, p)

PROFILE = HERE / "cvxmap" / "data" / "profile_SPX.json"
OUT_DIR = REPO / "reports" / "vs_card"
E = html.escape


# ---------------------------------------------------------------- pure logic (tests/test_vs_morning_card.py)
def group_orders(prints: list[dict], sides: list[int]) -> list[dict]:
    """Prints -> orders: legs with the same leg_group (else the same millisecond and root) are one order.
    sides[i] = customer side of print i (+1 bought, -1 sold, 0 unknown). Returns orders with legs
    [(expiry, strike, cp, size, side)], size (contracts of the smallest leg), premium ($) and a name."""
    by: dict[Any, list[int]] = defaultdict(list)
    for i, r in enumerate(prints):
        key = ("g", str(r["leg_group"])) if r.get("leg_group") else ("t", str(r.get("ts")), r.get("root"))
        by[key].append(i)
    out = []
    for idx in by.values():
        legs = defaultdict(lambda: [0, 0.0, 0])   # (exp, k, cp) -> [size, premium, side votes]
        for i in idx:
            r = prints[i]
            if r.get("strike") is None or r.get("cp") not in ("C", "P"):
                continue
            k = (str(r["expiry"]), float(r["strike"]), r["cp"])
            n = int(r.get("size") or 0)
            legs[k][0] += n
            legs[k][1] += n * float(r.get("price") or 0) * 100.0
            legs[k][2] += sides[i] * n
        if not legs:
            continue
        L = [(e, k, c, v[0], (1 if v[2] > 0 else -1 if v[2] < 0 else 0)) for (e, k, c), v in sorted(legs.items())]
        size = min(x[3] for x in L)
        prem = sum(v[1] for v in legs.values())
        out.append({"legs": L, "size": size, "premium": prem, "name": order_name(L)})
    return sorted(out, key=lambda o: o["premium"], reverse=True)


def order_name(L: list[tuple]) -> str:
    """'7,690/7,790 call spread' / '7,500 put' / '7,450/7,650 strangle' / '3-leg order'."""
    f = lambda k: f"{k:,.0f}"  # noqa: E731
    if len(L) == 1:
        return f"{f(L[0][1])} {'call' if L[0][2] == 'C' else 'put'}"
    if len(L) == 2:
        (_, k1, c1, *_), (_, k2, c2, *_) = L
        if c1 == c2:
            return f"{f(min(k1, k2))}/{f(max(k1, k2))} {'call' if c1 == 'C' else 'put'} spread"
        return f"{f(min(k1, k2))}/{f(max(k1, k2))} {'straddle' if k1 == k2 else 'strangle / risk reversal'}"
    return f"{len(L)}-leg order"


def order_side(o: dict) -> str:
    """For a vertical: the side of the leg nearer the money decides (bought = customer paid)."""
    sides = [x[4] for x in o["legs"]]
    if all(s == 0 for s in sides):
        return "side unknown"
    s = sides[0] if len(sides) == 1 else (sides[0] or -sides[1])
    return "customer bought" if s > 0 else "customer sold" if s < 0 else "side unknown"


def balance_tests(per_strike: dict[float, float], spot: float, band: float) -> dict[str, Any]:
    """per_strike = dealer gamma at price per strike (+ = dealers long). Balance = the biggest long strike
    within the band, up / down test = the biggest short strike above / below within the band."""
    near = {k: v for k, v in per_strike.items() if abs(k - spot) <= band}
    lon = {k: v for k, v in near.items() if v > 0}
    up = {k: v for k, v in near.items() if v < 0 and k > spot}
    dn = {k: v for k, v in near.items() if v < 0 and k < spot}
    pick = lambda d, f: f(d, key=d.get) if d else None  # noqa: E731
    return {"balance": pick(lon, max), "up_test": pick(up, min), "down_test": pick(dn, min), "band": round(band, 1)}


def caption(P: dict) -> str:
    """Two plain lines."""
    S, f = P["spot"], lambda v: f"{v:,.0f}"  # noqa: E731
    full = P["at_spot"]["full"]
    fl = P["flips"]["full"]["nearest"]
    ln1 = (f"SPX {f(S)}: dealers {'LONG' if full > 0 else 'SHORT'} gamma ({P['pct']['full'] or '–'} pct) - "
           f"{'moves get absorbed' if full > 0 else 'moves get chased'}; flip {f(fl) if fl else 'none within 4%'}.")
    h = {r["move_pct"]: r for r in P.get("hedge", [])}
    dn, up = h.get(-1.0), h.get(1.0)
    rf = (P.get("charm") or {}).get("red_flag", {}).get("flag")
    ln2 = ""
    if dn and up:
        ln2 = (f"-1%: dealers {'buy' if dn['es'] > 0 else 'sell'} · +1%: dealers {'buy' if up['es'] > 0 else 'sell'}"
               f"{' · RED FLAG: mixed charm near price' if rf else ''}.")
    return ln1 + ("\n" + ln2 if ln2 else "")


def card_html(P: dict, orders: list[dict], lv: dict | None, lv_src: str, extra: str = "") -> str:
    """2026-12-04: the standard report look (trading_intel/report_style.py), phone width. ``extra`` = v2 sections."""
    from trading_intel import report_style as rs

    f = lambda v: f"{v:,.0f}"  # noqa: E731
    S = P["spot"]
    full, ex0 = P["at_spot"]["full"], P["at_spot"]["ex0"]
    ordn = lambda p: "–" if p is None else f"{p}th"  # noqa: E731
    k = lambda v: f"{abs(v) / 1000:.0f}k" if abs(v) >= 10_000 else f"{abs(v) / 1000:.1f}k" if abs(v) >= 1000 else str(abs(v))  # noqa: E731
    fl, fx = P["flips"]["full"]["nearest"], P["flips"]["ex0"]["nearest"]
    sg = P.get("signed") or {}
    title = "Dealers long gamma - moves get absorbed" if full > 0 else "Dealers short gamma - moves get chased"
    tiles = [(f(S), "SPX"), (f(fl) if fl else "–", f"gamma flip · {ordn(P['pct']['full'])} pct"),
             (f(fx) if fx else "–", f"ex-0DTE flip · {'long' if ex0 > 0 else 'short'}"),
             (f(sg["flips"]["nearest"]) if sg.get("ok") and sg["flips"]["nearest"] else "–", "tape-signed flip")]
    ch = P.get("charm") or {}
    rf = (ch.get("red_flag") or {}).get("flag")
    hero = rs.hero(f"SPX morning card · {P['session']} · book {P['book']['ts']}", title, tiles,
                   ("Red flag: mixed charm near price - trust levels less", "r") if rf else
                   ("No red flag", "g"))
    G = P["grid"]
    xs = [G["lo"] + i * G["step"] for i in range(G["n"])]
    keep = [i for i, x in enumerate(xs) if S * 0.975 <= x <= S * 1.025]
    ser = [("full book", "b", [P["full"][i] for i in keep]), ("ex-0DTE", "o", [P["ex0"][i] for i in keep])]
    if sg.get("ok"):
        ser.append(("tape-signed", "g", [sg["line"][i] for i in keep]))
    prof = rs.lines(ser, [xs[i] for i in keep], fmt="{:.1f}", zero=True, vline=S, vline_label=f"SPX {f(S)}",
                    xfmt=lambda x: f"{x:,.0f}", h=150)
    hedge = rs.rows(("▲" if r["es"] >= 0 else "▼", "g" if r["es"] >= 0 else "r",
                     f"{r['move_pct']:+g}% → {f(r['spx'])}: dealers {'buy' if r['es'] >= 0 else 'sell'} {k(r['es'])} ES",
                     f"ex-0DTE {'buy' if r['es_ex0'] >= 0 else 'sell'} {k(r['es_ex0'])}") for r in P.get("hedge", []))
    O = (P.get("odds") or {}).get("odds") or {}
    cols = ["r", "o", "b", "g", "g", "g"]
    odds = (rs.stack([(b["odds_pct"], cols[i % 6], f"{b['odds_pct']}%") for i, b in enumerate(O.get("buckets", []))])
            + rs.chips((str(b["range"]), cols[i % 6]) for i, b in enumerate(O.get("buckets", [])))
            if O.get("found") else '<p class="cap">Close odds not available.</p>')
    ctot = None
    if ch.get("total"):
        i = int(round((S - G["lo"]) / G["step"]))
        ctot = ch["total"][max(0, min(len(ch["total"]) - 1, i))]
    lvl = rs.kv(([("Charm", f"dealers <b>{'sell' if (ctot or 0) >= 0 else 'buy'}</b> about ${abs(ctot or 0):.2f}bn of "
                            "delta a day")] if ctot is not None else [])
                + ([("Balance", f"<b>{f(lv['balance']) if lv['balance'] else '–'}</b>"),
                    ("Tests", f"up <b>{f(lv['up_test']) if lv['up_test'] else '–'}</b> · down "
                              f"<b>{f(lv['down_test']) if lv['down_test'] else '–'}</b> (±{lv['band']:.0f} pts; "
                              f"{E(lv_src)})")] if lv else []))
    orows = rs.rows(("▲" if "bought" in order_side(o) else "▼" if "sold" in order_side(o) else "•",
                     "g" if "bought" in order_side(o) else "r" if "sold" in order_side(o) else "n",
                     f"{o['name']} · ${o['premium'] / 1e6:.1f}M", f"{o['legs'][0][0]} · {o['size']:,} · {order_side(o)}"
                     + (" · opening" if o.get("opening") else " · closing / mixed" if o.get("opening") is False else ""))
                    for o in orders[:6]) or '<p class="cap">No SPX tape for the last session.</p>'
    secs = [rs.section("Dealer gamma vs SPX level", "Blue = whole book, orange = without today's expiry; zero = flip.",
                       prof),
            rs.section("If SPX moves", "ES contracts dealers trade to stay hedged.", hedge),
            rs.section(f"Close odds · front expiry {O.get('expiry', '–')}", "", odds),
            rs.section("Charm and levels", "", f'<div class="card">{lvl}</div>'),
            extra,
            rs.section("Largest trades last session", "Legs of one order read together.", orows)]
    foot = (f"Book {E(P['book']['ts'])} ({E(P['book']['oi_note'])}) · written {E(P['written'])}. Naive book unless "
            "marked signed. Descriptor, not a signal.")
    return rs.page(f"SPX morning card {P['session']}", hero, secs, foot)


# ---------------------------------------------------------------- DB side
def last_orders(db, day, start: dict, fresh: dict) -> list[dict]:
    import sides_feed as sf

    rows = db.tape(day)
    if not rows:
        return []
    rows = sf.to_et(rows, sf.tape_clock(rows))
    pkg = sf.sign_packages(r for r in rows if r.get("spread_leg") or r.get("leg_group"))
    by_sym: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(rows):
        by_sym[r["symbol"]].append(i)
    sides = [0] * len(rows)
    for idx in by_sym.values():
        idx.sort(key=lambda i: (rows[i]["ts"], rows[i].get("id") or 0))
        for i, (side, how) in zip(idx, sf.classify([rows[i] for i in idx]), strict=True):
            sides[i] = pkg.get(rows[i].get("id"), 0) if how == "leg" else (side or 0)
    orders = group_orders(rows, sides)[:12]
    for o in orders:   # opening when open interest rose by at least half the order on every leg
        chg = []
        for e, k, c, n, _ in o["legs"]:
            keys = [x for x in fresh if str(x[0]) == e and x[1] == k and x[2] == c]
            if keys:
                chg.append(fresh[keys[0]]["oi"] - (start.get(keys[0]) or {}).get("oi", 0.0) >= 0.5 * n)
        o["opening"] = all(chg) if chg else None
    return orders


def per_strike_gamma(rows: dict, weights: dict | None, ref, spot: float) -> dict[float, float]:
    from trading_intel.greeks.black_scholes import bs_gamma
    from vs_profile_feed import book_arrays

    K, sig, t, w = book_arrays(rows, ref, None, weights)
    if not len(K):
        return {}
    g = bs_gamma(spot, K, sig, t) * w
    out: dict[float, float] = defaultdict(float)
    for k, v in zip(K, g, strict=True):
        out[float(k)] += float(v)
    return dict(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-telegram", action="store_true")
    a = ap.parse_args()
    if not PROFILE.exists():
        print("vs_morning_card.skip no profile_SPX.json (vs_profile_feed runs first)")
        return
    P = json.loads(PROFILE.read_text(encoding="utf-8"))
    if not P.get("ok"):
        print("vs_morning_card.skip profile not ok:", P.get("reason"))
        return
    from trading_intel.timeutils import is_trading_session
    from vs_flip_score import Db, tape_methods
    from vs_profile_feed import last_trade_day

    db = Db()
    ref = datetime.fromisoformat(P["ref"])
    now = datetime.fromisoformat(P["written"])
    day = last_trade_day(ref, now, is_trading_session)
    bk_ts = datetime.fromisoformat(P["book"]["ts"])
    fresh = db.rows(bk_ts, P["book"]["kind"])
    st_ts, kind = db.book_on(day, "am"), "am"
    if st_ts is None:
        st_ts, kind = db.book_on(day, "eod"), "eod"
    start = db.rows(st_ts, kind) if st_ts else {}
    orders = last_orders(db, day, start, fresh if ref.date() > day else {})
    w, src = None, "naive book"
    try:
        t1, t2, _ = tape_methods(db, day, start, fresh)
        w = t2 or t1
        src = f"signed by {day}'s tape" if w else src
    except Exception:  # noqa: BLE001 - levels fall back to the naive book
        w = None
    band = 2 * ((P.get("charm") or {}).get("straddle") or P["spot"] * 0.006)
    lv = balance_tests(per_strike_gamma({**start, **fresh}, w, ref, P["spot"]), P["spot"], band)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = OUT_DIR / f"vs_card_{P['session']}_{now:%H%M}"
    v2 = ""
    try:  # 2026-11-13 overnight: card v2 (lock/moved, trust, tells + grading, close pressure)
        import vs_card_v2 as V2
        st_path = OUT_DIR / "v2_state.json"
        prev = json.loads(st_path.read_text(encoding="utf-8")) if st_path.exists() else {}
        lvl = V2.levels(P, lv)
        graded, score = [], {}
        if prev.get("tells") and prev.get("session") != P["session"]:
            graded = V2.grade(prev["tells"], float(P["spot"]))
            score = V2.update_score(OUT_DIR / "tells_score.json", graded)
        ch2 = P.get("charm") or {}
        ct = None
        if ch2.get("total"):
            i2 = int(round((P["spot"] - P["grid"]["lo"]) / P["grid"]["step"]))
            ct = ch2["total"][max(0, min(len(ch2["total"]) - 1, i2))]
        tl = V2.tells(P, lvl)
        v2 = V2.block_html(V2.lock_moved(lvl, prev.get("levels") if prev.get("session") != P["session"] else prev.get("prev_levels")),
                           lvl, V2.trust(P, now), tl, graded, score, V2.close_pressure(ct))
        keep_prev = prev.get("levels") if prev.get("session") != P["session"] else prev.get("prev_levels")
        st_path.write_text(json.dumps({"session": P["session"], "levels": lvl, "prev_levels": keep_prev, "tells": tl}), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - the card renders without v2
        print("vs_morning_card.v2_failed", exc)
    stem.with_suffix(".html").write_text(card_html(P, orders, lv, src, v2), encoding="utf-8")
    png = stem.with_suffix(".png")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(viewport={"width": 390, "height": 900}, java_script_enabled=False, color_scheme="light",
                        device_scale_factor=2)
        pg.goto(stem.with_suffix(".html").as_uri())
        pg.screenshot(path=str(png), full_page=True)
        b.close()
    cap = caption(P)
    print("vs_morning_card.done", png, "|", cap.replace("\n", " | "))
    if not a.no_telegram:
        from trading_intel.clients.telegram import TelegramClient
        from trading_intel.config import get_settings
        print("telegram_sent=", TelegramClient(get_settings()).send_photo(png, caption=cap))


if __name__ == "__main__":
    main()
