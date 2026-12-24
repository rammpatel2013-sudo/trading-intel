"""HTML for the one-page market read (2026-12-16). Phone first: one column under ~700 px, panels side by side on a
desk screen. Every number is written into the page by Python, so it reads with scripts off; the small script at
the bottom only refreshes the "Live" box and the "now" line every minute from the cockpit's own files
(live.json, es_live.json, test/sd_live.json). Dark house style like the Safety page. No external fonts or libraries.
"""
from __future__ import annotations

import html
import json
from collections.abc import Mapping
from typing import Any

COL = {"r": ("#ff8a7e", "#2a1716", "#7a3a35"), "a": ("#ffd27a", "#241d10", "#6e5520"),
       "g": ("#5fd3a0", "#10241b", "#2c6b50"), "n": ("#c9d2dc", "#1a1f26", "#3a434e")}


def esc(x: Any) -> str:  # noqa: ANN401
    return html.escape("" if x is None else str(x))


def _num(p: Any) -> str:  # noqa: ANN401
    try:
        return f"{float(p):,.0f}"
    except (TypeError, ValueError):
        return "–"


CSS = """
*{box-sizing:border-box}body{margin:0;background:#0f1216;color:#e8ecf1;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.w{max-width:1480px;margin:0 auto;padding:14px 14px 28px;display:flex;flex-direction:column;gap:12px}
.top{display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px;color:#aab4c0;font-size:13px}
.bl{border-radius:12px;padding:14px 16px;display:flex;flex-wrap:wrap;gap:14px;align-items:center;border:1px solid}
.bl h1{margin:0 0 4px;font-size:26px;font-weight:600;color:#fff}.bl p{margin:0;font-size:15px;color:#e6dcdc}
.bt{flex:1 1 480px;min-width:0}.ch{flex:1 1 320px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.chip{border-radius:8px;padding:7px 10px;font-size:13.5px;font-weight:600;border:1px solid}
.chip span{display:block;font-weight:400;font-size:12px;opacity:.85}
.g5{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:10px}
.g3{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:10px}
.p{background:#171b21;border:1px solid #2a313a;border-radius:12px;padding:12px 14px;display:flex;flex-direction:column;gap:6px;min-width:0}
.tag{font-size:12px;color:#aab4c0}.h{margin:0 0 2px;font-size:17px;font-weight:600}
.r{display:flex;justify-content:space-between;gap:10px;font-size:14px;color:#d3dae3;border-top:1px solid #232a32;padding-top:6px}
.r b{font-weight:600;color:#fff;text-align:right}
.lad .r span{white-space:nowrap}.now{background:#221f38;border-radius:6px;padding:6px 8px;border-top:none}
.now span,.now b{color:#cfc9ff}.ab{color:#ff8a7e}.be{color:#5fd3a0}
.small{font-size:12.5px;color:#aab4c0}
.st{background:#151a24;border:1px solid #33405a;border-radius:12px;padding:14px 16px;display:flex;flex-direction:column;gap:8px}
.st h2{margin:0;font-size:21px;font-weight:600;color:#fff}.st p{margin:0;font-size:16px;line-height:1.5;color:#e8ecf1}
.st p b{color:#9fd0ff}.st ol{margin:0;padding-left:22px;font-size:16px;line-height:1.5}.st .small{font-size:13px}
@media(max-width:700px){.bl h1{font-size:22px}.ch{grid-template-columns:minmax(0,1fr)}.g3{order:2}.g5{order:3}.top{order:0}.st{order:1}.bl{order:1}}
"""


def _panel(p: Mapping) -> str:
    fg = COL.get(p.get("c"), COL["n"])[0]
    rows = "".join(f'<div class="r"><span>{esc(a)}</span><b>{esc(b)}</b></div>' for a, b in p.get("rows") or [])
    return (f'<section class="p"><div class="tag">{p.get("n")} · {esc(p.get("title"))} · from {esc(p.get("src"))}</div>'
            f'<h2 class="h" style="color:{fg}">{esc(p.get("verdict"))}</h2>{rows}</section>')


def _ladder(d: Mapping) -> str:
    spot = d.get("spot")
    rows, placed = [], False
    for x in d.get("ladder") or []:
        if not placed and spot is not None and x["p"] < float(spot):
            rows.append(f'<div class="r now" id="or-now"><span>{_num(spot)} · now</span><b id="or-now-b">last close</b></div>')
            placed = True
        cls = "ab" if x["side"] == "above" else "be"
        rows.append(f'<div class="r"><span class="{cls}">{_num(x["p"])} · {esc(x["short"])}</span><b>{esc(x["note"])}</b></div>')
    if not placed and spot is not None:
        rows.append(f'<div class="r now" id="or-now"><span>{_num(spot)} · now</span><b id="or-now-b">last close</b></div>')
    return ('<section class="p lad"><div class="tag">One level ladder (SPX points) · auction + house flip + VWAP + safety'
            '</div>' + "".join(rows) + "</section>")


