#!/usr/bin/env python3
"""two_books_card.py - created 2026-12-18. Nightly SPX "two books" card set -> ONE Telegram album.

Mithil 12/18 ("see how it do visual... build similar visual", "fix and night post to telegram"), modelled on the
@GammaGirlLab "read the card" posts: today's book (the next session's 0DTE options) vs the all-expiry book, each
with its own gamma switch, plus what each book's hedging does on a 1% move.

Four 1080x1350 cards (PNG via the image's Playwright Chromium), sent as one album with a plain story caption:
  1 the rule        - one line for where SPX sits between the two switches
  2 the ladder      - cap / switches / floor / SPX, plus one box per book
  3 two books       - switch, distance, gamma here, what each book does
  4 the 1% bars     - dollars each book buys / sells on SPX +1% and -1%

Inputs (all existing readers, one book - the newest close book):
  market.odte_card.build_odte_card  -> session, SPX, 0DTE switch, board switch, cap / floor, 1-sigma
  market.tenor_data.compute_day     -> all-expiry zero cross + gamma at spot (naive book)
  mcp.event_tools.get_hedge_response-> ES contracts for +-1% / +2%, full book and without the front expiry
Dollars = thousand ES contracts x 1,000 x 50 x SPX. Naive book (dealers long calls, short puts): read the
shape, not the size. Descriptor only (rule 4), not a call on direction.

Writes reports/two_books/two_books_<session>_<n>.png + .html. No table, no new DSM task: runs after
``tenor_gamma_report`` in the same task.

Run (NAS):  bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh two_books_card
Flags: --as-of YYYY-MM-DD (that day's close book)  --no-push  --fixture PATH (saved inputs, no DB)
"""
# ruff: noqa: E501, RUF001  (inline HTML templates; the sigma sign)

from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

OUT_DIR = REPO / "reports" / "two_books"
ES_MULT = 50.0
FLAT_BAND = 5.0  # the two all-expiry switch readers within 5 pts -> show one number


# ---------------------------------------------------------------- inputs
def load_inputs(session: Any, as_of: date | None = None) -> dict[str, Any]:  # noqa: ANN401
    from trading_intel.market import tenor_data as td
    from trading_intel.market.odte_card import build_odte_card
    from trading_intel.mcp import event_tools as ev

    card = build_odte_card(session, "SPX", as_of=as_of)
    day = date.fromisoformat(card["book_day"]) if card.get("found") else as_of
    tenor = td.compute_day(session, "SPX", day)
    # 2026-12-20: ONE all-expiry switch (the card's = the house flip); the ladder's own crossing is not a second reader
    if card.get("board_switch") and ((tenor.get("gamma") or {}).get("total") or {}):
        tenor["gamma"]["total"]["zero_cross"] = card["board_switch"]
    hedge = ev.get_hedge_response(session, "SPX", as_of=day)
    return {"card": card, "tenor": tenor, "hedge": hedge}


def _bn(k_contracts: float | None, spot: float) -> float | None:
    """Thousand ES contracts -> $bn (signed: + buys, - sells)."""
    if k_contracts is None:
        return None
    return k_contracts * 1000.0 * ES_MULT * spot / 1e9


def _row(hedge: dict[str, Any], move: float) -> dict[str, Any] | None:
    return next((r for r in hedge.get("rows") or [] if abs(r["move_pct"] - move) < 1e-9), None)


def _weekday(iso: str | None) -> str:
    try:
        return date.fromisoformat(str(iso)).strftime("%A")
    except (TypeError, ValueError):
        return "today"


