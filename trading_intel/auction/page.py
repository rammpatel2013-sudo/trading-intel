"""The auction-and-options page - created 2026-12-05. Python writes every number, row and chart into the HTML (inline
SVG); the S&P / Nasdaq switch is two radio buttons and CSS, so the page reads completely with scripts off (Telegram's
phone preview). Phone: one column, no sideways scroll at 390 px. Wide screen: four columns, one screen.
"""

from __future__ import annotations

import html
from collections.abc import Sequence

from trading_intel.auction import charts as ch
from trading_intel.auction import structure_page as sp_

esc = html.escape
ICON = {"up": ("▲", "g"), "down": ("▼", "r"), "both": ("◆", "a")}
KIND_TXT = {"value": "Value", "options": "Options", "unfilled": "Unfinished", "reference": "Reference", "last": "Last"}

CSS = """
:root{--bg:#f6f7f8;--card:#fff;--ink:#11161b;--mut:#4a525b;--rule:#dde1e5;--b:#2f6fb3;--bs:rgba(47,111,179,.16);
--g:#0f8a57;--gs:rgba(15,138,87,.14);--r:#d9452f;--o:#d96f1e;--n:#7d8a86;--a:#b97a00;--band:rgba(0,0,0,.045)}
@media(prefers-color-scheme:dark){:root{--bg:#0e1013;--card:#16191d;--ink:#eef1f4;--mut:#b4bcc5;--rule:#2b3036;
--b:#5b9cf0;--bs:rgba(91,156,240,.2);--g:#4fcf8f;--gs:rgba(79,207,143,.14);--r:#ff6f5e;--o:#ff9a4d;--n:#8f9aa3;--a:#f2b134;
--band:rgba(255,255,255,.045)}}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.42 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif}
header{padding:10px 14px 4px}h1{font-size:21px;margin:0}h2{font-size:12px;letter-spacing:.08em;margin:0 0 6px;
color:var(--mut);text-transform:uppercase}.when{color:var(--mut);font-size:13px;margin:2px 0 8px}
.gaps{font-size:12px;color:var(--mut);margin:4px 0}
input.tab{position:absolute;opacity:0}label.tab{display:inline-block;padding:5px 12px;border:1px solid var(--rule);
border-radius:8px;margin:0 4px 6px 0;font-weight:700;font-size:14px;cursor:pointer;background:var(--card)}
#t-es:checked~header label[for=t-es],#t-nq:checked~header label[for=t-nq]{background:var(--ink);color:var(--bg)}
.pane{display:none;padding:0 10px 20px}#t-es:checked~.p-es,#t-nq:checked~.p-nq{display:block}
.grid{display:grid;grid-template-columns:minmax(0,1fr);gap:10px}
@media(min-width:900px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(min-width:1400px){.grid{grid-template-columns:1fr 1.25fr 1.05fr 1.05fr}}
.col>section{background:var(--card);border:1px solid var(--rule);border-radius:10px;padding:10px 12px;margin-bottom:10px}
.head{font-size:19px;font-weight:800;line-height:1.25;margin:0 0 6px}
.chip{display:inline-block;border:1px solid var(--rule);border-radius:99px;padding:1px 8px;margin:2px 4px 2px 0;font-size:12px}
.chip b{margin-right:4px}p{margin:6px 0}.cap{color:var(--mut);font-size:12px;margin:4px 0}
.ev{display:grid;grid-template-columns:16px minmax(0,1fr);gap:6px;padding:4px 0}.ev b{margin-right:4px}
.i.g{color:var(--g)}.i.r{color:var(--r)}.i.a{color:var(--a)}.sub{font-size:11px;font-weight:700;color:var(--mut);margin:8px 0 2px}
.drow{border-top:1px solid var(--rule);padding:4px 0;font-size:13px}.drow b{margin-right:6px}
.sc{display:grid;grid-template-columns:minmax(0,1fr);gap:8px}@media(min-width:520px){.sc{grid-template-columns:1fr 1fr}}
.sc div{border:1px solid var(--rule);border-radius:8px;padding:7px 9px;font-size:13px}.sc h3{margin:0 0 4px;font-size:14px}
.sc em{font-style:normal;font-size:10px;font-weight:800;color:var(--mut);display:block;margin-top:4px}
.lad{display:grid;grid-template-columns:68px 58px 14px minmax(0,1fr);gap:2px 6px;font-size:12.5px;align-items:center}
.lad .k{width:10px;height:10px;border-radius:2px}.lad .L{font-weight:800}.num{font-variant-numeric:tabular-nums;text-align:right}
.tiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin-top:6px}
.tiles div{border:1px solid var(--rule);border-radius:8px;padding:5px 7px}.tiles b{font-size:17px;display:block}
.tiles span{font-size:11px;color:var(--mut)}
.w{display:grid;grid-template-columns:minmax(58px,1fr) max-content minmax(60px,1.3fr) 30px minmax(0,0.8fr);gap:2px 6px;font-size:12px;align-items:center}.w>span{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.w>span.mv{display:flex;align-items:center;gap:3px;overflow:visible}.w>span.mv svg{flex:1 1 auto;min-width:0}.w>span.mv i{font-style:normal;flex:none}.w svg{max-width:100%}
.w .g{grid-column:1/-1;font-weight:800;font-size:11px;color:var(--mut);margin-top:6px}.no{color:var(--mut);font-size:11px}
svg{display:block;width:100%;height:auto}svg.c text{font:10px -apple-system,Segoe UI,Roboto,Arial,sans-serif;fill:var(--mut)}
svg.c text.k{fill:var(--ink);font-weight:700}
details{font-size:12px;color:var(--mut)}footer{padding:4px 14px 30px;font-size:12px;color:var(--mut)}
"""


