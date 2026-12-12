"""risk_page_story.py - created 2026-12-11. The Risk page as one story in 5 steps (Mithil 12/11: "risk is there or not,
why and where, then what drives it"; "don't want to drop anything"; "each 1-5 collapsing ... short summary").

  1 Is risk there?      drop chance, correlation fuse, panic stage ladder, fear 1 day -> 3 months, warning checklist,
                        warnings lining up (combinations)
  2 Why?                is the fear real (fear vs real moves) + is stress coming from outside stocks (credit / bonds)
  3 Where?              broad or narrow (stocks moving as one), tech, big tech cushion, sectors
  4 What drives it?     forced buyers and sellers (systematic funds, dealers), insurance buyers, risk appetite
  5 What would end it?  the ladder's easing checklist + the fear-release / false all-clear flags

Each step is a <details> block, closed by default; its <summary> carries a coloured dot and a 1-2 line plain answer
built from the same numbers, so with every step closed the page reads as five short answers. No card is dropped:
every card keeps its own group and wording, only its place changes. Static HTML (details/summary need no script).
"""
from __future__ import annotations

from risk_page_html import AMB, GRN, RED, card_html, combos, esc, flags, verdict

# original card group -> step; a few cards move by id
STEP_OF_GROUP = {"fear": 1, "real": 2, "credit": 2, "together": 3, "tech": 3, "flow": 4, "dealers": 4, "tail": 4, "appetite": 4}
STEP_OF_ID = {"kurt_bear": 1, "our_mag7_neg": 3, "rot": 3, "where": 3}
SUB_OF_ID = {"kurt_bear": "check", "our_mag7_neg": "tech", "rot": "sectors", "where": "sectors"}
SUBS = {  # step -> [(sub key, heading)]
    1: [("fear", "Fear from tomorrow to 3 months out"), ("check", "Warning checklist")],
    2: [("real", "Is the fear real? Fear priced vs how much the market really moved"),
        ("credit", "Is stress coming from outside stocks? Bonds and credit")],
    3: [("together", "Broad or narrow? Are stocks moving as one"), ("tech", "Is big tech the weak spot?"),
        ("sectors", "Which sectors lead and which are hit")],
    4: [("flow", "Forced buyers and sellers: rule-based funds"), ("dealers", "Dealers and big buyers"),
        ("tail", "Who is buying crash insurance"), ("appetite", "Are investors taking risk or hiding")],
}
SHORT = {  # plain short name for the step summaries
    "vix1d_vix": "tomorrow's fear", "vix9d_vix": "this week's fear", "vix": "the VIX", "VOLI": "fear on normal moves",
    "vix_vix3m": "near vs 3-month fear", "vrp_low": "fear vs real moves", "rv_ratio": "bigger daily swings",
    "vix_overshoot": "fear overshooting", "vix_floor_up": "fear's rising floor", "nfci": "Chicago Fed stress",
    "lqd_ief_lag20": "quality bonds vs Treasuries", "hyg_ief_lag20": "junk bonds vs Treasuries", "hy_oas": "junk bond pay",
    "ccc_aaa": "weak vs strong company bonds", "ccc_aaa_chg20": "weak-bond gap widening", "MOVE": "bond fear",
    "move_chg20": "bond fear rising", "gld_lead20": "gold beating stocks", "cor1m": "1-month correlation",
    "cor1m_chg20": "correlation rising fast", "COR3M": "3-month correlation", "EQ_RATIO": "stock vs index fear",
    "CSKEW": "crash-together pricing", "DSPX": "expected spread between stocks", "VXN": "tech fear",
    "VXN_VIX": "tech vs S&P fear", "our_mag7_neg": "big tech without a cushion", "vvix": "fear of a fear spike",
    "VV_RATIO": "insurance vs fear", "SKEW": "crash insurance price", "DIX": "dark pool buying", "our_spx_gamma": "dealer gamma",
    "kurt_bear": "the 4-part checklist", "hb_lb_lag20": "risky vs calm stocks", "xly_xlp_lag20": "wants vs needs",
    "spx_below_ma50": "S&P vs its 50-day trend", "bbl_close": "the bull/bear line",
}
PHRASE = {  # what a warning reading means, for cards where "<name> is high" would read wrong
    "bbl_close": "the S&P 500 is close to its bull/bear line", "spx_below_ma50": "the S&P 500 is under its 50-day trend",
    "vrp_low": "real moves have caught up with the fear", "rv_ratio": "daily swings are getting bigger",
    "vix_overshoot": "fear is jumping more than the drop explains", "vix_floor_up": "fear's floor is rising",
    "hb_lb_lag20": "risky stocks are lagging calm ones", "xly_xlp_lag20": "wants are lagging needs",
    "gld_lead20": "gold is beating stocks", "lqd_ief_lag20": "quality company bonds are lagging Treasuries",
    "hyg_ief_lag20": "junk bonds are lagging Treasuries", "ccc_aaa_chg20": "the gap between weak and strong company bonds is widening fast",
    "ccc_aaa": "weak companies pay far more to borrow than strong ones", "hy_oas": "junk bond pay is up",
    "nfci": "the Chicago Fed stress index is up", "our_mag7_neg": "big tech names have no dealer cushion",
    "cor1m_chg20": "correlation is rising fast", "move_chg20": "bond fear is rising fast",
}
QUESTION = {1: "Is risk there?", 2: "Why?", 3: "Where?", 4: "What drives it?", 5: "What would end it?"}