def _live(d: Mapping) -> str:
    lv = d.get("live") or {}
    rows = [("Floor (the line)", f"{_num(lv.get('line'))} · waiting for the open", "lv-line"),
            ("Today's VWAP", "after the open", "lv-vwap"),
            ("Yesterday's VWAP", _num(lv.get("vwap_prior")), "lv-vwp"),
            ("Gamma flip (house, live)", _num(lv.get("flip")), "lv-flip"),
            ("Opening range (30 min)", "after 10:00", "lv-or"),
            ("Day range vs 1σ", f"1σ ±{_num(lv.get('sigma'))}", "lv-rng")]
    body = "".join(f'<div class="r"><span>{esc(a)}</span><b id="{i}">{esc(b)}</b></div>' for a, b, i in rows)
    return ('<section class="p"><div class="tag">Live · is the read holding? · updates every minute in the cockpit</div>'
            '<h2 class="h" id="lv-head" style="color:#c9d2dc">Waiting for live data</h2>' + body +
            '<div class="small" id="lv-asof">Live lines need the cockpit (live.json + es_live.json).</div></section>')


def _conflicts(d: Mapping) -> str:
    cs = d.get("conflicts") or []
    rows = "".join(f'<div class="r"><span>{esc(c["what"])}</span><b>{esc(c["val"])}</b></div>'
                   f'<div class="small">{esc(c["why"])}</div>' for c in cs) or '<div class="r"><span>None found</span><b>✓</b></div>'
    ok = d.get("sources") or {}
    miss = [k for k, v in ok.items() if not v]
    src = f"{sum(1 for v in ok.values() if v)} of {len(ok)} inputs in" + (f" · missing: {', '.join(miss)}" if miss else "")
    nq = d.get("nasdaq")
    nql = ""
    if nq:
        nql = (f'<div class="r"><span>Nasdaq (NQ) read</span><b>{esc(nq.get("lean") or "–")} · line {_num(nq.get("line"))}'
               f'{" · agrees" if nq.get("agree") else " · differs" if nq.get("agree") is False else ""}</b></div>')
    head = f"{len(cs)} still disagree" if cs else "Pages agree"
    color = COL["a"][0] if cs else COL["g"][0]
    return (f'<section class="p"><div class="tag">Checks · our own pages vs each other</div>'
            f'<h2 class="h" style="color:{color}">{head}</h2>{rows}{nql}'
            f'<div class="small">{esc(src)}</div><div class="small">{esc(d.get("note"))}</div></section>')