def _f(x: float | None, d: int = 2) -> str:
    if x is None:
        return "–"
    s = f"{x:,.{d}f}"
    return (s.rstrip("0").rstrip(".") if "." in s else s).replace("-", "−")


def _sec(title: str, body: str, cap: str = "") -> str:
    if not body:
        return ""
    return f"<section><h2>{esc(title)}</h2>{body}{f'<p class=cap>{esc(cap)}</p>' if cap else ''}</section>"


def read_block(m: dict) -> str:
    sp, lv, on = m["spec"], m.get("levels") or {}, m.get("on") or {}
    chips = []
    if on:
        chips.append(f"▲ Overnight {_f(on.get('low'))}–{_f(on.get('high'))}, {sp['symbol']} now {_f(m.get('last'))}")
    if lv.get("flip_lo") is not None:
        chips.append(f"◆ {sp['cash']} desk flips {_f(lv['flip_lo'], 0)}–{_f(lv['flip_hi'], 0)} ({lv.get('regime')})")
    if m.get("event_today"):
        chips.append(f"◆ {m['event_today']}")
    paras = [esc(p) for p in m.get("paras") or []]
    return (f'<div class="head">{esc(m.get("headline") or "")}</div>'
            + "".join(f'<span class="chip">{esc(c)}</span>' for c in chips)
            + "".join(f"<p>{p}</p>" for p in paras)
            + (f'<p><b>Lean: {esc({"up": "dip-buying", "down": "counter-auction", "both": "balanced"}[m.get("lean", "both")])}</b>'
               f" — from the weighed evidence below.</p>" if m.get("lean") else ""))


def evidence_block(ev: dict) -> str:
    out = ['<div class="cap">▲ supports dip-buying · ▼ argues for a counter-auction · ◆ cuts both ways</div>']
    for grp, items in ev.items():
        if not items:
            continue
        out.append(f'<div class="sub">{esc(grp)}</div>')
        for x in items:
            ic, c = ICON[x["dir"]]
            out.append(f'<div class="ev"><span class="i {c}">{ic}</span><div><b>{esc(x["head"])}</b>{esc(x["text"])}</div></div>')
    return "".join(out)


