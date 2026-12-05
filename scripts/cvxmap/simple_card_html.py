"""
simple_card_html.py - created 2026-11-14. Writes the plain-language scorecard page (simple_card.py) as finished HTML.

Why (2026-11-14): the 11/13 page drew every number, row, card and chart with page scripts. Phone file viewers
(Telegram's file preview) do not run scripts, so on a phone only the headings and empty boxes showed. Now Python
writes everything: numbers and rows as HTML, both charts as inline SVG. The one small script left only adds the
tap-for-numbers cards in a browser; the page is complete without it.
"""
import html
import math

BOOK_LABEL = "of $50,000"
GLOSSARY = [
    ("The map", "The cockpit's picture of where big option dealers have to buy or sell as SPX moves."),
    ("Balance line", "The map's middle line. Above it, dealers' hedging tends to calm price; below it, it tends to speed moves up."),
    ("Top line / bottom line", "The map's outer lines, where price often stalls."),
    ("Ceiling / floor", "The lines the map expects to stop the day's high and low."),
    ("Calm day / wild day", "Calm: dealers buy dips and sell rips, so moves snap back. Wild: dealers chase the move, so it keeps going."),
    ("Morning close range", "At 9:31 the map gives a range where the close should land about 8 days in 10."),
    ("Expected move", "How far option prices say SPX will move today. Options usually expect more than really happens."),
    ("Butterfly", "A cheap option bet that pays the most if SPX closes near one price."),
    ("Simple guess", "What anyone could use without the map: expected-move levels, yesterday's high/low, a coin flip, or today's price."),
]
OK = ('<svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M4 10.5l4 4 8-9" fill="none" '
      'stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>')
NO = ('<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" fill="none" '
      'stroke="#fff" stroke-width="3" stroke-linecap="round"/></svg>')
DASH = ('<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><path d="M5 10h10" stroke="#fff" '
        'stroke-width="3" stroke-linecap="round"/></svg>')


# ------------------------------------------------------------------ small helpers
def _e(s):
    return html.escape(str(s), quote=True)


def money(v):
    return ("+$" if v >= 0 else "−$") + format(abs(round(v)), ",")


def _axis_money(v):
    return "$0" if v == 0 else ("$" if v > 0 else "−$") + format(abs(round(v)), ",")


def _num(v):
    return format(round(v), ",")


def hhmm(m):
    h, mi = divmod(int(round(m)), 60)
    ap = "pm" if h >= 12 else "am"
    h = h - 12 if h > 12 else h
    return "%d:%02d %s" % (h, mi, ap)


def _text(x, y, s, anchor="start", cls=""):
    return '<text x="%.1f" y="%.1f" text-anchor="%s"%s>%s</text>' % (x, y, anchor, ' class="%s"' % cls if cls else "", _e(s))


def _line(x1, x2, y1, y2, cls, extra=""):
    return '<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" class="%s"%s/>' % (x1, x2, y1, y2, cls, extra)


def _hit(a, b, top, h, tip, cx):
    return '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" class="hit" data-tip="%s" data-cx="%.1f"/>' % (
        a, top, max(0.5, b - a), h, _e(tip), cx)


def _tile(k, v, s=""):
    return '<div class="tile"><div class="k">%s</div><div class="v">%s</div><div class="s">%s</div></div>' % (
        _e(k), _e(v), _e(s) if s else "&nbsp;")


def _legend(items):
    return '<div class="legend">%s</div>' % "".join('<span><i style="%s"></i>%s</span>' % (st, _e(t)) for st, t in items)