def build(inp: dict[str, Any]) -> dict[str, Any]:
    """Every number and sentence the four cards and the caption print. Pure: no DB."""
    card, tenor, hedge = inp["card"], inp.get("tenor") or {}, inp.get("hedge") or {}
    if not card.get("found") or not hedge.get("found"):
        return {"found": False, "reason": card.get("reason") or hedge.get("reason") or "no book"}
    spot = float((card.get("latest") or {}).get("spot") or card.get("prior_close") or card["centre"])
    sw0 = card.get("switch_0dte")
    zs = [z for z in (card.get("board_switch"), ((tenor.get("gamma") or {}).get("total") or {}).get("zero_cross")) if z]
    b_lo, b_hi = (min(zs), max(zs)) if zs else (None, None)
    one_board = b_lo is not None and b_hi - b_lo <= FLAT_BAND
    day_name = _weekday(card.get("session"))
    who = f"{day_name}'s options"

    # where SPX sits against each switch
    above0 = sw0 is not None and spot > sw0
    if b_lo is None:
        big = "unknown"
    elif spot > b_hi:
        big = "above"
    elif spot < b_lo:
        big = "below"
    else:
        big = "on"
    small_g = "long gamma" if above0 else "short gamma"
    big_g = {"above": "long gamma", "below": "short gamma", "on": "flat (about 0)", "unknown": "n/a"}[big]

    title, rule = {
        (True, "below"): ("between", "between the switches,<br>the small book cushions,<br>the big book pushes.<br>the exits decide."),
        (True, "on"): ("on the switch", f"on the big switch,<br>the big book is flat.<br>{day_name.lower()}'s book<br>leans back."),
        (True, "above"): ("above both", "above both switches,<br>both books lean<br>against moves.<br>calm until one breaks."),
        (False, "below"): ("under both", "under both switches,<br>both books sell drops.<br>moves can run."),
        (False, "on"): ("on the switch", f"on the big switch,<br>{day_name.lower()}'s book pushes.<br>nothing cushions<br>a drop."),
        (False, "above"): ("crossed", f"{day_name.lower()}'s book pushes,<br>the big book cushions.<br>the exits decide."),
    }.get((above0, big), ("two books", "two books, two jobs."))

    # hedging: big = every expiry but the front, front = full - big
    def legs(move: float) -> dict[str, float | None]:
        r = _row(hedge, move)
        if r is None:
            return {"big": None, "front": None}
        big_k, full_k = r.get("es_k_ex_front"), r.get("es_k")
        front_k = None if big_k is None or full_k is None else full_k - big_k
        return {"big": _bn(big_k, spot), "front": _bn(front_k, spot), "spx": r.get("spx")}

    up1, dn1, up2 = legs(1.0), legs(-1.0), legs(2.0)
    board_txt = f"{b_lo:,.0f}" if one_board else (f"{b_lo:,.0f}–{b_hi:,.0f}" if b_lo else "n/a")
    lv = card.get("levels") or {}
    cap, flo = lv.get("cap") or {}, lv.get("floor") or {}
    return {
        "found": True, "session": card.get("session"), "day_name": day_name, "who": who,
        "book": card.get("label", ""), "spot": spot, "sw0": sw0, "b_lo": b_lo, "b_hi": b_hi,
        "one_board": one_board, "board_txt": board_txt, "big": big, "above0": above0,
        "small_g": small_g, "big_g": big_g, "title": title, "rule": rule,
        "cap": cap.get("strike"), "cap_oi": cap.get("call_oi"), "floor": flo.get("strike"),
        "floor_oi": flo.get("put_oi"), "one_sigma": card.get("one_sigma"),
        "up1": up1, "dn1": dn1, "up2": up2,
        "gamma_at_spot": ((tenor.get("gamma") or {}).get("total") or {}).get("at_spot"),
    }


def _money(x: float | None) -> str:
    return "n/a" if x is None else f"${abs(x):,.1f}B"


def _does(x: float | None) -> str:
    return "n/a" if x is None else ("buys" if x > 0 else "sells")


def _do(x: float | None) -> str:
    """Plural verb for "<day>'s options"."""
    return "n/a" if x is None else ("buy" if x > 0 else "sell")


def _lean(front: float | None, move: float) -> str:
    """Does the front book lean against the move (sells a rally / buys a drop) or add to it?"""
    if front is None:
        return ""
    return "they lean against it" if (front < 0) == (move > 0) else "they add to it"


def _short(iso: str | None) -> str:
    try:
        return date.fromisoformat(str(iso)).strftime("%a %m/%d")
    except (TypeError, ValueError):
        return str(iso)