def table_block(rows: Sequence[dict]) -> str:
    out = []
    for r in rows[-9:]:
        ex = []
        if r["poor_high"]:
            ex.append("poor high")
        if r["poor_low"]:
            ex.append("poor low")
        ex += [f"singles {_f(a, 0)}–{_f(b, 0)}" for a, b in r.get("singles") or []]
        gap = f" {r['gap']:+.1f}" if r.get("gap") is not None else ""
        out.append(f'<div class="drow"><b>{esc(r["day_label"])}</b>{esc(r["open_loc"])}{gap} · value '
                   f'{_f(r["val"], 0)}–{_f(r["vah"], 0)} {esc(r["migration"])} · POC {_f(r["poc"], 0)} · range '
                   f'{_f(r["range"], 0)} · close at {r["close_pct"]}% · {r["volume"] / 1e3:,.0f}k · '
                   f'{esc(", ".join(ex) or "clean")}</div>')
    return "".join(out)


def scen_block(sc: dict) -> str:
    out = []
    for s in sc.get("list") or []:
        ic, c = ICON[s["dir"]]
        out.append(f'<div><h3><span class="i {c}">{ic}</span> {esc(s["title"])}</h3><em>IF</em>{esc(s["if"])}'
                   f'<em>THEN</em>{esc(s["then"])}<em>TELL</em>{esc(s["tell"])}</div>')
    return f'<div class="sc">{"".join(out)}</div>' if out else ""


def roll_note(m: dict) -> str:
    """One plain line when older sessions were moved onto the new futures contract."""
    r = m.get("rolls") or []
    if not r:
        return ""
    at = r[-1]["at"]
    return (f" The futures contract changed on {at:%b} {at.day}: prices before that are moved {r[-1]['step']:+g} points, "
            "so every session is on today's contract.")


def ladder_block(lad: Sequence[dict], sp: dict, last: float | None = None, reach: float | None = None) -> str:
    """Levels within ``reach`` of the last price (about two sessions' sigma); the JSON keeps every level."""
    if last is not None and reach:
        lad = [x for x in lad if abs(x["fut"] - last) <= reach]
    cells = [f'<b class="num">{esc(sp["symbol"])}</b><b class="num">{esc(sp["cash"])}</b><span></span><b>What it is</b>']
    for x in lad:
        bold = " L" if x["kind"] == "last" else ""
        cells.append(f'<span class="num{bold}">{_f(x["fut"])}</span><span class="num">{_f(x["cash"], 0)}</span>'
                     f'<span class="k" style="background:{ch.KCOL[x["kind"]]}"></span>'
                     f'<span class="{bold.strip()}">{esc(KIND_TXT[x["kind"]])}: {esc(x["label"])}</span>')
    return f'<div class="lad">{"".join(cells)}</div>'


def vol_block(v: dict, nasdaq: bool) -> str:
    curve = [(k, (v.get(k) or {}).get("last")) for k in ("VIX1D", "VIX9D", "VIX", "VIX3M", "VIX6M")]
    tiles = []
    for k in ("VIX", "VIX9D", "VXN" if nasdaq else "VVIX", "VVIX" if nasdaq else "SKEW", "COR1M", "DSPX", "MOVE"):
        x = v.get(k)
        if not x:
            continue
        name = {"COR1M": "Implied corr.", "DSPX": "Dispersion", "MOVE": "MOVE, bond vol"}.get(k, k)
        live = f" · live {_f(x['live_px'])} ({x['live_chg_pct']:+.1f}%)" if x.get("live_px") else ""
        tiles.append(f"<div><b>{_f(x['last'])}</b><span>{esc(name)} {x['chg1']:+.2f} · "
                     f"{x['pct20']}% of 20-day range{esc(live)}</span></div>")
    return ch.term_chart(curve) + (f'<div class="tiles">{"".join(tiles)}</div>' if tiles else "")


