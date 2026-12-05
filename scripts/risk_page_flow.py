"""risk_page_flow.py - created 2026-12-02. Risk-page card "What will systematic funds do?" (group "flow").

Mithil 12/02: keep the McElligott / VolSignals / VIX-vs-realized learning as a permanent read (memory
areas/spx-daily-flow-playbook.md) and show it on the cockpit. Four parts, all generic (they re-fill after every shock):
  calm gate    VIX - realized vol (vix_data.vrp = VIX - RV20) and how rare that gap is in our own history
  range gate   S&P 500 days of 2%+ still inside the 21-session window, and yesterday's move vs the 1.5% line
  calendar     vol-control buying if the tape stays calm (flows/vol_control_read calm path), with the day each 3%+
               day leaves the 1-month window, and month-end
  ladder       spot, the CTA trend flips (flows/cta via em_tools.get_cta_levels) and the biggest position-book lines
               (positions/lines.big_lines), each with what it triggers

collect() reads the DB (no vendor call) and writes data/flowtab.json; risk_page.main() calls it before building the
page, risk_page.write() only reads the file (so tests and the risk_tab / fuse_tab rebuilds never touch the DB).
Static SVG + HTML, no script. Descriptor only (rule 4): $ are order-of-magnitude on assumed AUM.

2026-12-04 (Mithil "Build all", flow lean): collect() also stores trading_intel.flows.flow_lean.collect() under "lean"
(five rule-following players stacked into one lean + a 63-session calendar with OPEX / VIX expiry / quarter-end /
1M + 3M roll-offs and half / year-end sessions). flow_body() draws the lean band on top and the 63-session strip in
place of the 21-session line. The cockpit's intraday switches (scripts/cvxmap/switches.py) read "lean" from here.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from risk_page_html import AMB, AX, BLU, GRN, INK, RED, esc, num

FLOW_CSS = (".fl3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:6px 0 8px}"
            ".fl3 div{background:#F3F4F6;border-radius:6px;padding:7px 9px} .fl3 b{display:block;font-size:22px}"
            ".fl3 span{font-size:13px;color:#2E3238} .fl3 i{font-style:normal;font-size:13px;color:#4A4F57;display:block}"
            ".lad{width:100%;border-collapse:collapse;font-size:14px;margin-top:6px} .lad td{padding:4px 4px;border-top:1px solid #E5E7EB}"
            ".lad td:first-child{font-weight:700;width:64px;font-variant-numeric:tabular-nums} .lad .n{color:#4A4F57}"
            ".flk{font-size:14px;color:#4A4F57;margin-top:2px}"
            ".card.big .fl3 b{font-size:28px} .card.big .lad{font-size:16px}"
            ".lean{border-radius:8px;padding:9px 12px;margin:6px 0 8px;border:2px solid} .lean h5{margin:0;font-size:19px}"
            ".lean .gt{font-size:14px;color:#2E3238;margin:2px 0 6px} .lean ul{list-style:none;margin:0;padding:0}"
            ".lean li{display:grid;grid-template-columns:14px minmax(0,1fr);gap:6px;font-size:15px;padding:3px 0;"
            "border-top:1px solid #E5E7EB} .lean li i{width:11px;height:11px;border-radius:50%;margin-top:5px}"
            ".lean li b{font-weight:600} .lean li span{display:block;font-size:14px;color:#4A4F57}"
            ".lean .use{font-size:15px;margin-top:6px} .card.big .lean li{font-size:17px}"
            ".lean li em{display:none;font-style:normal;font-size:14px;color:#2E3238} .card.big .lean li em{display:block}")


def _f(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def assemble(vc: dict, cta: dict, lines: dict, vix_rows: list[tuple], dates: list, closes: list) -> dict:
    """Pure: tool outputs -> flowtab payload. vix_rows = [(date, vix, vix9d, vix3m, vrp)] oldest first."""
    r = (vc or {}).get("vol_control_read") or {}
    out: dict = {"asof": r.get("as_of") or (str(dates[-1]) if dates else None)}
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))] if len(closes) > 1 else []
    last21 = rets[-21:]
    out["range"] = {"last_move": round(100 * rets[-1], 2) if rets else None,
                    "n2": sum(1 for x in last21 if abs(x) >= 0.02),
                    "big2": [{"date": str(dates[-len(last21) + i]), "move": round(100 * x, 1)}
                             for i, x in enumerate(last21) if abs(x) >= 0.02]}
    vx = [row for row in vix_rows if row[1] is not None]
    vrps = [row[4] for row in vix_rows if row[4] is not None]
    rv21 = _f(r.get("rv21"))
    if vx:
        d, v, v9, v3, vrp = vx[-1]
        gap = round(v - rv21, 1) if rv21 is not None else (round(vrp, 1) if vrp is not None else None)
        rank = (sum(1 for x in vrps if x <= vrp) / len(vrps)) if (vrp is not None and vrps) else None
        out["calm"] = {"vix": v, "vix_date": str(d), "vix9d": v9, "vix3m": v3, "rv21": rv21, "gap": gap,
                       "rank": rank, "since": str(vix_rows[0][0]) if vix_rows else None, "n": len(vrps)}
    cm = r.get("calm_month") or {}
    out["vc"] = {"exposure": r.get("exposure_now"), "rv21_pctile": r.get("rv21_pctile"),
                 "path": [{"date": p["date"], "usd": p["flow_usd"]} for p in cm.get("path") or []],
                 "end_usd": cm.get("end_flow_usd"), "first_buy": cm.get("first_meaningful_buy"),
                 "shock": (r.get("one_shock_day") or {}).get("flow_usd"),
                 "big_days": [{"date": b["date"], "move": b["move_pct"], "leaves_1m": b["leaves_1m"],
                               "leaves_3m": b["leaves_3m"]} for b in r.get("big_days") or []]}
    out["cta"] = {"last": cta.get("last"), "score_100": cta.get("score_100"), "regime": cta.get("regime"),
                  "flips": cta.get("flips") or [],
                  "moves": {m["move_pct"]: m["flow_usd"] for m in cta.get("key_moves") or []}}
    out["lines"] = [{"expiry": x["expiry"], "strike": x["strike"], "cp": x["cp"], "oi": x["oi"],
                     "cust": x.get("customer_position"), "player": x.get("player")}
                    for x in (lines or {}).get("lines") or []][:3]
    out["lines_date"] = (lines or {}).get("date")
    return out


def collect(data_dir: Path) -> dict:
    """DB -> data/flowtab.json. Any failure leaves the old file in place (the card shows its as-of date)."""
    from sqlalchemy import select

    from trading_intel.config import get_settings
    from trading_intel.mcp import em_tools as em
    from trading_intel.memory.db import make_session_factory
    from trading_intel.memory.models import VixData
    from trading_intel.positions import lines as pl

    with make_session_factory(get_settings())() as s:
        vc = em.get_vol_control_flow(s, "SPX")
        cta = em.get_cta_levels(s, "SPX")
        bl = pl.big_lines(s, None, symbol="SPX", top=3)
        vix_rows = [tuple(r) for r in s.execute(select(VixData.date, VixData.vix, VixData.vix9d, VixData.vix3m,
                                                       VixData.vrp).order_by(VixData.date)).all()]
        dates, closes = em._index_series(s, "SPX", limit=60)
        try:   # 2026-12-04 flow lean; a failure leaves the rest of the card as it was
            from trading_intel.flows.flow_lean import collect as lean_collect

            lean = lean_collect(s)
        except Exception as e:  # noqa: BLE001
            lean = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    o = assemble(vc, cta, bl, [(r[0], _f(r[1]), _f(r[2]), _f(r[3]), _f(r[4])) for r in vix_rows], dates, closes)
    o["lean"] = lean
    o["built"] = date.today().isoformat()
    tmp = data_dir / "flowtab.json.tmp"
    tmp.write_text(json.dumps(o, default=str), encoding="utf-8")
    tmp.replace(data_dir / "flowtab.json")
    return o


def _bn(v) -> str:
    v = _f(v)
    return "–" if v is None else f"{'-' if v < 0 else '+'}${abs(v) / 1e9:.1f}bn"


def _md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}" if d and len(d) >= 10 else (d or "")


def _cal(fl: dict, W: int, H: int, cls: str) -> str:
    path = (fl.get("vc") or {}).get("path") or []
    if len(path) < 3:
        return ""
    ys = [p["usd"] / 1e9 for p in path]
    lo, hi = min(0.0, min(ys)), max(1.0, max(ys)) * 1.12
    PL, PR, PT, PB = 46, 10, 18, 22
    iw, ih = W - PL - PR, H - PT - PB
    X = lambda i: PL + iw * i / max(1, len(path) - 1)  # noqa: E731
    Y = lambda v: PT + ih * (hi - v) / (hi - lo)  # noqa: E731
    o = [f'<svg class="{cls}" viewBox="0 0 {W} {H}" role="img" aria-label="Vol-control buying if the market stays calm, '
         f'cumulative, with the days big moves leave the 1-month window">',
         f'<line x1="{PL}" x2="{W - PR}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="#C2C2C2"/>']
    stp = 10 if hi > 30 else (5 if hi > 12 else 2)
    for t in range(stp, int(hi) + 1, stp * (2 if hi / stp > 6 else 1)):
        o.append(f'<line x1="{PL}" x2="{W - PR}" y1="{Y(t):.1f}" y2="{Y(t):.1f}" stroke="#EEF0F3"/>'
                 f'<text x="{PL - 5}" y="{Y(t) + 4:.1f}" text-anchor="end">${t}bn</text>')
    idx = {p["date"]: i for i, p in enumerate(path)}
    marks: list[list] = []                      # big days leaving the window; neighbours (<= 2 sessions) share a label
    for b in (fl.get("vc") or {}).get("big_days") or []:
        i = idx.get(b["leaves_1m"])
        if i is None:
            continue
        if marks and i - marks[-1][0] <= 2:
            marks[-1][1].append(b)
        else:
            marks.append([i, [b]])
    for k, (i, bs) in enumerate(marks):
        lab = " · ".join(f'{_md(b["date"])} {b["move"]:+.1f}%' for b in bs) + " out"
        right = X(i) < PL + iw * 0.6
        o.append(f'<line x1="{X(i):.1f}" x2="{X(i):.1f}" y1="{PT}" y2="{PT + ih}" stroke="{BLU}" stroke-dasharray="4 3"/>'
                 f'<text x="{X(i) + (3 if right else -3):.1f}" y="{PT + 10 + 14 * (k % 2)}" fill="{BLU}" '
                 f'text-anchor="{"start" if right else "end"}">{lab}</text>')
    o.append(f'<polygon fill="{BLU}" fill-opacity=".10" points="{X(0):.1f},{Y(0):.1f} '
             + " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(ys)) + f' {X(len(ys) - 1):.1f},{Y(0):.1f}"/>')
    o.append(f'<polyline fill="none" stroke="{BLU}" stroke-width="2" points="'
             + " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(ys)) + '"/>')
    o.append(f'<circle cx="{X(len(ys) - 1):.1f}" cy="{Y(ys[-1]):.1f}" r="4" fill="{BLU}"/>')
    step = max(1, len(path) // 5)
    ticks = list(range(0, len(path) - step // 2, step)) + [len(path) - 1]
    for i in ticks:
        anc = "end" if i == len(path) - 1 else ("start" if i == 0 else "middle")
        o.append(f'<text x="{X(i):.1f}" y="{H - 5}" text-anchor="{anc}">{_md(path[i]["date"])}</text>')
    o.append("</svg>")
    return "".join(o)


def _ladder(fl: dict) -> str:
    cta = fl.get("cta") or {}
    spot = _f(cta.get("last"))
    mv = cta.get("moves") or {}
    rows = []
    for f in cta.get("flips") or []:
        up = (_f(f.get("flip")) or 0) > (spot or 0)
        txt = (f'{f["window"]} trend flip · now {f["now"]} · '
               + ("a close above adds trend buying" if up else "a close below adds trend selling"))
        rows.append((_f(f["flip"]), GRN if up else RED, txt))
    for x in fl.get("lines") or []:
        k = _f(x["strike"])
        side = "customers long" if (_f(x.get("cust")) or 0) > 0 else "customers short"
        who = f' ({esc(x["player"])})' if x.get("player") and not str(x["player"]).startswith("auto-") else ""
        what = ("above: dealer hedge decay supports · below: dealers sell into the drop"
                if x["cp"] == "P" and (_f(x.get("cust")) or 0) > 0 and spot and k < spot
                else "dealers short gamma here: moves through it speed up")
        rows.append((k, AMB, f'{_md(x["expiry"])} {k:,.0f}{x["cp"]} · OI {int(x["oi"] or 0):,} · {side}{who} · {what}'))
    if spot:
        rows.append((spot, INK, f'S&amp;P 500 close · CTA +2%: {_bn(mv.get(2.0) or mv.get("2.0"))} · '
                                f'−2%: {_bn(mv.get(-2.0) or mv.get("-2.0"))}'))
    rows.sort(key=lambda r: -(r[0] or 0))
    return ('<table class="lad">' + "".join(
        f'<tr><td style="color:{c}">{v:,.0f}</td><td>{t}</td></tr>' for v, c, t in rows if v) + "</table>")


_DOT = {"g": GRN, "r": RED, "a": AMB, "n": "#9AA1AA"}


def lean_html(ln: dict) -> str:
    """The lean band: headline + gate, one row per player (dot = helps / hurts / caution / nothing), day + swing use."""
    if not ln or not ln.get("layers"):
        return ""
    t = (ln.get("tone") or ["", "n"])[1]
    col = {"g": GRN, "r": RED}.get(t, "#8A919A")
    bg = {"g": "#EAF5EE", "r": "#FBECEA"}.get(t, "#F3F4F6")
    rows = "".join(f'<li><i style="background:{_DOT.get(x["state"], "#9AA1AA")}"></i><div><b>{esc(x["name"])}: '
                   f'{esc(x.get("short") or "")}</b><span>{esc(x["value"])}</span><em>{esc(x["line"])}</em></div></li>'
                   for x in ln["layers"])
    return (f'<div class="lean" style="border-color:{col};background:{bg}"><h5 style="color:{col}">{esc(ln["headline"])}'
            f'</h5><div class="gt">{esc(ln.get("gate") or "")}</div><ul>{rows}</ul>'
            f'<div class="use">{esc(ln.get("day") or "")}<br>{esc(ln.get("swing") or "")}</div></div>')


def flow_body(fl: dict) -> str:
    if not fl or not (fl.get("vc") or {}).get("path"):
        return ""
    cl, rg, vc = fl.get("calm") or {}, fl.get("range") or {}, fl.get("vc") or {}
    gap, rank = _f(cl.get("gap")), _f(cl.get("rank"))
    if rank is not None and rank <= 0.02:
        gtxt, gcol = f"lowest {max(1, round(100 * rank))}% of days since {esc((cl.get('since') or '')[:4])} · calm priced before it came", RED
    elif rank is not None and rank >= 0.95:
        gtxt, gcol = "fear priced far above real moves", AMB
    else:
        gtxt, gcol = "normal gap", AX
    n2, lm = rg.get("n2") or 0, _f(rg.get("last_move"))
    rcol = RED if n2 >= 3 else (AMB if n2 else GRN)
    lmt = "–" if lm is None else (f"{lm:+.2f}%" if abs(lm) < 0.1 else f"{lm:+.1f}%")
    ltxt = "inside" if lm is not None and abs(lm) < 1.5 else "outside"
    exp = _f(vc.get("exposure"))
    tiles = (f'<div class="fl3"><div><span>Calm gate · VIX − realized</span><b style="color:{gcol}">{num(gap, 1)}</b>'
             f'<i>VIX {num(cl.get("vix"), 1)} vs {num(cl.get("rv21"), 1)} · {gtxt}</i></div>'
             f'<div><span>Range gate · 2% days in 1 month</span><b style="color:{rcol}">{n2}</b>'
             f'<i>last day {lmt} ({ltxt} the ±1.5% line) · 2% days either way turn the bid to selling</i></div>'
             f'<div><span>Vol-control funds</span><b>{"–" if exp is None else f"{100 * exp:.0f}%"}</b>'
             f'<i>invested now · if calm: {_bn(vc.get("end_usd"))} by {_md((vc.get("path") or [{}])[-1].get("date"))} · '
             f'one 5% day: {_bn(vc.get("shock"))}</i></div></div>')
    leaves = " · ".join(f'{_md(b["date"])} ({b["move"]:+.1f}%) leaves {_md(b["leaves_1m"])}'
                        for b in vc.get("big_days") or [])
    ln = fl.get("lean") or {}
    cal = ln.get("calendar") or []
    if cal:
        from trading_intel.flows.flow_lean import legend_text, strip_svg

        pal = {"ink": INK, "mut": AX, "rule": "#EEF0F3", "buy": BLU, "buy2": "#9DB3E6", "out1": BLU, "out3": "#7A4FB0",
               "opex": AMB, "hol": "#8A96A8"}
        chart = (f'<div class="yr">Next {len(cal)} sessions: vol-control buying if days stay small, and the dates that '
                 f'matter</div>' + strip_svg(cal, pal, 420, 230, "sm", 13) + strip_svg(cal, pal, 1150, 320, "lg", 13)
                 + f'<div class="flk">{esc(legend_text())}</div>')
    else:
        chart = '<div class="yr">Vol-control buying if days stay small (cumulative)</div>' + _cal(fl, 420, 170, "sm") \
            + _cal(fl, 1150, 300, "lg")
    return (lean_html(ln) + tiles + chart
            + (f'<div class="flk">{leaves}</div>' if leaves else "")
            + '<div class="yr">Price ladder · what each level triggers</div>' + _ladder(fl)
            + f'<div class="flk">closes of {esc(fl.get("asof"))} · lines from the position book of {esc(fl.get("lines_date"))} · '
              f'$ on assumed fund sizes: read the direction and the dates, not the exact amount</div>')