def caption(d: dict[str, Any]) -> str:
    """Plain story read (Mithil 12/18: what happened -> behind it -> why it matters -> watch)."""
    if not d.get("found"):
        return f"SPX two books: no card ({d.get('reason')})"
    sw0, spot = d["sw0"], d["spot"]
    where0 = f"{abs(spot - sw0):,.0f} pts {'over' if d['above0'] else 'under'} {d['day_name']}'s 0DTE switch ({sw0:,.0f})" if sw0 else "no 0DTE switch"
    where_b = {"on": "right on", "above": "above", "below": "under"}.get(d["big"], "near")
    dn = d["dn1"]
    lines = [
        f"<b>SPX two books · {_short(d['session'])}</b> ({d['book']})",
        f"<b>Where:</b> SPX {spot:,.0f} sits {where0}, {where_b} the all-expiry switch ({d['board_txt']}).",
        f"<b>Behind it:</b> {d['who']} are {d['small_g']}; every other expiry is {d['big_g']} here.",
        f"<b>Why it matters:</b> on a 1% drop every other expiry {_does(dn['big'])} {_money(dn['big'])}, {d['who']} {_do(dn['front'])} {_money(dn['front'])}.",
    ]
    if d["b_hi"] and sw0:
        lines.append(f"<b>Watch:</b> over {d['b_hi']:,.0f} the whole board calms; under {d['b_lo']:,.0f} drops get sold, "
                     f"and below {sw0:,.0f} {d['who']} stop cushioning.")
    lines.append("<i>Naive book: read the shape, not the size. Not a call on direction.</i>")
    return "\n".join(lines)


# ---------------------------------------------------------------- cards
CSS = """
* { margin:0; padding:0; box-sizing:border-box; }
body { width:1080px; height:1350px; font-family:'JetBrains Mono','DejaVu Sans Mono','Liberation Mono',monospace; color:#eef1f5; background:#0d1420; }
.card { position:relative; width:1080px; height:1350px; padding:80px; overflow:hidden; }
.teal { background:#3fb3a0; color:#0d1420; }
.top { display:flex; justify-content:space-between; align-items:center; font-size:24px; letter-spacing:6px; font-weight:bold; }
.top .sq { display:inline-block; width:16px; height:16px; background:#f0a83a; margin-right:18px; }
.top .h { color:#3fb3a0; } .teal .top .h { color:#0d1420; }
.top .tag { font-size:20px; letter-spacing:2px; font-weight:normal; opacity:.8; }
hr { border:0; border-top:1px solid rgba(255,255,255,.14); margin:24px 0; }
.teal hr { border-top-color:rgba(13,20,32,.25); }
.head { display:flex; justify-content:space-between; align-items:flex-end; }
.kicker { font-size:20px; letter-spacing:6px; opacity:.75; }
.title { font-size:52px; font-weight:bold; margin-top:6px; }
.title i { font-size:22px; font-weight:normal; opacity:.75; margin-left:16px; }
.no { text-align:right; } .no b { font-size:84px; color:#3fb3a0; } .teal .no b { color:#0d1420; }
.no span { font-size:22px; letter-spacing:4px; opacity:.7; }
.dots { display:flex; gap:10px; justify-content:flex-end; margin-top:6px; }
.dots div { width:30px; height:6px; border-radius:3px; background:#2a3446; } .dots .on { background:#3fb3a0; }
.teal .dots div { background:#0d1420; }
.big { font-size:64px; font-weight:bold; line-height:1.12; }
.amber { color:#f0a83a; } .tealc { color:#3fb3a0; } .pink { color:#e8457a; } .mute { color:#8b95a7; }
.body { font-size:28px; line-height:1.5; }
.foot { position:absolute; left:80px; right:80px; bottom:60px; border-top:1px solid rgba(255,255,255,.14); padding-top:22px; display:flex; justify-content:space-between; font-size:20px; color:#8b95a7; }
.teal .foot { color:#0d1420; border-top-color:rgba(13,20,32,.25); }
.pill { display:inline-block; font-size:22px; letter-spacing:5px; font-weight:bold; padding:8px 18px; border-radius:6px; }
.box { border:3px solid; border-radius:18px; padding:20px 24px; font-size:26px; line-height:1.45; }
.box .lab { font-size:20px; letter-spacing:5px; margin-bottom:14px; }
table { width:100%; border-collapse:collapse; font-size:28px; }
td { padding:24px 8px; border-bottom:1px solid rgba(255,255,255,.12); vertical-align:top; }
td.k { color:#8b95a7; font-size:22px; width:22%; }
.bar { height:40px; border-radius:4px; margin:14px 0 10px; }
"""


def _f(x: float | None) -> str:
    return "n/a" if x is None else f"{x:,.0f}"