def iv_block(term: Sequence[dict], rr: dict) -> str:
    body = ch.ivx_chart(term)
    rrs = [f"{x['dte']}d {-x['rr25']:+.2f}" for x in term if x.get("rr25") is not None][:6]
    if rrs:
        body += f'<p class="cap">25-delta risk reversal (put vol − call vol, vol pts; house sign): {esc(" · ".join(rrs))}'
        if rr.get("pct") is not None:
            body += f" — 30-day at the {rr['pct']}th percentile of 60 sessions"
        body += ". Closer to zero = downside protection cheaper relative to upside.</p>"
    return body


def world_block(w: dict) -> str:
    out = ['<div class="w"><b>Market</b><b class="num">Last</b><b>Move</b><b>20-day</b><b>Trend</b>']
    for grp, rows in w.items():
        scale = max([abs(r["move"]) for r in rows if r.get("open") and r.get("move") is not None] + [0.1])  # shown bars only
        out.append(f'<div class="g">{esc(grp)} · bar scale ±{scale:.1f}{"bp" if grp.startswith("Gov") else "%"}</div>')
        for r in rows:
            mv = (ch.move_bar(r["move"], scale) + f'<i>{r["move"]:+.2f}{"bp" if r["kind"] == "yld" else "%"}</i>'
                  if r.get("open") and r.get("move") is not None else '<span class="no">not open</span>')
            dp = 4 if r["kind"] == "px" and abs(r["last"] or 0) < 10 else 2          # FX quotes need 4 places
            out.append(f'<span title="{esc(r["label"])}">{esc(r["label"])}</span><span class="num">{_f(r["last"], dp)}</span>'
                       f'<span class="mv">{mv}</span>'
                       f'<span>{ch.range_dot(r.get("pct20"))}</span><span>{ch.spark(r.get("spark") or [])}</span>')
    out.append("</div>")
    return "".join(out) if len(out) > 2 else ""


def cal_block(cal: Sequence[dict]) -> str:
    rows = [f'<div class="drow"><b>{esc(c["when"])} ET</b>{esc(c["event"])}'
            + (f" · consensus {esc(str(c['est']))}" if c.get("est") not in (None, "") else "")
            + (f" · prior {esc(str(c['prev']))}" if c.get("prev") not in (None, "") else "") + "</div>" for c in cal[:12]]
    return "".join(rows)