JS = r"""
(function(){
const D=JSON.parse(document.getElementById('or-data').textContent);
const $=id=>document.getElementById(id), n0=x=>x==null||isNaN(x)?'–':Math.round(x).toLocaleString('en-US');
async function j(u){try{const r=await fetch(u+'?_='+Date.now(),{cache:'no-store'});return r.ok?await r.json():null}catch(e){return null}}
function rth(t){return t[0]>='09:30'&&t[0]<'16:00'}
async function tick(){
 const [lv,es,sd]=await Promise.all([j('live.json'),j('es_live.json'),j('test/sd_live.json')]);
 const spot=lv&&lv.SPX&&lv.SPX.spot; const E=es&&es.symbols&&es.symbols.ES;
 if(!spot&&!E){return}
 const basis=(E&&E.last&&spot)?E.last-spot:D.basis; const px=spot||(E&&E.last-basis);
 let vw=E&&E.vwap_rth!=null?E.vwap_rth-basis:null, lo=null, hi=null;
 if(E&&E.trail){const t=E.trail.filter(rth); if(t.length){let num=0,den=0;for(const x of t){const v=x[3]||0;num+=x[1]*v;den+=v;
   lo=lo==null?x[1]:Math.min(lo,x[1]);hi=hi==null?x[1]:Math.max(hi,x[1]);} if(vw==null&&den>0)vw=num/den-basis; lo-=basis; hi-=basis;}}
 if(px!=null){lo=lo==null?px:Math.min(lo,px);hi=hi==null?px:Math.max(hi,px)}
 const or=E&&E.or30; const sdb=sd&&sd.books&&sd.books.SPX; const fl=sdb&&sdb.all&&sdb.all.gamma_flip?sdb.all.gamma_flip.price:D.flip;
 const line=D.line, vp=D.vwap_prior, sig=D.sigma;
 const set=(id,t)=>{const e=$(id); if(e)e.textContent=t};
 if(line!=null&&lo!=null) set('lv-line', n0(line)+(lo>line?' · held (low '+n0(lo)+')':' · BROKEN (low '+n0(lo)+')'));
 if(vw!=null) set('lv-vwap', n0(vw)+(px>=vw?' · price over it':' · price under it'));
 if(vp!=null&&px!=null) set('lv-vwp', n0(vp)+(px>=vp?' · back over it':' · still under it'));
 if(fl!=null&&px!=null) set('lv-flip', n0(fl)+(px>=fl?' · over it: dealers damp moves':' · under it: dealers amplify'));
 if(or&&or.hi!=null&&px!=null){const h=or.hi-basis,l=or.lo-basis; set('lv-or', n0(l)+'–'+n0(h)+(px>h?' · broke up':px<l?' · broke down':' · inside'))}
 if(hi!=null&&sig) set('lv-rng', n0(hi-lo)+' pts so far vs 1σ ±'+n0(sig));
 let head='Holding', c='#5fd3a0';
 if(line!=null&&lo!=null&&lo<=line){head='Broken: under the line - counter-auction risk';c='#ff8a7e'}
 else if(vp!=null&&px>=vp){head='Repairing: back over yesterday’s VWAP';c='#5fd3a0'}
 else if(vw!=null&&px>=vw){head='Holding: pullback inside the decline';c='#5fd3a0'}
 else {head='Pressing lower, floor held';c='#ffd27a'}
 if(fl!=null&&px!=null&&!head.startsWith('Broken')) head+=(px>=fl?' · over the house flip: dealers damp moves now':' · under the house flip: moves can run');
 const h=$('lv-head'); if(h){h.textContent=head;h.style.color=c}
 if(px!=null){set('or-now-b','live · '+(fl!=null?(px>=fl?'over':'under')+' the flip':''));const nn=$('or-now');if(nn)nn.firstChild.textContent=n0(px)+' · now'}
 set('lv-asof','Live '+(es&&es.asof?es.asof.slice(11,16):'')+' ET · SPX '+n0(px)+' · ES−SPX basis '+(basis!=null?basis.toFixed(1):'–'));
}
tick(); setInterval(tick,60000);
})();
"""


def _story(d: Mapping) -> str:
    """2026-12-18 plain story read (synthesis/story_read.py) - the evening run's words, kept through the morning."""
    st = d.get("story") or {}
    if not st.get("parts"):
        return ""
    ps = "".join(f'<p><b>{esc(p.get("k"))}:</b> {esc(p.get("text"))}</p>' for p in st["parts"])
    wl = "".join(f"<li>{esc(w)}</li>" for w in st.get("watch") or [])
    return (f'<div class="st"><h2>The story: {esc(st.get("title"))}</h2>{ps}'
            + (f'<p><b>Watch next:</b></p><ol>{wl}</ol>' if wl else "")
            + '<div class="small">Plain read of what the numbers mean, built after the close (also posted to Discord). Not a trade call.</div></div>')


def render(d: Mapping) -> str:
    b = d.get("bottom") or {}
    fg, bg, bd = COL.get(b.get("c"), COL["n"])
    chips = "".join(
        f'<div class="chip" style="color:{COL.get(c.get("c"), COL["n"])[0]};background:{COL.get(c.get("c"), COL["n"])[1]};'
        f'border-color:{COL.get(c.get("c"), COL["n"])[2]}"><span>{esc(c["k"])}</span>{esc(c["v"])}</div>'
        for c in d.get("chips") or [])
    panels = "".join(_panel(p) for p in d.get("panels") or [])
    live = {k: v for k, v in (d.get("live") or {}).items()}
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>SPX one-page read</title><style>{CSS}</style></head><body><div class="w">'
        f'<div class="top"><span>SPX one-page read · built {esc(str(d.get("built") or "").replace("T", " "))} ET from the {esc(d.get("asof"))} close</span>'
        f'<span>{"close " + _num(d.get("spot")) if d.get("spot") is not None else "close not in yet"} · {esc(d.get("version"))}</span></div>'
        f'{_story(d)}'
        f'<div class="bl" style="background:{bg};border-color:{bd}"><div class="bt">'
        f'<h1 style="color:{fg if b.get("c") != "r" else "#fff"}">{esc(b.get("title"))}</h1><p>{esc(b.get("text"))}</p></div>'
        f'<div class="ch">{chips}</div></div>'
        f'<div class="g5">{panels}</div>'
        f'<div class="g3">{_ladder(d)}{_live(d)}{_conflicts(d)}</div>'
        f'</div><script id="or-data" type="application/json">{json.dumps(live, default=str)}</script>'
        f'<script>{JS}</script></body></html>')