def _frame(d: dict[str, Any], inner: str, n: int, *, teal: bool = False, foot: str = "", page: str = "") -> str:
    dots = "".join(f'<div class="{"on" if i < n else ""}"></div>' for i in range(4))
    return (f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="card {"teal" if teal else ""}">'
            f'<div class="top"><div><span class="sq"></span><span class="h">SPX CARD</span> <span class="tag">· trading-intel</span></div>'
            f'<div class="tag">{html.escape(d["book"])}</div></div><hr>'
            f'<div class="head"><div><div class="kicker">READ THE CARD</div>'
            f'<div class="title">{html.escape(d["title"])}<i>two books · {d["day_name"].lower()}</i></div></div>'
            f'<div class="no"><span>NO.</span><b>{n + 1:02d}</b><div class="dots">{dots}</div></div></div>'
            f'{inner}<div class="foot"><span>{foot}</span><span>{page}</span></div></div></body></html>')


def _ladder(d: dict[str, Any]) -> str:
    """Levels in price order on an even ladder (not to scale: a wide gap shows as 'pts of air')."""
    lv = [(d["cap"], f"{_f(d['cap'])} cap ({_f(d['cap_oi'])} calls)", "#3fb3a0", "solid")]
    if d["one_board"]:
        lv.append((d["b_lo"], f"{_f(d['b_lo'])} all-expiry switch", "#f0a83a", "solid"))
    elif d["b_lo"]:
        lv += [(d["b_hi"], f"{_f(d['b_hi'])} all-expiry switch", "#f0a83a", "solid"),
               (d["b_lo"], f"{_f(d['b_lo'])} board switch", "#f0a83a", "solid")]
    lv += [(d["floor"], f"{_f(d['floor'])} floor ({_f(d['floor_oi'])} puts)", "#e8457a", "solid"),
           (d["sw0"], f"{_f(d['sw0'])} 0DTE switch", "#f0a83a", "dashed")]
    lv = sorted([x for x in lv if x[0]], key=lambda x: -x[0])
    pts = sorted([x[0] for x in lv] + [d["spot"]], reverse=True)
    pos: dict[float, int] = {}
    y = 0
    for i, v in enumerate(pts):
        if i:
            gap = pts[i - 1] - v
            y += 80 if gap > 60 else 48
        pos[v] = y
    out = ""
    for v, lab, col, style in lv:
        out += (f'<div style="position:absolute;top:{pos[v]}px;left:190px;width:170px;border-top:4px {style} {col}"></div>'
                f'<div style="position:absolute;top:{pos[v] - 18}px;left:395px;font-size:26px;color:{col}">{html.escape(lab)}</div>')
    if not d["one_board"] and d["b_lo"]:
        out += (f'<div style="position:absolute;top:{pos[d["b_hi"]]}px;left:190px;width:170px;height:{pos[d["b_lo"]] - pos[d["b_hi"]]}px;'
                f'background:rgba(240,168,58,.16)"></div>')
    ys = pos[d["spot"]]
    out += (f'<div style="position:absolute;top:{ys - 15}px;left:260px;width:30px;height:30px;border-radius:50%;background:#fff"></div>'
            f'<div style="position:absolute;top:{ys - 17}px;left:0;font-size:24px;color:#fff">SPX {_f(d["spot"])}</div>')
    return f'<div style="position:relative;height:{y + 30}px;margin-top:40px">{out}</div>'


