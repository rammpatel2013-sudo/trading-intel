"""risk_page_panic.py - created 2026-12-11. "Where are we in a panic?" stage ladder box for the Risk page top.

Data: fusetab.json "panic" (scripts/panic_stages.py, run inside fuse_tab.py). Five stage boxes in a row with
today's lit, the record of each stage (next 20 sessions since 2014), two side-by-side watch lists (getting worse /
easing, each check with today's number and the level that flips it), and a 60-session colour band under the
S&P 500 line. Static SVG + HTML only; hover a band day (title) for date, stage and S&P 500. Display only (rule 4).
"""
from __future__ import annotations

from risk_page_html import AX, BLU, GRN, MON, RED, esc

COL = {1: GRN, 2: "#B7791F", 3: RED, 4: "#7A1F1F", 5: BLU}
TINT = {1: "#E4F2E9", 2: "#FBEFD5", 3: "#F8DEDA", 4: "#EBD3D3", 5: "#DEE6F8"}

PANIC_CSS = """
.pnc{margin:14px 16px 0}
.lad{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin:8px 0 6px}
.stp{border:2px solid #DDE0E5;border-radius:8px;padding:8px 6px;text-align:center;background:#fff;position:relative;min-width:0}
.stp b{display:block;font-size:18px} .stp .n{font:700 13px system-ui,sans-serif;color:#4A4F57}
.stp .r{font-size:14px;color:#2E3238;margin-top:2px} .stp.now{color:#fff} .stp.now .n,.stp.now .r{color:#fff}
.stp .tag{display:block;font:700 13px system-ui,sans-serif;margin-top:3px}
.stp:not(:last-child)::after{content:"\\2192";position:absolute;right:-9px;top:38%;font-size:14px;color:#4A4F57}
.pw{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px;margin-top:10px}
.pb-m{display:none}
@media(max-width:760px){.pw{grid-template-columns:1fr} .lad{grid-template-columns:1fr;gap:4px}
 .stp{display:flex;gap:10px;align-items:baseline;text-align:left;padding:6px 10px} .stp b{font-size:17px}
 .stp .r{margin:0 0 0 auto;white-space:nowrap} .stp .tag{margin:0;white-space:nowrap} .stp:not(:last-child)::after{display:none} .pb-d{display:none} .pb-m{display:block}}
.wl{border:1px solid #DDE0E5;border-radius:8px;padding:10px 12px;border-top:5px solid}
.wl h4{margin:0 0 6px;font-size:18px} .wl .c{display:grid;grid-template-columns:22px minmax(0,1fr);gap:2px 6px;margin:7px 0;font-size:16px}
.wl .c i{font-style:normal;font-weight:700;font-size:18px} .wl .c small{grid-column:2;font-size:14px;color:#2E3238}
.wl .cnt{font:700 15px system-ui,sans-serif;float:right}
.pband{margin-top:12px} .pband .lg{display:flex;gap:6px 14px;flex-wrap:wrap;font-size:14px;color:#2E3238;margin-top:4px}
.pband .lg span::before{content:"";display:inline-block;width:14px;height:10px;margin-right:5px;border-radius:2px;background:var(--c)}
"""


def _band(p: dict, W: int = 1000, H: int = 150, cls: str = "pb-d") -> str:
    b = p.get("band") or {}
    ds, sg, px = b.get("date") or [], b.get("stage") or [], b.get("spx") or []
    if len(ds) < 5:
        return ""
    names = {int(k): v for k, v in (p.get("names") or {}).items()}
    PL, PR, PT, PB = 46, 8, 8, 22
    iw, ih = W - PL - PR, H - PT - PB
    n = len(ds)
    lo, hi = min(px), max(px)
    pad = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad, hi + pad
    X = lambda i: PL + iw * i / n  # noqa: E731
    Y = lambda v: PT + ih * (1 - (v - lo) / (hi - lo))  # noqa: E731
    o = [f'<svg class="{cls}" viewBox="0 0 {W} {H}" role="img" aria-label="panic stage by day with the S&amp;P 500, last {n} sessions">']
    for i in range(n):
        o.append(f'<rect x="{X(i):.1f}" y="{PT}" width="{iw / n + 0.6:.1f}" height="{ih}" fill="{TINT[sg[i]]}">'
                 f'<title>{esc(ds[i])}: {esc(names.get(sg[i], sg[i]))}, S&amp;P 500 {px[i]:,.0f}</title></rect>')
        o.append(f'<rect x="{X(i):.1f}" y="{H - PB - 6}" width="{iw / n + 0.6:.1f}" height="6" fill="{COL[sg[i]]}"/>')
    for k in range(3):
        v = lo + (hi - lo) * (k + 0.5) / 3
        o.append(f'<text x="{PL - 4}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:,.0f}</text>')
    pts = " ".join(f"{X(i) + iw / n / 2:.1f},{Y(v):.1f}" for i, v in enumerate(px))
    o.append(f'<polyline points="{pts}" fill="none" stroke="#111418" stroke-width="2.2"/>')
    prev = None
    for i, d in enumerate(ds):
        if d[5:7] != prev:
            prev = d[5:7]
            o.append(f'<text x="{X(i) + 2:.1f}" y="{H - 5}">{MON[int(d[5:7]) - 1]}</text>')
    o.append("</svg>")
    return "".join(o)