STORY_CSS = """
.story{margin:10px 16px 0}
details.step{margin:0 0 10px;background:#fff;border:1px solid #DDE0E5;border-radius:10px;padding:0}
details.step>summary{list-style:none;cursor:pointer;padding:14px 16px;display:grid;grid-template-columns:22px 40px minmax(0,1fr) 24px;gap:4px 10px;align-items:start}
details.step>summary::-webkit-details-marker{display:none}
details.step>summary .dot{width:18px;height:18px;border-radius:50%;margin-top:5px}
details.step>summary .no{font:700 24px system-ui,sans-serif;color:#4A4F57}
details.step>summary .q{font:700 22px system-ui,sans-serif;color:#111418}
details.step>summary .ans{grid-column:3;font-size:18px;font-weight:400;line-height:1.4;color:#111418}
details.step>summary .chev{grid-column:4;grid-row:1;font-size:20px;color:#4A4F57;transition:transform .15s}
details.step[open]>summary .chev{transform:rotate(90deg)}
details.step[open]>summary{border-bottom:2px solid #E5E7EB}
.stepbody{padding:4px 0 14px}
.stepbody .top{padding:10px 16px 0}
.sh{margin:18px 16px 8px;font:700 19px system-ui,sans-serif;color:#2E3238}
.sh small{font:600 15px system-ui,sans-serif;color:#B23A2E;margin-left:8px} .sh small.ok{color:#2F7D4F}
.bline{background:#fff;border:1px solid #DDE0E5;border-left:8px solid;border-radius:10px;padding:14px 16px;font-size:20px;line-height:1.4;margin:0 0 8px}
.legend{display:flex;gap:6px 16px;flex-wrap:wrap;font-size:15px;color:#2E3238;margin:2px 2px 10px}
.legend span::before{content:"";display:inline-block;width:13px;height:13px;border-radius:50%;background:var(--c);margin-right:6px;vertical-align:-1px}
.stepbody .top.one{grid-template-columns:1fr}
.arrow{text-align:center;color:#8A9099;font-size:18px;margin:-4px 0 6px}
@media(max-width:760px){details.step>summary{grid-template-columns:18px 26px minmax(0,1fr) 18px}
 details.step>summary .q{font-size:20px} details.step>summary .ans{font-size:17px;grid-column:1/-1}}
"""


def _place(cards: list) -> dict:
    out: dict = {}
    for c in cards:
        step = STEP_OF_ID.get(c["id"], STEP_OF_GROUP.get(c["group"]))
        if step is None:
            continue
        sub = SUB_OF_ID.get(c["id"], c["group"])
        out.setdefault(step, {}).setdefault(sub, []).append(c)
    for subs in out.values():  # specials first, then the card that was worth most on its own
        for k, cs in subs.items():
            cs.sort(key=lambda c: (c.get("src") != "x", -(c.get("rate") or 0)))
    return out


def _hot(c: dict) -> bool:          # top 10% of its own year on the stress side (red pill)
    return (c.get("rank") or 0) >= 0.9