def render_cards(d: dict[str, Any]) -> list[str]:
    spot, sw0, who, day = d["spot"], d["sw0"], d["who"], d["day_name"].lower()
    where_b = {"on": "sitting right on", "above": "above", "below": "under"}.get(d["big"], "near")
    gap0 = f"{abs(spot - sw0):,.0f} points {'over' if d['above0'] else 'under'}" if sw0 else "away from"
    c1 = _frame(d, f"""
<div style="margin-top:170px" class="kicker">THE RULE</div>
<div class="big" style="margin-top:26px">{d['rule']}</div>
<div class="body" style="margin-top:50px">SPX {_f(spot)}: {gap0} {d['day_name']}'s 0DTE switch, {where_b} the all-expiry switch ({d['board_txt']}).</div>
""", 0, teal=True, foot="read the card · descriptive, not a call on direction")

    myth = {"on": ("far above the switch, SPX is calm", "far above one switch,", "sitting on the other."),
            "below": ("above the switch, SPX is calm", "above one switch,", "still under the other."),
            "above": ("two switches, two warnings", "above both switches,", "both books cushion.")}.get(
        d["big"], ("one switch tells it all", "two books,", "two switches."))
    if not d["above0"]:
        myth = ("one switch tells it all", "under the 0DTE switch,", f"{day}'s book pushes.")
    box_small = "they lean against moves both ways." if d["above0"] else "their hedging adds to moves."
    box_big = {"on": "drops still get sold.", "below": "drops can accelerate, rallies lose fuel.",
               "above": "it leans against moves.", "unknown": "n/a"}[d["big"]]
    c2 = _frame(d, f"""
<div style="margin-top:30px"><span class="pill" style="background:#e8457a;color:#0d1420">MYTH</span></div>
<div style="font-size:34px;margin-top:14px;color:#8b95a7;text-decoration:line-through;text-decoration-color:#e8457a;text-decoration-thickness:5px">{myth[0]}</div>
<div style="margin-top:26px"><span class="pill" style="background:#3fb3a0;color:#0d1420">REALITY</span></div>
<div class="big" style="margin-top:14px;font-size:54px">{myth[1]}<br><span class="amber">{myth[2]}</span></div>
{_ladder(d)}
<div style="display:grid;grid-template-columns:1fr 1fr;gap:26px;position:absolute;left:80px;right:80px;bottom:130px">
<div class="box" style="border-color:#3fb3a0"><div class="lab tealc">{html.escape(who.upper())}</div><b class="tealc">{d['small_g']}:</b><br>{box_small}</div>
<div class="box" style="border-color:#f0a83a"><div class="lab amber">EVERY EXPIRY</div><b class="amber">{d['big_g'].split(' (')[0]}:</b><br>{box_big}</div>
</div>""", 1, foot=f"from our {html.escape(d['book'])}", page="1/3")

    up1, dn1, up2 = d["up1"], d["dn1"], d["up2"]
    does_small = "buys drops,<br>sells rallies" if d["above0"] else "sells drops,<br>buys rallies"
    does_big = f"{_does(dn1['big'])} drops,<br>{_does(up1['big'])} rallies"
    c3 = _frame(d, f"""
<div class="big" style="margin-top:56px">two books,<br><span class="tealc">two jobs.</span></div>
<table style="margin-top:40px">
<tr><td class="k"></td><td class="tealc" style="font-size:22px;letter-spacing:4px">{html.escape(who.upper())}</td><td class="amber" style="font-size:22px;letter-spacing:4px">EVERY EXPIRY</td></tr>
<tr><td class="k">its switch</td><td>{_f(sw0)} (0DTE)</td><td>{d['board_txt']}</td></tr>
<tr><td class="k">SPX {_f(spot)}</td><td>{gap0} it</td><td>{where_b} it</td></tr>
<tr><td class="k">gamma here</td><td>{d['small_g']}</td><td>{d['big_g']}</td></tr>
<tr><td class="k">what it does</td><td>{does_small}</td><td>{does_big}</td></tr>
</table>
<div class="body" style="margin-top:44px">A 1% SPX drop: every other expiry {_does(dn1['big'])} <span class="pink">~{_money(dn1['big'])}</span>.
A 1% rally: <span class="tealc">~{_money(up1['big'])}</span> ({_does(up1['big'])}). By +2%: <span class="amber">~{_money(up2['big'])}</span> ({_does(up2['big'])}).</div>
""", 2, foot=f"every expiry except {html.escape(who)} · naive book, read the shape", page="2/3")

    scale = max(abs(x or 0) for x in (up1["big"], up1["front"], dn1["big"], dn1["front"])) or 1.0

    def bar(x: float | None, col: str) -> str:
        w = 24 if x is None else max(24, round(abs(x) / scale * 860))
        return f'<div class="bar" style="width:{w}px;background:{col}"></div>'

    def cushion() -> str:
        b, f = dn1["big"], dn1["front"]
        if b is None or f is None or not b or (b > 0) == (f > 0):
            return ""
        return f": about {min(abs(f) / abs(b), 1.0):.0%} back"

    c4 = _frame(d, f"""
<div class="big" style="margin-top:36px;font-size:58px">the cushion and<br><span class="amber">its edge.</span></div>
<div style="margin-top:30px;font-size:34px"><b>SPX +1%</b> <span class="mute" style="font-size:26px">to ~{_f(up1.get('spx'))}</span></div>
{bar(up1['front'], '#3fb3a0')}<div style="font-size:26px" class="tealc">{html.escape(who)} {_do(up1['front'])} ~{_money(up1['front'])}: {_lean(up1['front'], 1)}</div>
{bar(up1['big'], '#f0a83a')}<div style="font-size:26px" class="amber">every other expiry {_does(up1['big'])} ~{_money(up1['big'])}</div>
<hr>
<div style="font-size:34px"><b>SPX −1%</b> <span class="mute" style="font-size:26px">to ~{_f(dn1.get('spx'))}</span></div>
{bar(dn1['big'], '#e8457a')}<div style="font-size:26px" class="pink">every other expiry {_does(dn1['big'])} ~{_money(dn1['big'])}</div>
{bar(dn1['front'], '#3fb3a0')}<div style="font-size:26px" class="tealc">{html.escape(who)} {_do(dn1['front'])} ~{_money(dn1['front'])}{cushion()}</div>
<hr>
<div class="body">Over {_f(d['b_hi'])} the whole board turns long gamma. Under {_f(d['b_lo'])} the big book sells
and {html.escape(who)} {'are the only cushion, down to their ' + _f(sw0) + ' switch' if d['above0'] else 'sell too'}.</div>
""", 3, foot=f"from our {html.escape(d['book'])} · estimates, not a forecast", page="3/3")
    return [c1, c2, c3, c4]