def pane(m: dict, shared: dict, key: str) -> str:
    sp, lv = m["spec"], m.get("levels") or {}
    nasdaq = sp["symbol"] == "NQ"
    c1 = (_sec("The read", read_block(m))
          + _sec("Evidence, weighed", evidence_block(m.get("evidence") or {}))
          + _sec("Calendar (ET)", cal_block(shared.get("calendar") or []),
                 "US releases with the vendor's consensus where it has one."))
    c2 = (_sec(f"{sp['symbol']} auction since {m.get('since', '')}", m.get("chart_html", "")
               + table_block(m.get("rows") or []),
               "Hourly candles; shaded = cash session; blue boxes = each cash session's 70% value area with its POC "
               "(most-traded price). Right: volume by price over three weeks, blue = its value area.")
          + _sec(f"Four ways today resolves in {sp['symbol']}", scen_block(m.get("scenarios") or {}),
                 "Each has a trigger the close grader checks: which one played out is scored every evening.")
          + _sec(f"{sp['symbol']} level ladder", ladder_block(m.get("ladder") or [], sp, m.get("last"),
                                                                 2.2 * (lv.get("sigma") or 0.012 * (m.get("last") or 0))),
                 f"{sp['cash']} equivalents use a {_f(m.get('basis'))}-point basis." + roll_note(m)))
    c3 = (_sec(f"{sp['cash']} dealer gamma by strike", ch.gamma_chart(lv.get("strikes") or {}, lv.get("spot") or 0,
                                                                     lv.get("flips") or {}, lv.get("call_wall"),
                                                                     lv.get("put_wall"), lv.get("sigma")),
               f"Closing book {lv.get('asof', '')}, expiries inside 30 days, OI + the day's volume; naive dealer sign "
               f"(long calls, short puts). Net {lv.get('net_bn', 0):+.2f} $bn per 1%. Shaded = the flip zone. "
               "A mechanism, not a forecast.")
          + _sec("Volatility complex", vol_block(shared.get("vol") or {}, nasdaq),
                 "Cboe closes (live VIX where marked). Each tile: change on the day and where it sits in its 20-day range.")
          + _sec(f"{sp['cash']} implied vol by expiry", iv_block(m.get("term") or [], m.get("rr") or {}),
                 "Forward vol = what the market charges for just the days between two neighbouring expiries.")
          + _sec("What the options complex says", evidence_block({"": (m.get("evidence") or {}).get("OPTIONS") or []})))
    c4 = (_sec("World indices and commodities", world_block(shared.get("world") or {}),
               "Move today; dot = last inside its 20-day high-low range; trend = last 30 closes. Markets that have "
               "not traded yet today show 'not open'.")
          + _sec("How I read the overseas and commodity tape",
                 evidence_block({"": (m.get("evidence") or {}).get("CROSS-ASSET") or []})))
    vw = sp_.section(m.get("structure"), sp["symbol"])
    vw = f'<div class="col">{vw}</div>' if vw else ""
    return (f'<div class="pane p-{key}">{vw}<div class="grid"><div class="col">{c1}</div><div class="col">{c2}</div>'
            f'<div class="col">{c3}</div><div class="col">{c4}</div></div></div>')


def render(data: dict) -> str:
    mk = data.get("markets") or {}
    panes = "".join(pane(m, data, k.lower()) for k, m in mk.items())
    gaps = data.get("gaps") or []
    gl = f'<div class="gaps"><b>Data gaps today:</b> {esc(" · ".join(gaps))}</div>' if gaps else ""
    tally = data.get("tally") or {}
    tl = " · ".join(f"{k}: line held {t['line_held']}/{t['n']}, lean right {t['lean_right']}/{t['lean_n']}"
                    for k, t in tally.items() if t.get("n"))
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>Auction and options read</title><style>{CSS}{sp_.CSS}</style>'
            f'</head><body><input class="tab" type="radio" name="mk" id="t-es" checked>'
            f'<input class="tab" type="radio" name="mk" id="t-nq"><header><h1>Auction and options read for S&amp;P '
            f'and Nasdaq</h1><div class="when">{esc(data.get("when") or "")}</div>'
            f'<label class="tab" for="t-es">S&amp;P · ES / SPX</label><label class="tab" for="t-nq">Nasdaq · NQ / NDX</label>'
            f'{gl}{f"<div class=gaps><b>Track record:</b> {esc(tl)}</div>" if tl else ""}</header>{panes}'
            f'<footer><details><summary>Method, caveats and sources</summary><p>Futures: FMP 15-minute bars via CVForge '
            f'(ESUSD / NQUSD front month), volume spread evenly over each bar\'s range, 1-point rows (ES) / 5-point (NQ); '
            f'value area = 70% of volume grown from the POC two rows at a time. Poor high / low = the extreme has a tail '
            f'of under two rows (no rejection). Options: chain-bank closing pass (CVForge), OI + the day\'s volume, naive '
            f'dealer sign; flips re-price every contract with its own IV across ±6%. Vol: Cboe daily history; world: FMP '
            f'hourly / 15-minute bars + daily closes, foreign bars moved to New York time; calendar: ConvexValue. No AI: every sentence is a template filled from these numbers.</p></details>'
            f'Market analysis for discussion. It is not investment advice. Descriptors, not signals.</footer></body></html>')