def _warm(c: dict) -> bool:         # top 25% (amber pill)
    return 0.75 <= (c.get("rank") or 0) < 0.9


def _names(cs: list, k: int = 2) -> str:
    hot = sorted((c for c in cs if _hot(c) or _warm(c)), key=lambda c: (-(c.get("rank") or 0) >= -0.9, -(c.get("rate") or 0)))
    hot = sorted(hot, key=lambda c: (not _hot(c), -(c.get("rate") or 0)))
    return ", ".join(SHORT.get(c["id"], c["title"].split(" · ")[-1].lower()) for c in hot[:k])


def _count(cs: list) -> tuple[float, int]:
    """Warning weight: red = 1, amber = 0.5; and how many cards have a reading."""
    ranked = [c for c in cs if c.get("rank") is not None]
    return sum(1 if _hot(c) else 0.5 if _warm(c) else 0 for c in ranked), len(ranked)


def _dot(k: float, n: int) -> str:
    if not n:
        return "#9AA0A8"
    return RED if k / n >= 0.5 else AMB if k / n >= 0.25 else GRN


def _line(label: str, cs: list) -> str:
    ranked = [c for c in cs if c.get("rank") is not None]
    n = len(ranked)
    if not n:
        return ""
    h, w = sum(map(_hot, ranked)), sum(map(_warm, ranked))
    if h + w == 0:
        return f"{label}: {'calm or normal' if n == 1 else f'all {n} calm or normal'}."
    bits = ([f"{h} very high"] if h else []) + ([f"{w} high"] if w else [])
    return f"{label}: <b>{' + '.join(bits)}</b> of {n}, led by {esc(_names(cs, 1))}."


def _level(cs: list) -> float:
    k, n = _count(cs)
    return k / n if n else 0.0


def _top(cs: list) -> str:
    """'junk bond pay is very high for the year' for the strongest warning card, or ''."""
    hot = [c for c in cs if _hot(c) or _warm(c)]
    if not hot:
        return ""
    c = sorted(hot, key=lambda c: (not _hot(c), -(c.get("rate") or 0)))[0]
    if c["id"] in PHRASE:
        return PHRASE[c["id"]] + (" (a 1-year extreme)" if _hot(c) else "")
    nm = SHORT.get(c["id"], c["title"].split(" · ")[-1].lower())
    return f"{nm} is {'very high' if _hot(c) else 'high'} for the year"


def _say(lead: str, cs: list) -> str:
    t = _top(cs)
    return f"{lead}: {esc(t)}." if t else f"{lead}."


def _pct_word(p5: float) -> str:
    return "Yes, high" if p5 >= 0.25 else "Raised" if p5 >= 0.15 else "Normal" if p5 >= 0.06 else "Low"


def summary1(o: dict, subs: dict) -> tuple[str, str]:
    s = o.get("score") or {}
    p5, base = s.get("p5"), s.get("base5") or 0.09
    p = (o.get("fuse") or {}).get("panic") or {}
    parts, col = [], "#9AA0A8"
    if p5 is not None:
        col = RED if p5 >= 0.25 else "#C25E00" if p5 >= 0.15 else AMB if p5 >= 0.06 else GRN
        parts.append(f"<b>{_pct_word(p5)}.</b> {round(100 * p5)}% chance of a 3%+ drop this week, about {p5 / base:.0f}&times; normal.")
    if p.get("name"):
        parts.append({1: "No panic under way.", 2: "Stocks are wild but cancelling out.",
                      3: f"Panic is spreading (day {p.get('days_in', 1)}).", 4: f"Panic is broad (day {p.get('days_in', 1)}).",
                      5: f"Panic is fading (day {p.get('days_in', 1)})."}.get(int(p["stage"]), ""))
    return col, " ".join(parts) or "Not built yet tonight."


def summary2(subs: dict) -> tuple[str, str]:
    a, b = subs.get("real", []), subs.get("credit", [])
    la, lb = _level(a), _level(b)
    bonds = ("Bonds are worried" if lb >= 0.5 else "Bonds are uneasy" if lb >= 0.25 else "Bonds are calm")
    real = ("Real swings are growing too" if la >= 0.5 else "Real swings are partly backing the fear" if la >= 0.25
            else "Fear is bigger than the real swings")
    first, second = ((bonds, b), (real, a)) if lb >= la else ((real, a), (bonds, b))
    return _dot(*map(sum, zip(_count(a), _count(b)))), _say(first[0], first[1]) + " " + _say(second[0], second[1])