# ------------------------------------------------------------------ 1 money
def _cum_svg(M):
    W, H, L, R, T, B = 400, 210, 74, 14, 14, 34
    days = M["days"]
    o = ['<svg viewBox="0 0 %d %d" role="img" aria-label="Running practice profit by day">' % (W, H)]
    if len(days) < 2:
        return o[0] + _text(W / 2, H / 2, "Chart starts after two nights", "middle") + "</svg>"
    cum, run = [], 0.0
    for r in days:
        run += r["pl"]
        cum.append(run)
    lo, hi = min(0.0, min(cum)), max(0.0, max(cum))
    pad = max(50.0, (hi - lo) * 0.12)
    y0, y1 = lo - pad, hi + pad
    n = len(days)

    def x(i):
        return L + (W - L - R) * i / (n - 1)

    def y(v):
        return T + (H - T - B) * (1 - (v - y0) / (y1 - y0))

    step = next((s for s in (100, 250, 500, 1000, 2500, 5000, 10000, 25000, 50000) if (y1 - y0) / s <= 4), 100000)
    v = math.ceil(y0 / step) * step
    while v <= y1:
        o.append(_line(L, W - R, y(v), y(v), "s-ink2" if v == 0 else "s-grid", ' stroke-width="%s"' % (1.5 if v == 0 else 1)))
        o.append(_text(L - 8, y(v) + 5, _axis_money(v), "end"))
        v += step
    col = "gain" if run >= 0 else "loss"
    pts = " ".join("L%.1f %.1f" % (x(i), y(c)) for i, c in enumerate(cum))
    o.append('<path d="M%.1f %.1f %s L%.1f %.1f Z" class="f-%s" opacity=".12"/>' % (x(0), y(0), pts, x(n - 1), y(0), col))
    o.append('<path d="M%s" class="s-%s" fill="none" stroke-width="2.5" stroke-linejoin="round"/>' % (pts[1:], col))
    for i in sorted({0, (n - 1) // 2, n - 1}):
        o.append(_text(x(i), H - 10, days[i]["d"], "start" if i == 0 else "end" if i == n - 1 else "middle"))
    o.append(_line(0, 0, T, H - B, "cross s-ink2", ' opacity="0"'))
    r = 3 if n > 40 else 5
    for i, c in enumerate(cum):
        o.append('<circle cx="%.1f" cy="%.1f" r="%d" class="f-%s s-card" stroke-width="2"/>' % (
            x(i), y(c), r, "gain" if days[i]["pl"] >= 0 else "loss"))
    half = (x(1) - x(0)) / 2
    for i, c in enumerate(cum):
        d = days[i]
        tip = "<b>%s</b><br>%s%s (%d trades)<br>Running total: %s" % (
            _e(d["d"]), "Those two days: " if d.get("seed") else "That day: ", money(d["pl"]), d["n"], money(c))
        o.append(_hit(max(L, x(i) - half), min(W - R, x(i) + half), T, H - T - B, tip, x(i)))
    return "".join(o) + "</svg>"


# ------------------------------------------------------------------ kit sections (2026-12-04)
# The two charts keep their own SVG (tap-for-numbers rects); SC_CSS maps their classes onto the shared kit colours.
SC_CSS = """
.sc svg{overflow:hidden}.sc svg text{font:12px -apple-system,Segoe UI,Roboto,Arial,sans-serif;fill:var(--mut)}
.sc .s-grid{stroke:var(--rule)}.sc .s-ink2{stroke:var(--mut)}.sc .f-band{fill:var(--b);opacity:.12}
.sc .s-price{stroke:var(--b)}.sc .f-price{fill:var(--b)}.sc .f-gain{fill:var(--g)}.sc .f-loss{fill:var(--r)}
.sc .s-gain{stroke:var(--g)}.sc .s-loss{stroke:var(--r)}.sc .s-card{stroke:var(--bg)}.sc .hit{fill:transparent}
.sc text.lab{fill:var(--ink);font-weight:700}
#tip{position:fixed;display:none;z-index:9;background:var(--card);border:1px solid var(--rule);border-radius:8px;
padding:6px 8px;font-size:12px;max-width:240px}
"""


def _sec_money(D):
    from trading_intel import report_style as rs

    M = D["money"]
    leg = _legend([("width:22px;height:3px;background:var(--g)", "Running total"),
                   ("width:10px;height:10px;border-radius:50%;background:var(--g)", "Up day"),
                   ("width:10px;height:10px;border-radius:50%;background:var(--r)", "Down day")])
    return rs.section("Is it making money?", "Practice trades that follow the map's rules, every day since %s · %d "
                      "trades. Paper: 1 contract each, real bid/ask, no real money." % (D["since"], M["n"]),
                      '<div class="sc">%s</div>%s' % (_cum_svg(M), leg))


def _sec_strats(M):
    from trading_intel import report_style as rs

    S = M["strats"]
    items, texts, sub = [], [], []
    for s in S:
        items.append((s["name"], float(s["pl"]), ""))
        texts.append(money(s["pl"]))
        bits = ["%d trades" % s["n"]]
        if s["win"] is not None:
            bits.append("wins %d%%" % s["win"])
        if s["avg"] is not None:
            bits.append("avg " + money(s["avg"]))
        if s["few"]:
            bits.append("few trades so far")
        sub.append(("▲" if s["pl"] >= 0 else "▼", "g" if s["pl"] >= 0 else "r", s["name"],
                    "%s · %s" % (s["sub"], " · ".join(bits))))
    if not items:
        return ""
    return rs.section("Which trades make money?", "Seven fixed trade rules, best at the top. Green made money, red lost.",
                      rs.diverge(items, lab_w=150, texts=texts) + rs.details("What each rule is", rs.rows(sub)))


def _sec_signals(D):
    from trading_intel import report_style as rs

    mn = D["min_nights"]
    out = []
    for st, ic, c, label in (("gain", "✓", "g", "Working"), ("wait", "⏳", "a", "Too early to tell"),
                             ("loss", "✕", "r", "Not working")):
        lst = [s for s in D["signals"] if s["st"] == st]
        if not lst:
            continue
        out.append('<p class="cap" style="margin:8px 0 2px">%s %s · %d signal%s</p>' % (
            ic, label, len(lst), "s" if len(lst) > 1 else ""))
        for s in lst:
            pct = s["kind"] == "pct"
            unit = "%" if pct else " pts"
            bars = rs.hbars([("Map", s["map"], c if st != "wait" else "b",
                              "–" if s["map"] is None else "%s%s" % (s["map"], unit)),
                             (s["baseName"], s["base"], "n", "–" if s["base"] is None else "%s%s" % (s["base"], unit))],
                            lab_w=140)
            lean = ('<div class="t" style="font-size:12px">%s</div>' % _e(s["lean_text"])
                    if st == "wait" and s.get("lean_text") else "")
            out.append('<div class="card"><b>%s</b> <span class="cap">%s</span>%s%s<div class="cap">%s</div></div>' % (
                _e(s["name"]), _e(s["what"]), bars, lean, _e(s["foot"])))
    return rs.section("Which map signals work?", "Each signal against a simple guess anyone could make. Working = beats "
                      "it over %d+ nights; too early = fewer nights or too close to call." % mn, "".join(out))


# ------------------------------------------------------------------ 4 today
def _day_svg(T):
    P = T["path"]
    W, H, L, R, Tp, B = 400, 300, 56, 74, 14, 34
    ys = [p[1] for p in P] + list(T["band"] or []) + [v for v in (T["ceiling"], T["floor"]) if v is not None]
    lo, hi = min(ys) - 5, max(ys) + 5
    m0, m1 = min(570, P[0][0]), max(960, P[-1][0])

    def x(m):
        return L + (W - L - R) * (m - m0) / (m1 - m0)

    def y(v):
        return Tp + (H - Tp - B) * (1 - (v - lo) / (hi - lo))

    def p_at(m):
        best = P[0][1]
        for t, s in P:
            if t > m:
                break
            best = s
        return best

    o = ['<svg viewBox="0 0 %d %d" role="img" aria-label="SPX price today with the map\'s levels">' % (W, H)]
    if T["band"]:
        b0, b1 = T["band"]
        o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" class="f-band" opacity=".6"/>' % (L, y(b1), W - L - R, y(b0) - y(b1)))
    step = next((s for s in (5, 10, 20, 25, 50, 100) if (hi - lo) / s <= 7), 200)
    v = math.ceil(lo / step) * step
    while v <= hi:
        o.append(_line(L, W - R, y(v), y(v), "s-grid"))
        o.append(_text(L - 6, y(v) + 5, _num(v), "end"))
        v += step
    for v, lab in ((T["ceiling"], "Ceiling"), (T["floor"], "Floor")):
        if v is not None:
            o.append(_line(L, W - R, y(v), y(v), "s-ink2", ' stroke-width="2" stroke-dasharray="7 5"'))
            o.append(_text(W - R + 6, y(v) + 5, lab, cls="lab"))
    for m in (600, 720, 840, 960):                    # 10 am, 12 pm, 2 pm, 4 pm: short labels that fit a phone
        if m0 <= m <= m1:
            o.append(_text(x(m), H - 10, hhmm(m).replace(":00", ""), "end" if m == m1 else "middle"))
    o.append('<path d="%s" class="s-price" fill="none" stroke-width="2.2" stroke-linejoin="round"/>' % " ".join(
        ("L" if i else "M") + "%.1f %.1f" % (x(t), y(s)) for i, (t, s) in enumerate(P)))
    o.append('<circle cx="%.1f" cy="%.1f" r="5" class="f-price"/>' % (x(P[-1][0]), y(P[-1][1])))
    for t in T["trades"]:
        o.append('<circle cx="%.1f" cy="%.1f" r="7" class="f-%s s-card" stroke-width="2.5"/>' % (
            x(t["t"]), y(t["spot"] if t.get("spot") is not None else p_at(t["t"])), "gain" if t["pl"] >= 0 else "loss"))
    o.append(_line(0, 0, Tp, H - B, "cross s-ink2", ' opacity="0"'))
    for m in range(int(m0), int(m1) + 1, 5):
        tip = "<b>%s</b> · SPX %.1f" % (hhmm(m), p_at(m))
        for t in T["trades"]:
            if abs(t["t"] - m) <= 4:
                tip += "<br>%s %s · %s" % ("✓ Won" if t["pl"] >= 0 else "✕ Lost", money(t["pl"]), _e(t["name"]))
        o.append(_hit(max(L, x(m - 2.5)), min(W - R, x(m + 2.5)), Tp, H - Tp - B, tip, x(m)))
    return "".join(o) + "</svg>"


def _sec_today(T):
    from trading_intel import report_style as rs

    tiles = ('<div class="minis"><div class="mini"><div class="t">Moved, low to high</div><div class="v">%s</div></div>'
             '<div class="mini"><div class="t">Options expected</div><div class="v">%s</div></div></div>') % (
        "–" if T["moved"] is None else "%d pts" % round(T["moved"]),
        "–" if T["expected"] is None else "±%d pts" % round(T["expected"]))
    if T["checks"]:
        checks = rs.rows(("✓" if c["ok"] is True else "✕" if c["ok"] is False else "–",
                          "g" if c["ok"] is True else "r" if c["ok"] is False else "n",
                          c["title"], c["text"]) for c in T["checks"])
    else:
        checks = '<p class="cap">No checks today.</p>'
    if len(T["path"]) < 5:
        chart = '<p class="cap">No price chart for today.</p>'
    else:
        chart = '<div class="sc">%s</div>' % _day_svg(T) + _legend([
            ("width:22px;height:3px;background:var(--b)", "SPX"),
            ("width:18px;height:12px;background:var(--b);opacity:.2", "Morning close range"),
            ("width:22px;border-top:3px dashed var(--mut)", "Ceiling / floor"),
            ("width:10px;height:10px;border-radius:50%;background:var(--g)", "Trade won"),
            ("width:10px;height:10px;border-radius:50%;background:var(--r)", "Trade lost")])
    return rs.section("Today", "SPX with the map's levels; dots are the practice trades.", chart + tiles + checks)


# ------------------------------------------------------------------ page
def render(D):
    """2026-12-04: the standard report look (trading_intel/report_style.py)."""
    from trading_intel import report_style as rs

    M, T = D["money"], D["today"]
    tot = M["total"]
    word, c = (("Up overall", "g") if tot > 0 else ("Down overall", "r") if tot < 0 else ("Flat so far", "n"))
    if M["nights"] < D["min_nights"]:
        word += " (early days)"
    tp = M["today_pl"]
    tiles = [(money(tot), "since %s" % D["since"]),
             ("–" if tp is None else money(tp), "today" + ("" if tp is None else " · %d trades" % M["today_n"])),
             ("%d/%d" % (M["up_nights"], M["nights"]), "up nights"),
             ("–" if T["close"] is None else _num(T["close"]),
              "SPX close" + ("" if T["chg_pct"] is None else " %+.1f%%" % T["chg_pct"]))]
    hero = rs.hero("SPX map · nightly scorecard · %s" % D["label"], "Is the map making money? %s." % word, tiles,
                   (("Account %+.1f%% %s" % (M["pct"], BOOK_LABEL)) if M["pct"] is not None else word, c))
    gl = rs.details("What the words mean", rs.rows(("•", "n", a, b) for a, b in GLOSSARY))
    secs = ["<style>%s</style>" % SC_CSS, _sec_money(D), _sec_today(T), _sec_strats(M), _sec_signals(D),
            rs.section("Words", "", gl)]
    foot = ("Practice results on real prices, not advice. Open in a browser and tap a chart for exact numbers."
            '<div id="tip"></div><script>%s</script>' % JS)
    return rs.page("SPX Map Scorecard · " + D["label"], hero, secs, foot)


JS = """
(function(){var tip=document.getElementById("tip");if(!tip||!document.addEventListener)return;
function hide(){tip.style.display="none";var c=document.querySelectorAll(".cross");for(var i=0;i<c.length;i++)c[i].setAttribute("opacity","0");}
function show(t,e){var cx=t.getAttribute("data-cx");if(cx!==null){var s=t.closest("svg"),c=s&&s.querySelector(".cross");
  if(c){c.setAttribute("x1",cx);c.setAttribute("x2",cx);c.setAttribute("opacity",".6");}}
  tip.innerHTML=t.getAttribute("data-tip");tip.style.display="block";var w=tip.offsetWidth,h=tip.offsetHeight,L=e.clientX+14,T=e.clientY-h-12;
  if(L+w>innerWidth-8)L=e.clientX-w-14;if(L<8)L=8;if(T<8)T=e.clientY+16;tip.style.left=L+"px";tip.style.top=T+"px";}
function on(e){var t=e.target&&e.target.closest?e.target.closest("[data-tip]"):null;if(t)show(t,e);else hide();}
document.addEventListener("pointermove",on);document.addEventListener("pointerdown",on);})();
"""