def rasterize(pages: list[Path]) -> list[Path]:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return []
    out: list[Path] = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(args=["--no-sandbox"])
            pg = b.new_page(viewport={"width": 1080, "height": 1350})
            for h in pages:
                png = h.with_suffix(".png")
                pg.goto(h.resolve().as_uri())
                pg.wait_for_timeout(200)
                pg.screenshot(path=str(png))
                out.append(png)
            b.close()
    except Exception as exc:  # a failed render falls back to the HTML document
        print("rasterize failed:", exc)
        return []
    return out


def write(d: dict[str, Any], out_dir: Path = OUT_DIR) -> tuple[list[Path], Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = d.get("session") or "na"
    pages = []
    cards = render_cards(d)
    for i, c in enumerate(cards, 1):
        p = out_dir / f"two_books_{tag}_{i}.html"
        p.write_text(c, encoding="utf-8")
        pages.append(p)
    # one phone page (no scripts) with all four cards, for the document fallback
    combo = out_dir / f"two_books_{tag}.html"
    frames = "".join(f'<iframe srcdoc="{html.escape(c)}" style="width:1080px;height:1350px;border:0;display:block;margin-bottom:24px"></iframe>' for c in cards)
    combo.write_text(f'<html><head><meta charset="utf-8"><meta name="viewport" content="width=1080"></head>'
                     f'<body style="margin:0;background:#0d1420">{frames}</body></html>', encoding="utf-8")
    return pages, combo


def run(args: argparse.Namespace) -> dict[str, Any]:
    settings = None
    if args.fixture:
        inp = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    else:
        from trading_intel.config import get_settings
        from trading_intel.memory.db import make_session_factory

        settings = get_settings()
        with make_session_factory(settings)() as s:
            inp = load_inputs(s, date.fromisoformat(args.as_of) if args.as_of else None)
    d = build(inp)
    cap = caption(d)
    print(cap.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", ""))
    if not d.get("found"):
        return d
    pages, combo = write(d, Path(args.out) if args.out else OUT_DIR)
    pngs = rasterize(pages)
    print("pngs:", [str(p) for p in pngs] or "none", "| page:", combo)
    if not args.no_push and settings is not None:
        from trading_intel.clients.telegram import TelegramClient

        tg = TelegramClient(settings)
        sent = tg.send_album(pngs, caption=cap) if len(pngs) == len(pages) else tg.send_document(combo, caption=cap)
        print("telegram_sent=", sent)
    return d


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--as-of")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--fixture")
    ap.add_argument("--out")
    run(ap.parse_args())
    return 0


if __name__ == "__main__":
    sys.exit(main())