def summary3(o: dict, subs: dict) -> tuple[str, str]:
    t, te = subs.get("together", []), subs.get("tech", [])
    lt = _level(t)
    tog = ("Stocks are moving as one" if lt >= 0.5 else "Stocks are starting to move together" if lt >= 0.25
           else "Stocks are moving on their own")
    w = ((o.get("fuse") or {}).get("width") or {}).get("read")
    wtxt = {"Broad": " Trouble is everywhere, not in a few corners.", "Narrow": " For this much fear the stress still sits in a few places.",
            "Normal mix": " For this much fear, that is a normal amount."}.get(w, "")
    tech = " " + _say("Big tech is the weak spot", te) if _level(te) >= 0.5 else ""
    return _dot(*map(sum, zip(_count(t), _count(te)))), _say(tog, t) + wtxt + tech


def summary4(subs: dict) -> tuple[str, str]:
    groups = [("forced selling", "rule-based funds and dealers are forced sellers", subs.get("flow", []) + subs.get("dealers", [])),
              ("insurance buying", "people are buying crash insurance", subs.get("tail", [])),
              ("risk appetite", "investors are pulling back from risk", subs.get("appetite", []))]
    k = sum(_count(cs)[0] for *_, cs in groups)
    n = sum(_count(cs)[1] for *_, cs in groups)
    if not k:
        return _dot(k, n), "Nothing is pushing hard: forced selling, insurance buying and risk appetite are all calm."
    loud = max(groups, key=lambda g: _level(g[2]))
    t = _top(loud[2])
    quiet = [g[0] for g in groups if g[2] and _level(g[2]) == 0]
    return _dot(k, n), (f"Loudest warning: {esc(loud[1])}" + (f" &mdash; {esc(t)}" if t else "") + "."
                        + (f" Quiet: {', '.join(quiet)}." if quiet else ""))


def _next_watch(p: dict) -> str:
    for r in p.get("better") or []:
        if not r.get("on"):
            need = f", flips at {r['need']}" if any(ch.isdigit() for ch in r["need"].replace("COR1M", "").replace("COR3M", "")) else ""
            return f"{r['text'].lower()} (now {r['now']}{need})"
    return ""


def summary5(o: dict) -> tuple[str, str]:
    p = (o.get("fuse") or {}).get("panic") or {}
    b = p.get("better") or []
    k = sum(1 for r in b if r.get("on"))
    f = o.get("flags") or {}
    rel = (f.get("fear_release") or {}).get("on")
    fa = (f.get("false_allclear") or {}).get("on")
    if not b:
        return "#9AA0A8", "Not built yet tonight."
    st = p.get("stage")
    if st in (1, 2):
        return GRN, "<b>Nothing to end.</b> No panic under way."
    if st in (3, 4):
        word, col = f"<b>Not yet.</b> {k} of {len(b)} signs of easing are on.", RED if k < 2 else AMB
    elif k >= len(b):
        word, col = "<b>Easing.</b> Every sign of easing is on and has held 5 days.", GRN
    else:
        word, col = f"<b>Starting.</b> {k} of {len(b)} signs of easing are on; day {p.get('held', 0)} of {p.get('hold', 5)} calm days.", AMB
    nx = _next_watch(p)
    nx = f" Next sign to watch: {esc(nx)}." if nx else ""
    fl = (" The VIX bounce-back flag is on, but the ladder says it is not over." if rel and st in (3, 4) else
          " Fear-release flag is on." if rel else " Careful: false all-clear flag is on." if fa else "")
    return col, word + nx + fl


