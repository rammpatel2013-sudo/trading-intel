"""safety_page.py - created 2026-12-03. "How safe to trade?" page -> scripts/cvxmap/data/safety.html (:8899/safety.html).

Mithil 12/03: market healing + SPX 0DTE + week swing in one visual page, read in under a minute. Data from
trading_intel/market/trade_safety.py (DB only). Phone rule: every number and chart is written into the HTML (inline
SVG, no scripts), no sideways scroll at 390 px, light + dark. Wide screens: three columns, one screen.
Descriptor only (rule 4).

    python scripts/safety_page.py [--out PATH] [--telegram]
DSM: step on "TI compass late" (18:50), after equity_daily / breadth / squeezemetrics have run (and macro_series, 12/10).
"""
from __future__ import annotations

import argparse
import html
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trading_intel.report_pages import turn_watch_card  # noqa: E402

OUT = ROOT / "scripts" / "cvxmap" / "data" / "safety.html"
COL = {"g": "var(--g)", "a": "var(--a)", "r": "var(--r)", "n": "var(--n)"}
WORD = {"g": "GREEN", "a": "AMBER", "r": "RED", "n": "NO DATA"}
e = html.escape

CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#15181c;--mut:#454c55;--line:#e3e5e8;--g:#14935a;--a:#c98200;--r:#d23b3b;--n:#8a919a;
--gs:rgba(20,147,90,.13);--rs:rgba(210,59,59,.12);--as:rgba(212,138,0,.15);--ns:rgba(138,145,154,.15)}
@media(prefers-color-scheme:dark){:root{--bg:#0f1216;--card:#171b21;--ink:#eef1f4;--mut:#b9c1ca;--line:#2a3038;
--gs:rgba(20,147,90,.24);--rs:rgba(210,59,59,.24);--as:rgba(212,138,0,.24);--ns:rgba(138,145,154,.22)}}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.4 -apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:1500px;margin:0 auto;padding:12px 14px 30px}
h1{font-size:26px;margin:2px 0}.sub{color:var(--mut);font-size:15px;margin-bottom:10px}
h2{font-size:18px;margin:14px 0 6px}.note{color:var(--mut);font-size:14px;margin-top:6px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 12px;margin-bottom:8px}
.cols{display:grid;grid-template-columns:minmax(0,1fr);gap:0 14px}
.vg3{display:grid;grid-template-columns:minmax(0,1fr);gap:8px}
@media(min-width:640px){.vg3{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(min-width:900px){.cols{grid-template-columns:repeat(2,minmax(0,1fr))}.cols h2:first-child{margin-top:8px}}
@media(min-width:1400px){.cols{grid-template-columns:repeat(4,minmax(0,1fr))}main{padding-top:6px;max-width:1900px}body{font-size:15px}
h1{font-size:22px;display:inline}.sub{display:inline;margin-left:10px}.vg3{margin-top:6px}.v{padding:6px 12px}.vw{font-size:20px;display:inline;margin-right:8px}
.vh{display:inline;font-size:17px}.vs{font-size:14px}h2{font-size:17px;margin:8px 0 4px}.card{padding:8px 10px;margin-bottom:6px}
.ck{padding:4px 0}.cx{font-size:13px}.lad svg{max-height:330px}.row{padding:3px 0}.cal{padding:3px 0}.note{font-size:13px}.br{margin:3px 0}}
.v{border-radius:14px;padding:10px 14px;border:2px solid}.vg{background:var(--gs);border-color:var(--g)}
.va{background:var(--as);border-color:var(--a)}.vr{background:var(--rs);border-color:var(--r)}.vn{background:var(--ns);border-color:var(--n)}
.vk{font-size:14px;color:var(--mut);font-weight:600}.vw{font-size:26px;font-weight:800;line-height:1.1}
.vg .vw{color:var(--g)}.va .vw{color:var(--a)}.vr .vw{color:var(--r)}.vn .vw{color:var(--n)}
.vh{font-weight:700;font-size:18px}.vs{font-size:15px;color:var(--mut)}
.ck{display:grid;grid-template-columns:14px minmax(0,1fr) auto;column-gap:8px;padding:7px 0;border-bottom:1px solid var(--line)}
.ck:last-child{border:0}.ck i,.row i,.cal i{width:13px;height:13px;border-radius:50%;margin-top:4px;display:block}
.cn{font-weight:700}.cv{font-weight:700;text-align:right}.cx{grid-column:2/4;font-size:14px;color:var(--mut)}
.row{display:grid;grid-template-columns:14px minmax(0,1fr);gap:8px;padding:5px 0}
.cal{display:grid;grid-template-columns:14px 82px minmax(0,1fr);gap:8px;padding:5px 0;border-bottom:1px solid var(--line)}
.cal:last-child{border:0}.cd{font-weight:700;white-space:nowrap}
.br{margin:5px 0;display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:8px;align-items:center}
.bl{font-size:15px;margin-bottom:3px}.br .bl{font-size:14px;margin:0}.bt{display:flex;align-items:center;gap:6px}
.bf{height:18px;border-radius:5px;min-width:4px}.bn{background:var(--n);opacity:.55}.bh{background:var(--r)}
.bt span{font-weight:700;font-size:15px}
svg text{fill:var(--ink)}.p{font-weight:700}.l{font-size:15px}.zt{font-size:12px;fill:var(--mut);text-anchor:middle}
.zg{fill:var(--gs)}.zr{fill:var(--rs)}.cone{fill:var(--as);stroke:var(--a)}.lead{stroke:var(--mut);fill:none;stroke-width:1}
line.lk{stroke:var(--r);stroke-width:4}line.ls{stroke:var(--ink);stroke-width:3}line.lu{stroke:var(--g);stroke-width:2}
line.ld{stroke:var(--r);stroke-width:2;stroke-dasharray:4 3}line.lc{stroke:var(--a);stroke-width:2}
.lkt{fill:var(--r)!important;font-weight:800}.lst{font-weight:800}
.grid{stroke:var(--line)}.ax{font-size:13px;fill:var(--mut)!important}.vca{fill:var(--gs)}.vcl{stroke:var(--g);stroke-width:3;fill:none}
.vcd{fill:var(--g)}.vv{font-size:14px;font-weight:700}
.hv{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 14px;margin-bottom:8px}.hv .vw{font-size:24px}
.hg{display:grid;grid-template-columns:minmax(0,1fr);gap:0 14px}
@media(min-width:900px){.hg{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(min-width:1400px){.hg{grid-template-columns:repeat(4,minmax(0,1fr))}}
.hr{display:grid;grid-template-columns:14px minmax(0,1fr) auto;column-gap:8px;padding:7px 0;border-bottom:1px solid var(--line)}
.hr:last-child{border:0}.hr i{width:13px;height:13px;border-radius:50%;margin-top:4px;display:block}
.hn{font-weight:700}.hw{font-weight:800;font-size:15px;white-space:nowrap}.hx{grid-column:2/4;font-size:14px}
.hval{grid-column:2/4;font-size:15px}.hneed{grid-column:2/4;font-size:14px;color:var(--r);font-weight:600}
.hpl{grid-column:2/4;font-size:14px;color:var(--mut)}.up{color:var(--g)}.dn{color:var(--r)}.fl{color:var(--mut)}
.tag{display:inline-block;font-size:12px;font-weight:700;border-radius:6px;padding:0 6px;margin-left:6px;background:var(--as);color:var(--ink)}
.old{background:var(--ns)}.stale{opacity:.55}
.xs{grid-column:2/4;font-size:14px}.xok{color:var(--g);font-weight:800}.xbad{color:var(--r);font-weight:800}
.mk{font-weight:800;margin-left:4px}.fl2{margin:4px 0;font-size:15px}
.rc{display:grid;grid-template-columns:minmax(0,1fr);gap:0 14px}
@media(min-width:900px){.rc{grid-template-columns:repeat(3,minmax(0,1fr))}}
.rg{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:8px 0}
@media(min-width:900px){.rg{grid-template-columns:repeat(4,minmax(0,1fr))}}
.pl{border-radius:12px;padding:8px 10px;border:2px solid}.pl .pn{font-size:14px;color:var(--mut);font-weight:600}
.pl .pw{font-size:20px;font-weight:800}.pl .px{font-size:13px;color:var(--mut)}
.ix{display:grid;grid-template-columns:minmax(0,1fr);gap:4px;padding:7px 0;border-bottom:1px solid var(--line)}
.ix:last-child{border:0}.chips{display:flex;flex-wrap:wrap;gap:5px}
.chip{font-weight:800;font-size:15px;border-radius:7px;padding:2px 9px;color:#fff}
.cg{background:var(--g)}.cr{background:var(--r)}.cn2{background:var(--n)}
.lg{display:grid;grid-template-columns:52px 70px minmax(0,1fr);gap:6px;padding:4px 0;border-bottom:1px solid var(--line);font-size:15px}
.lg:last-child{border:0}
"""


def _md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}" if d and len(d) >= 10 else (d or "")


def ladder_svg(lv: list[dict], key: float | None) -> str:
    if not lv:
        return '<div class="note">No level data.</div>'
    W, H, top, bot, ax = 380, 380, 16, 364, 34
    ps = [x["p"] for x in lv]
    lo, hi = min(ps) - 30, max(ps) + 30
    y = lambda p: bot - (p - lo) / (hi - lo) * (bot - top)  # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="SPX levels">']
    if key is not None and lo < key < hi:
        out.append(f'<rect x="{ax}" y="{top}" width="16" height="{y(key) - top:.0f}" class="zg"/>')
        out.append(f'<rect x="{ax}" y="{y(key):.0f}" width="16" height="{bot - y(key):.0f}" class="zr"/>')
        if y(key) - top > 120:
            m = (top + y(key)) / 2
            out.append(f'<text x="{ax + 8}" y="{m:.0f}" class="zt" transform="rotate(-90 {ax + 8} {m:.0f})">LONG γ · calmer</text>')
        if bot - y(key) > 140:
            m = (bot + y(key)) / 2
            out.append(f'<text x="{ax + 8}" y="{m:.0f}" class="zt" transform="rotate(-90 {ax + 8} {m:.0f})">SHORT γ · moves run</text>')
    cone = [x["p"] for x in lv if x["kind"] == "cone"]
    if len(cone) == 2:
        out.append(f'<rect x="{ax + 22}" y="{y(max(cone)):.0f}" width="8" height="{y(min(cone)) - y(max(cone)):.0f}" rx="4" class="cone"/>')
    ys, last = [], -99.0
    for x in lv:
        v = max(y(x["p"]), last + 22)
        ys.append(v)
        last = v
    if ys and ys[-1] > bot:
        ys = [v - (ys[-1] - bot) for v in ys]
    for x, ly in zip(lv, ys):
        py = y(x["p"])
        cls = {"key": "lk", "spot": "ls", "up": "lu", "down": "ld", "cone": "lc"}[x["kind"]]
        out.append(f'<line x1="{ax - 10}" x2="{ax + 34}" y1="{py:.1f}" y2="{py:.1f}" class="{cls}"/>')
        out.append(f'<path d="M{ax + 36},{py:.1f} L{ax + 46},{ly:.1f} L{ax + 52},{ly:.1f}" class="lead"/>')
        out.append(f'<text x="{ax + 56}" y="{ly + 5:.1f}" class="l {cls}t"><tspan class="p">{x["p"]:,}</tspan>  {e(x["label"])}</text>')
    out.append("</svg>")
    return "".join(out)


def vc_svg(path: list[dict]) -> str:
    if len(path) < 2:
        return '<div class="note">No vol-control path.</div>'
    pts = [(p["d"], 100 * float(p["x"])) for p in path]
    W, H, l, r, t, b = 380, 170, 40, 26, 22, 140
    n = len(pts)
    vmax = max(60.0, max(v for _, v in pts) + 5)
    vmin = min(20.0, min(v for _, v in pts) - 5)
    x = lambda i: l + i * (W - l - r) / (n - 1)  # noqa: E731
    y = lambda v: b - (v - vmin) / (vmax - vmin) * (b - t)  # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Vol-control exposure path">']
    for g in range(int(vmin // 20 * 20), int(vmax) + 1, 20):
        if vmin <= g <= vmax:
            out.append(f'<line x1="{l}" x2="{W - r}" y1="{y(g):.0f}" y2="{y(g):.0f}" class="grid"/>')
            out.append(f'<text x="{l - 4}" y="{y(g) + 5:.0f}" text-anchor="end" class="ax">{g}%</text>')
    line = " ".join(f"{'M' if i == 0 else 'L'}{x(i):.1f},{y(v):.1f}" for i, (_, v) in enumerate(pts))
    out.append(f'<path d="{line} L{x(n - 1):.1f},{b} L{x(0):.1f},{b} Z" class="vca"/><path d="{line}" class="vcl"/>')
    # mark start, the biggest one-day steps (up to 2) and the end
    jumps = sorted(range(1, n), key=lambda i: pts[i][1] - pts[i - 1][1], reverse=True)[:2]
    marks = sorted({0, n - 1, *jumps})
    for i in marks:
        anc = "start" if i == 0 else "end" if i == n - 1 else "middle"
        d, v = pts[i]
        vy = y(v) + 22 if i == 0 else y(v) - 9
        out.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="4" class="vcd"/>')
        out.append(f'<text x="{x(i):.1f}" y="{vy:.1f}" text-anchor="{anc}" class="vv">{v:.0f}%{" now" if i == 0 else ""}</text>')
        if i:
            out.append(f'<text x="{x(i):.1f}" y="{b + 20}" text-anchor="{anc}" class="ax">{_md(d)}</text>')
    out.append("</svg>")
    return "".join(out)


def _bars(rows: list) -> str:
    return "".join(f'<div class="br"><div class="bl">{e(lab)}</div><div class="bt"><div class="bf {"bh" if now else "bn"}" '
                   f'style="width:{v * 0.7:.0f}%"></div><span>{v}%{" now" if now else ""}</span></div></div>' for lab, v, now in rows)


def _rows(items: list[dict]) -> str:
    return "".join(f'<div class="row"><i style="background:{COL[x["c"]]}"></i><div><b>{e(x["k"])}</b> — {e(x["t"])}</div></div>'
                   for x in items) or '<div class="note">No data.</div>'


ARROW = {"up": ('<span class="up">▲ better</span>'), "down": ('<span class="dn">▼ worse</span>'),
         "flat": ('<span class="fl">● same</span>')}


def _lights(ls: list | None) -> str:
    """2026-12-10: small lights for a multi-rule row (Titanic): red = that rule is on (warning), green = off."""
    if not ls:
        return ""
    return ('<div class="hval">' + "".join(
        f'<span style="display:inline-block;margin:2px 12px 2px 0;font-weight:600">'
        f'<b style="display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:5px;'
        f'vertical-align:-1px;background:{COL["r" if x["on"] else "g"]}"></b>{e(x["k"])}</span>' for x in ls) + "</div>")


def heal_html(hb: dict | None) -> str:
    """2026-12-10: the market repair checklist - verdict line + four group cards, one row per check."""
    if not hb:
        return ""
    groups = []
    for g in hb["groups"]:
        rows = []
        for r in g["rows"]:
            c = "n" if r["ok"] is None or r["stale"] else ("g" if r["ok"] else "r")
            word = "OLD DATA" if r["stale"] else {"g": "PASS", "r": "FAIL", "n": "NO DATA"}[c]
            tags = (f'<span class="tag">{e(r["note"])}</span>' if r.get("note") else "")
            tags += (f'<span class="tag old">data {e(r["when"])}</span>' if r["stale"] else "")
            rows.append(
                f'<div class="hr{" stale" if r["stale"] else ""}"><i style="background:{COL[c]}"></i>'
                f'<div class="hn">{e(r["name"])}{tags}</div><div class="hw" style="color:{COL[c]}">{word}</div>'
                f'<div class="hval">{e(r["val"])} {ARROW.get(r.get("arrow") or "", "")}</div>'
                + _lights(r.get("lights"))
                + (f'<div class="hneed">Needs: {e(r["need"])}</div>' if r.get("need") and r["ok"] is False else "")
                + (f'<div class="hpl">{e(r["plain"])}</div>' if r.get("plain") else "") + "</div>")
        groups.append(f'<div><h2>{e(g["name"])} <span class="vk">{g["pass"]} of {g["n"]} pass</span></h2>'
                      f'<div class="card">{"".join(rows)}</div></div>')
    c = hb["color"]
    old = f' · old data: {e(", ".join(hb["stale"]))}' if hb.get("stale") else ""
    return (f'<h2 style="margin-top:16px">Market repair checklist</h2>'
            f'<div class="v v{c} hv"><span class="vw">{e(hb["head"])}</span>'
            f'<span class="vh">{hb["pass"]} of {hb["n"]} pass · indexes in uptrend {hb["four_index"]} of 4</span>'
            f'<span class="vs">data {e(_md(hb.get("ref_date") or ""))}{old}</span></div>'
            f'<div class="hg">{"".join(groups)}</div>'
            '<div class="note">Arrows compare with the last session. Stockbee and highs/lows use the S&amp;P 1500; '
            'NYMO and NASI are our own McClellan numbers from every NYSE and Nasdaq common stock (levels differ a little '
            'from the official ones, the direction is what counts). The Titanic row uses every NYSE common stock and is not '
            'counted in the score. RSP stands in for the TC2000 T1+T2 index. Slopes in % per day. Thresholds v1.</div>')


PCOL = {1: "g", 0: "a", -1: "r", None: "n"}
EVW = {"watch": "fear spike seen", "wait": "still falling", "buy": "bounce confirmed", "cut": "failed, fear again",
       "done": "trade done", "expire": "timed out"}


def regime_html(r: dict | None) -> str:
    """2026-12-21: market regime score (credit / gamma / breadth / vol) + moving-average chips + bounce log."""
    if not r:
        return ""
    sc = r["score"]
    c = "g" if sc >= 3 else "r" if sc <= -3 else "a"
    pills = "".join(
        f'<div class="pl v{PCOL[p["v"]]}"><div class="pn">{e(p["name"])}</div>'
        f'<div class="pw" style="color:{COL[PCOL[p["v"]]]}">{e(p["word"])}</div><div class="px">{e(p["why"])}</div></div>'
        for p in r["pillars"])
    idx = []
    for x in r["indexes"]:
        ch = "".join(f'<span class="chip {"cn2" if k["above"] is None else "cg" if k["above"] else "cr"}">{e(k["k"])}</span>'
                     for k in x["chips"])
        w, g = x["weekly"], x["golden"]
        wl = ("weekly 8/21 " + ("uptrend" if w["up"] else "downtrend") + (f' since {_md(w["since"])}' if w["since"] else "")
              if w["up"] is not None else "weekly 8/21 n/a")
        gl = ("50-day " + ("above" if g["up"] else "below") + " 200-day" + (f' since {_md(g["since"])}' if g["since"] else "")
              if g["up"] is not None else "")
        idx.append(f'<div class="ix"><div><b>{e(x["sym"])}</b> {x["close"]:,.2f} · {x["n_above"]} of 5 lines under price</div>'
                   f'<div class="chips">{ch}</div><div class="note" style="margin:0">{e(wl)}{" · " + e(gl) if gl else ""}</div></div>')
    secs = "".join(f'<span class="chip {"cg" if x["above50"] else "cr"}" title="{e(x["name"])}">{e(x["sym"])}</span>'
                   for x in r["sectors"])
    ctx = "".join(f'<div class="hr"><i style="background:{COL[x["c"]]}"></i><div class="hn">{e(x["name"])}</div><div></div>'
                  f'<div class="hval">{e(x["val"])}</div><div class="hpl">{e(x["plain"])}</div></div>' for x in r["context"])
    lg = "".join(f'<div class="lg"><b>{e(_md(x["day"]))}</b><span>{e(x["event"].upper())}</span>'
                 f'<span>{e(EVW.get(x["event"], ""))} · SPX {x["close"]:,.0f}'
                 + (f' · {x["result"]:+.1f}%' if x.get("result") is not None else "") + "</span></div>"
                 for x in reversed(r.get("bounce_log") or []))
    lg = lg or '<div class="note">No bounce attempt in the last few weeks.</div>'
    return (f'<h2 style="margin-top:14px">Market regime</h2>'
            f'<div class="v v{c} hv"><span class="vw">{f"{sc:+d}" if sc else "0"} {e(r["label"])}</span>'
            f'<span class="vh">score −4 to +4 · {r["n"]} of 4 pillars with data</span>'
            f'<span class="vs">close of {e(_md(r.get("day") or ""))}</span></div>'
            f'<div class="rg">{pills}</div>'
            f'<div class="rc"><div><h2>Indexes vs their lines</h2><div class="card">{"".join(idx)}'
            '<div class="note">Boxes = daily 8 and 21 EMA, 50 / 100 / 200 SMA. Green = price above that line.</div></div></div>'
            f'<div><h2>Sectors vs 50-day</h2><div class="card"><div class="chips">{secs}</div>'
            f'<div class="note">{e(r["sector_line"])}.</div></div>'
            f'<h2>Bounce log (SPX bottom watch)</h2><div class="card">{lg}</div></div>'
            f'<div><h2>Behind the score</h2><div class="card">{ctx or "<div class=note>No context data.</div>"}</div></div></div>'
            '<div class="note">Pillar rules v1 (12/21, not back-tested): credit = HYG/IEF vs its 21- and 50-day lines; '
            'gamma = price vs the all-expiry flip on SPX, SPY and QQQ; breadth = % of S&amp;P stocks above the 50-day '
            '(55 / 45); vol = VIX/VIX3M (0.90 / 1.00) and VVIX (105 / 115). The rows under "Behind the score" do not change it.</div>')


def gate_html(g: dict | None) -> str:
    """2026-12-10: Swing Go/No-Go (trading_intel/market/swing_gate.py) - verdict, the five recession checks + trend with
    their cross-check marks (✱ agrees with a second number, ⚠ differs), and the back-test odds."""
    if not g:
        return ""
    rows = []
    br = g.get("breadth_row")   # 2026-12-19 equal-weight breadth (RSP + QQEW vs 200-day), can turn GO into SMALL
    for r in [*g["rows"], g["trend_row"], *([br] if br else [])]:
        is_trend = r["key"] == "T1"
        if r["on"] is None or r["stale"]:
            c = "n"
            word = "OLD DATA" if r["stale"] else "NO DATA"
        elif r["key"] == "B1":
            c, word = ("g", "BROAD") if r["on"] else ("a", "NARROW")
        elif is_trend:
            c, word = ("g", "UP") if r["on"] else ("r", "DOWN")
        else:
            c, word = ("r", "FIRES") if r["on"] else ("g", "CALM")
        xs = r.get("xc") or []
        mark = ('<span class="mk xbad">⚠</span>' if any(x["ok"] is False for x in xs) else
                '<span class="mk xok">✱</span>' if xs and all(x["ok"] for x in xs) else "")
        tags = f'<span class="tag old">data {e(_md(r["asof"] or ""))}</span>' if r["stale"] else ""
        xl = "".join(
            f'<div class="xs"><span class="{"xok" if x["ok"] else "xbad"}">{"✱ matches" if x["ok"] else "⚠ differs"}</span> '
            f'{e(x["src"])}: {e(x["val"])}{" (our math check)" if x["kind"] == "math" else ""}</div>' for x in xs)
        if not xs:
            xl = '<div class="xs fl">no second source today</div>'
        rows.append(
            f'<div class="hr{" stale" if r["stale"] else ""}"><i style="background:{COL[c]}"></i>'
            f'<div class="hn">{e(r["name"])}{mark}{tags}</div><div class="hw" style="color:{COL[c]}">{word}</div>'
            f'<div class="hval">{e(r["val"])} <span class="fl">· {e(_md(r["asof"] or ""))}</span></div>'
            + (f'<div class="hpl">{e(r["plain"])}</div>' if r.get("plain") else "")
            + f'<div class="hpl">Rule: {e(r["rule"])}</div>{xl}</div>')
    dx = g.get("dix_row")
    if dx:   # 2026-12-10: display only - SqueezeMetrics' DIX warning, not tested, not in the score
        if dx["on"] is None or dx["stale"]:
            dc, dw = "n", ("OLD DATA" if dx["stale"] else "NO DATA")
        else:
            dc, dw = ("a", "WARNING") if dx["on"] else ("g", "QUIET")
        rows.append(
            f'<div class="hr{" stale" if dx["stale"] else ""}"><i style="background:{COL[dc]}"></i>'
            f'<div class="hn">{e(dx["name"])}<span class="tag old">not tested · not in the score</span></div>'
            f'<div class="hw" style="color:{COL[dc]}">{dw}</div>'
            f'<div class="hval">{e(dx["val"])} <span class="fl">· {e(_md(dx["asof"] or ""))}</span></div>'
            + (f'<div class="hpl">{e(dx["plain"])}</div>' if dx.get("plain") else "")
            + f'<div class="hpl">Rule: {e(dx["rule"])}</div></div>')
    bars = "".join(
        f'<div class="br"><div class="bl">{"<b>" if b["now"] else ""}{e(b["label"])}{" (now)" if b["now"] else ""}'
        f'{"</b>" if b["now"] else ""}<br><span class="fl">median 60-session {b["r60"]:+.1f}%</span></div>'
        f'<div class="bt"><div class="bf {"bh" if b["now"] else "bn"}" '
        f'style="width:{min(b["p60"], 100) * 1.6:.0f}%"></div><span>{b["p60"]:.0f}%</span></div></div>' for b in g["bars"])
    x = g["xc"]
    xline = f'✱ {x["ok"]} cross-checks agree' + (f' · ⚠ {x["bad"]} differ' if x["bad"] else "")
    flips = "".join(f'<div class="fl2">{e(f)}</div>' for f in g["flips"])
    return (f'<h2 style="margin-top:14px">Swing Go/No-Go <span class="vk">rules tested 1988–2026 · {e(xline)}</span></h2>'
            f'<div class="v v{g["c"]} hv"><span class="vw">{e(g["verdict"])}</span><span class="vh">{e(g["head"])}</span>'
            f'<span class="vs">{e(g["sub"])} {e(g["odds_line"])}</span></div>'
            f'<div class="hg"><div><h2>Recession checks + trend + breadth</h2><div class="card">{"".join(rows)}</div></div>'
            f'<div><h2>What history says</h2><div class="card"><div class="bl"><b>Chance of a −10% drop within 60 sessions'
            f'</b> (S&amp;P 500 1988–2026; the “average stock lagging” bar 2008–2026)</div>{bars}<div class="note">{e(g["test_note"])}</div></div>'
            f'<h2>What changes it</h2><div class="card">{flips or "<div class=note>—</div>"}'
            '<div class="note">✱ = a second number agrees (a different publisher or market price, or the publisher’s own '
            'figure vs our math). ⚠ = they disagree: check before trusting that row. FRED data, banked nightly. '
            'Equal-weight breadth (added 12/19): RSP holds every S&amp;P 500 stock at the same weight and QQEW every '
            'Nasdaq-100 stock, so they show how the average stock is doing. When the S&amp;P is above its 200-day but '
            'either fund is under its own, few big stocks are carrying the index and a GO turns into SMALL. A Telegram '
            'line is sent only on the day this flips.</div>'
            '</div></div></div>')


def thrust_html(t: dict | None) -> str:
    """2026-12-21: the top-1,000 breadth line (market/breadth_thrust.py): one row, its line against 700."""
    if not t:
        return ""
    c = {"below": "n", "washout": "r", "low": "r"}.get(t["state"], "g")
    word = {"trigger": "SIGNAL", "above": "ABOVE 700", "below": "NOT YET", "washout": "WASHOUT", "low": "UNDER 300"}[t["state"]]
    v, w, h = t["path"], 260, 54
    lo, hi = min(min(v), 200), max(max(v), 800)
    y = lambda a: h - 4 - (a - lo) / (hi - lo) * (h - 8)  # noqa: E731
    pts = " ".join(f"{i * w / max(len(v) - 1, 1):.1f},{y(a):.1f}" for i, a in enumerate(v))
    ch = (f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="5-day average of rising stocks, last {len(v)} sessions, green dashes = 700, red dashes = 300">'
          f'<line x1="0" x2="{w}" y1="{y(700):.1f}" y2="{y(700):.1f}" stroke="{COL["g"]}" stroke-width="2" stroke-dasharray="6 5"/>'
          f'<line x1="0" x2="{w}" y1="{y(300):.1f}" y2="{y(300):.1f}" stroke="{COL["r"]}" stroke-width="2" stroke-dasharray="6 5"/>'
          f'<polyline points="{pts}" fill="none" stroke="currentColor" stroke-width="2.5"/></svg>')
    last = f' Last signal {e(_md(t["last"].isoformat()))}/{t["last"]:%y}.' if t.get("last") else ""
    last += f' Last washout {e(_md(t["wash"].isoformat()))}/{t["wash"]:%y}.' if t.get("wash") else ""
    return (f'<h2 style="margin-top:14px">Are most big stocks rising?</h2><div class="card"><div class="hr"><i style="background:{COL[c]}"></i>'
            f'<div class="hn">{t["avg"]} of 1,000 (5-day average) · signal 700 · washout 300</div><div class="hw" style="color:{COL[c]}">{word}</div>'
            f'<div class="hval">{t["adv"]} rose on {e(_md(t["day"].isoformat()))}</div><div class="hpl">{e(t["say"])}{last}</div></div>{ch}'
            '<div class="note">From the post you shared 12/21/2026 with Signal Sigma charts. Our test, 15 cases since 2007: a year later the S&amp;P was up '
            '87% of the time (any day 80%); after 4 weeks 60% (any day 65%). <b>Washout</b> (your line): 300 or less with the S&amp;P 5%+ under its '
            'high, 62 cases: up 68% of the time after 4 weeks (any correction day 63%), but 31% fell another 5% on the way, and since 2017 no better '
            'than any correction day. A watch, not a buy. Discord gets a card only on those days.</div></div>')


def render(p: dict) -> str:
    v = "".join(f'<div class="v v{x["c"]}"><div class="vk">{e(x["k"])}</div><div class="vw">{WORD[x["c"]]}</div>'
                f'<div class="vh">{e(x["h"])}</div><div class="vs">{e(x["s"])}</div></div>' for x in p["verdicts"])
    ck = "".join(f'<div class="ck"><i style="background:{COL[x["c"]]}"></i><div class="cn">{e(x["name"])}</div>'
                 f'<div class="cv">{e(x["val"])}</div><div class="cx">{e(x["why"])}</div></div>' for x in p["checklist"])
    cal = "".join(f'<div class="cal"><i style="background:{COL[x["c"]]}"></i><div class="cd">{e(x["label"])}</div>'
                  f'<div>{e(x["text"])}</div></div>' for x in p["calendar"]) or '<div class="note">Nothing in the next 30 days.</div>'
    key = p.get("key")
    spot = p.get("spot")
    keyline = (f"One line decides the week: <b>{key:,.0f}</b> (gamma flip), {abs(spot - key):.0f} pts "
               f"{'under' if spot >= key else 'over'} SPX. Above it moves get faded; below it moves run."
               if key and spot else "")
    miss = [s["name"] for s in p.get("sources") or [] if not s["ok"]]
    c = p["counts"]
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>How safe to trade? {e(str(p.get('asof') or ''))}</title>
<style>{CSS}</style></head><body><main>
<h1>How safe to trade?</h1><div class="sub">Close of {e(str(p.get('asof') or '?'))} · {f'SPX {spot:,.0f}' if spot else 'SPX close not in yet'} · our own data · built {date.today():%m/%d}</div>
<div class="vg3">{v}</div>
{turn_watch_card.safety_html(p["turn"]) if "turn" in p else ""}
{regime_html(p.get("regime"))}
{thrust_html(p.get("thrust"))}
{gate_html(p.get("swing_gate"))}
<div class="cols">
<div><h2>Where SPX sits</h2><div class="card lad">{ladder_svg(p["ladder"], key)}<div class="note">{keyline}</div></div>
<h2>What history says (SPX 1990–2026)</h2><div class="card"><div class="bl"><b>Chance of a 2%+ day in the next 5 sessions</b></div>{_bars(p["hist_big"])}
<div class="bl" style="margin-top:10px"><b>Chance next week moves more than VIX priced</b></div>{_bars(p["hist_broken"])}
<div class="note">Shock = 1-month realized vol ≥ 25. Gamma = SqueezeMetrics GEX vs its year. Rules fixed before the 12/03 test; the VIX-vs-realized gap adds nothing beyond the shock.</div></div></div>
<div><h2>Healing checklist <span class="vk">{c['g']} green · {c['a']} amber · {c['r']} red</span></h2><div class="card">{ck}</div></div>
<div><h2>SPX 0DTE</h2><div class="card">{_rows(p["odte"])}</div>
<h2>Week swing (stocks)</h2><div class="card">{_rows(p["swing"])}</div></div>
<div><h2>Flow &amp; event calendar</h2><div class="card">{cal}</div>
<div class="card"><div class="bl"><b>Vol-control funds: % invested if days stay calm</b></div>{vc_svg(p["vc_path"])}
<div class="note">Each 3%+ day leaves the 1-month window 21 sessions later; that is when the buying steps up. A new 3%+ day, up or down, resets the clock.</div></div></div>
</div>
{heal_html(p.get("heal"))}
<div class="note">{"Missing today: " + e(", ".join(miss)) + ". " if miss else ""}Sources: Swing Go/No-Go (FRED curve, Sahm, claims, NFCI, Baa credit + S&amp;P 200-day), vol-control + CTA replica, repair checklist (S&amp;P 1500 bars, NYSE + Nasdaq breadth, VIX/VXN/RVX), SPX gamma history, week map, VIX / credit, SPX 1-month skew, Cboe implied correlation, S&amp;P breadth, equity gate, SqueezeMetrics, events.json, earnings calendar. Thresholds v1. This page describes conditions. It is not a trade signal.</div>
</main></body></html>"""


def _post_regime(s, r: dict | None, st) -> None:  # noqa: ANN001
    """2026-12-21: store tonight's regime score (signals REGIME_SCORE); post only when it changes (post_routes)."""
    if not r or not r.get("day"):
        return
    try:
        from trading_intel.market import regime_strip as rs
        from trading_intel.memory.models import Signal
        from trading_intel.posts import deliver

        prev = rs.save(s, r)
        row = s.query(Signal).filter(Signal.signal_type == rs.SIGNAL, Signal.symbol == "SPX").order_by(Signal.ts.desc()).first()
        if rs.changed(r, prev) and row is not None and not (row.payload or {}).get("posted"):
            ok = deliver.send("regime_strip", rs.discord_text(r, prev), settings=st)
            if ok:
                row.payload = {**(row.payload or {}), "posted": True}
                s.commit()
            print("regime_posted=", ok)
    except Exception as exc:  # noqa: BLE001 - the page still builds
        print("regime_post_failed:", exc)


def _turn(s, st) -> dict | None:  # noqa: ANN001
    """2026-12-24: the merged top / bottom table (jobs/turn_watch.py): saved, posted only on a change."""
    try:
        from trading_intel.scheduler.jobs import turn_watch

        return turn_watch.run(s, st)
    except Exception as exc:  # noqa: BLE001 - the page still builds and says there is no read
        s.rollback()
        print("turn_watch_failed:", type(exc).__name__, str(exc)[:200])
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--telegram", action="store_true")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.market import trade_safety as ts
    from trading_intel.memory.db import make_session_factory

    st = get_settings()
    with make_session_factory(st)() as s:
        p = ts.assemble(ts.collect(s))
        _post_regime(s, p.get("regime"), st)
        p["turn"] = _turn(s, st)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".html.tmp")
    tmp.write_text(render(p), encoding="utf-8", newline="\n")
    tmp.replace(out)
    print("safety_page", p.get("asof"), " / ".join(f'{x["k"]}={x["c"]}' for x in p["verdicts"]), "->", out)
    if a.telegram:
        from trading_intel.clients.telegram import TelegramClient

        cap = "How safe to trade? " + " · ".join(f'{x["k"]} {x["c"].upper()}' for x in p["verdicts"])
        tg = TelegramClient(st)
        print("telegram_sent=", tg.send_document(out, caption=cap))
        alert = (p.get("swing_gate") or {}).get("breadth_alert")   # 2026-12-19: only on a broad / narrow flip
        if alert:
            print("breadth_alert_sent=", tg.send_message(alert))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