def _watch(title: str, rows: list, col: str, note: str) -> str:
    on = sum(1 for r in rows if r.get("on"))
    items = "".join(
        f'<div class="c"><i style="color:{col if r.get("on") else AX}">{"&#10003;" if r.get("on") else "&#9675;"}</i>'
        f'<span>{"<b>" if r.get("on") else ""}{esc(r["text"])}{"</b>" if r.get("on") else ""}</span>'
        f'<small>now {esc(r["now"])} &middot; flips at {esc(r["need"])}</small></div>' for r in rows)
    return (f'<div class="wl" style="border-top-color:{col}"><h4>{esc(title)}<span class="cnt" style="color:{col}">{on} of {len(rows)}</span></h4>'
            f'{items}<p class="sub" style="font-size:15px;margin:6px 0 0">{note}</p></div>')


def _parts(o: dict):
    p = (o.get("fuse") or {}).get("panic") or {}
    if not p.get("stage"):
        return None
    s = int(p["stage"])
    names = {int(k): v for k, v in (p.get("names") or {}).items()}
    stats = {int(k): v for k, v in (p.get("stats") or {}).items()}
    boxes = []
    for k in range(1, 6):
        r = stats.get(k) or {}
        now = k == s
        sty = f'background:{COL[k]};border-color:{COL[k]}' if now else f'border-color:{COL[k] if k > 2 else "#DDE0E5"}'
        tag = f'<span class="tag">NOW &middot; day {p.get("days_in", 1)}</span>' if now else ""
        rec = f'lower low {r["lower_low"]}%' if r else "&nbsp;"
        boxes.append(f'<div class="stp{" now" if now else ""}" style="{sty}" title="{esc((p.get("plains") or {}).get(str(k), ""))}">'
                     f'<span class="n">{k}</span><b>{esc(names.get(k, k))}</b><div class="r">{rec}</div>{tag}</div>')
    fb, r1, rh = p.get("first_broad") or {}, p.get("reignite_day1"), p.get("reignite_held")
    worse_note = (f'First day of Broad: the S&amp;P 500 made a lower low within 20 sessions {fb.get("lower_low", "?")}% of the time.'
                  if fb else "")
    better_note = (f'Fading day 1 came back to Spreading {r1}% of the time; after {p.get("hold", 5)} days in a row only {rh}%.'
                   if r1 is not None and rh is not None else "")
    ep = f' Episode started {esc(p["episode_start"])}.' if p.get("episode_start") else ""
    legend = "".join(f'<span style="--c:{COL[k]}">{esc(names.get(k, k))}</span>' for k in range(1, 6))
    head = (f'<div class="lad">{"".join(boxes)}</div>'
            f'<p class="sub"><b style="color:{COL[s]}">{esc(p.get("name"))}.</b> {esc(p.get("plain"))}{ep}</p>')
    band = (f'<div class="pband"><div style="font-size:16px;font-weight:600">Last {len((p.get("band") or {}).get("date") or [])} sessions: stage colour behind the S&amp;P 500 (hover a day)</div>'
            f'{_band(p)}{_band(p, 400, 190, "pb-m")}<div class="lg">{legend}</div></div>')
    foot = (f'<p class="sub" style="font-size:15px;margin-top:8px">&ldquo;Lower low&rdquo; = the S&amp;P 500 closed under its 20-day low within the next 20 sessions, '
            f'counted on every day in that stage since 2014. Stages flip back and forth; the price bottom still needs the tape. Closing data of {esc(p.get("asof"))}.</p>')
    worse = _watch("Signs it is getting worse", p.get("worse") or [], RED, worse_note)
    better = _watch("Signs it is easing", p.get("better") or [], BLU, better_note)
    return head, worse, better, band, foot


def panic_box(o: dict) -> str:
    """Whole ladder box (both watch lists side by side)."""
    x = _parts(o)
    if not x:
        return ""
    head, worse, better, band, foot = x
    return (f'<div class="box pnc"><h2>Where are we in a panic? (stage ladder)</h2>{head}'
            f'<div class="pw">{worse}{better}</div>{band}{foot}</div>')


def ladder_box(o: dict) -> str:
    """Ladder + getting-worse list + band (story page step 1; the easing list sits in step 5)."""
    x = _parts(o)
    if not x:
        return ""
    head, worse, _, band, foot = x
    return (f'<div class="box pnc"><h2>Where are we in a panic? (stage ladder)</h2>{head}'
            f'<div class="pw">{worse}{band}</div>{foot}</div>')


def easing_box(o: dict) -> str:
    x = _parts(o)
    return x[2] if x else ""