def bottom_line(o: dict) -> str:
    s = o.get("score") or {}
    p5 = s.get("p5")
    p = (o.get("fuse") or {}).get("panic") or {}
    st = p.get("stage")
    if p5 is None or not st:
        return ""
    rel = ((o.get("flags") or {}).get("fear_release") or {}).get("on")
    nx = _next_watch(p)
    if st in (3, 4):
        txt = (f"Risk is {'high' if p5 >= 0.15 else 'building'} and still {'spreading' if st == 3 else 'broad'}"
               + ("; the VIX bounce-back is not an all-clear yet." if rel else ".")
               + (f" First sign it is ending: {esc(nx)}." if nx else ""))
        col = RED if p5 >= 0.15 else AMB
    elif st == 5:
        txt = (f"Risk is easing. Trust it after 5 calm days in a row (day {p.get('held', 0)} of {p.get('hold', 5)})."
               + (f" Still to come: {esc(nx)}." if nx else ""))
        col = AMB if p.get("held", 0) < p.get("hold", 5) else GRN
    elif p5 >= 0.15:
        txt, col = f"The drop chance is raised ({round(100 * p5)}%), but stocks are not moving as one yet.", AMB
    else:
        txt, col = f"No panic under way; the drop chance is {round(100 * p5)}% (normal is about 9%).", GRN
    return f'<div class="bline" style="border-left-color:{col}"><b>Bottom line.</b> {txt}</div>'


def _fuse_line(o: dict) -> str:
    f = o.get("fuse") or {}
    if not f.get("phase"):
        return ""
    from risk_page import PHASE  # same folder (scripts/)
    word = PHASE.get(f["phase"], (f["phase"],))[0]
    sc, cnt = f.get("score") or {}, f.get("count") or {}
    return (f'<p class="sub" style="margin:8px 16px">Correlation fuse (22 checks): <b>{esc(word)}</b> &middot; '
            f'risk building {sc.get("F", "?")} of {cnt.get("F", "?")}, move happening {sc.get("T", "?")} of {cnt.get("T", "?")}, '
            f'move ending {sc.get("R", "?")} of {cnt.get("R", "?")}. <a href="fuse.html">See all 22 &rarr;</a></p>')


def _step(n: int, col: str, ans: str, body: str) -> str:
    return (f'<details class="step" id="step{n}"><summary><span class="dot" style="background:{col}"></span>'
            f'<span class="no">{n}</span><span class="q">{esc(QUESTION[n])}</span><span class="chev">&#9656;</span>'
            f'<span class="ans">{ans}</span></summary><div class="stepbody">{body}</div></details>')


def _subs_html(step: int, subs: dict) -> str:
    out = []
    for key, head in SUBS.get(step, []):
        cs = subs.get(key) or []
        if not cs:
            continue
        k, n = _count(cs)
        cnt = (f'<small>{k} of {n} very high for the year</small>' if k else f'<small class="ok">none very high</small>') if n else ""
        out.append(f'<div class="sh">{esc(head)}{cnt}</div><main>{"".join(card_html(c) for c in cs)}</main>')
    return "".join(out)


def story(o: dict) -> str:
    from risk_page_panic import easing_box, ladder_box  # same folder (scripts/)

    placed = _place(o.get("cards") or [])
    s1, s2, s3, s4 = (placed.get(i, {}) for i in (1, 2, 3, 4))
    c1, a1 = summary1(o, s1)
    c2, a2 = summary2(s2)
    c3, a3 = summary3(o, s3)
    c4, a4 = summary4(s4)
    c5, a5 = summary5(o)
    b1 = f'<div class="top one">{verdict(o)}</div>{ladder_box(o)}{_fuse_line(o)}{_subs_html(1, s1)}{combos(o)}'
    fl = flags(o) or '<p class="sub" style="margin:10px 16px">No fear-release or false all-clear flag today.</p>'
    b5 = f'<div style="padding:10px 16px 0">{easing_box(o)}</div>{fl}'
    arrow = '<div class="arrow">&#9660;</div>'
    legend = ('<p class="legend"><span style="--c:#B23A2E">warning / not over</span><span style="--c:#B7791F">mixed / starting</span>'
              '<span style="--c:#2F7D4F">calm / easing</span></p>')
    return ('<div class="story">' + bottom_line(o) + legend + arrow.join([_step(1, c1, a1, b1), _step(2, c2, a2, _subs_html(2, s2)),
                                                _step(3, c3, a3, _subs_html(3, s3)), _step(4, c4, a4, _subs_html(4, s4)),
                                                _step(5, c5, a5, b5)]) + "</div>")
