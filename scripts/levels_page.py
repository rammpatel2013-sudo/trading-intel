"""levels_page.py - created 2026-11-22. Renders scripts/cvxmap/data/levels.html from compass.json (its "levels" block
and the per-name vp_* / dv_* / tas_* fields - all from compass_daily, the one per-name table) and stagetab.json (its
"adbb" breadth block). Static HTML + inline SVG, phone-friendly, plain English. Display only (rule 4).

Sections: (1) is market breadth washed out - S&P 1500 advance-decline line with its 20-week bands and SPY below,
(2) price shelves for the index funds - where most shares traded over 3 months and 1 year, (3) the ETF grid table,
(4) stocks with one of their biggest dollar-volume days today.
Run: ``python scripts/levels_page.py [--dir scripts/cvxmap/data]`` (NAS: run_script.sh levels_page).
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "cvxmap" / "data"
INK, AX, GRN, RED, BLU, GRY = "#1F2328", "#6B7079", "#2F7D4F", "#B23A2E", "#3D63C9", "#C9CDD3"
WHERE_TXT = {"above value": "above its busy zone", "below value": "below its busy zone", "in value": "inside its busy zone"}


def esc(s) -> str:
    return html.escape("" if s is None else str(s))


def fx(v, fmt: str, mult: float = 1.0, suffix: str = "") -> str:
    return "–" if v is None else format(v * mult, fmt) + suffix


def money(v) -> str:
    if v is None:
        return "–"
    return f"${v / 1e9:.1f}B" if v >= 1e9 else f"${v / 1e6:.0f}M"


def ad_chart(b: dict, W: int = 900, H: int = 300) -> str:
    wk = b.get("weeks") or {}
    d, ad, lo, hi, mid, spy = (wk.get(k) or [] for k in ("dates", "ad", "lo", "hi", "mid", "spy"))
    n = len(d)
    if n < 10:
        return '<p class="none">Not enough weeks yet.</p>'
    PL, PR, PT, gap = 56, 10, 10, 18
    h1 = (H - PT - gap - 22) * 0.62
    h2 = (H - PT - gap - 22) - h1
    X = lambda i: PL + (W - PL - PR) * i / (n - 1)  # noqa: E731
    vals = [v for s in (ad, lo, hi) for v in s if v is not None]
    a0, a1 = min(vals), max(vals)
    Y1 = lambda v: PT + h1 * (1 - (v - a0) / ((a1 - a0) or 1))  # noqa: E731
    sv = [v for v in spy if v is not None]
    s0, s1 = (min(sv), max(sv)) if sv else (0, 1)
    top2 = PT + h1 + gap
    Y2 = lambda v: top2 + h2 * (1 - (v - s0) / ((s1 - s0) or 1))  # noqa: E731

    def line(series, Y, col, wid=1.6, dash=""):
        pts = [f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(series) if v is not None]
        return f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" stroke-width="{wid}" {dash}/>' if pts else ""
    o = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="advance-decline line with bands, SPY below">',
         f'<rect x="{PL}" y="{PT}" width="{W - PL - PR}" height="{h1:.1f}" fill="#FAFBFC" stroke="#E3E6EA"/>',
         f'<rect x="{PL}" y="{top2:.1f}" width="{W - PL - PR}" height="{h2:.1f}" fill="#FAFBFC" stroke="#E3E6EA"/>',
         line(hi, Y1, BLU, 1), line(lo, Y1, BLU, 1), line(mid, Y1, BLU, 1, 'stroke-dasharray="3 3"'),
         line(ad, Y1, INK, 2), line(spy, Y2, INK, 1.6)]
    for e in b.get("events") or []:
        if e["date"] in d:
            i = d.index(e["date"])
            col = GRN if e["kind"] == "below" else RED
            o.append(f'<line x1="{X(i):.1f}" x2="{X(i):.1f}" y1="{PT}" y2="{top2 + h2:.1f}" stroke="{col}" '
                     f'stroke-dasharray="4 3" stroke-opacity=".7"/>')
    o.append(f'<text x="{PL + 4}" y="{PT + 13}" class="t">A-D line (S&amp;P 1500) with 20-week bands</text>'
             f'<text x="{PL + 4}" y="{top2 + 13:.1f}" class="t">SPY</text>')
    seen = set()
    for i, s in enumerate(d):
        if s[:7] not in seen and s[5:7] in ("01", "04", "07", "10") and int(s[8:10]) <= 7:
            seen.add(s[:7])
            o.append(f'<text x="{X(i):.1f}" y="{H - 4}" text-anchor="middle">{s[:7]}</text>')
    o.append("</svg>")
    return "".join(o)


def breadth_section(b: dict) -> str:
    if not b:
        return ""
    read = b.get("read") or "not enough history yet"
    col = GRN if (b.get("read") or "").startswith("washed") else RED if (b.get("read") or "").startswith("stretched") else AX
    meaning = {
        "washed out (below lower band)": "More stocks have been falling than usual for long enough to push the line under "
                                         "its lower band. In the past this often came near a short-term low - but in a "
                                         "bear market it can come early and repeat.",
        "stretched up (above upper band)": "Unusually many stocks have been rising. A weaker warning than the washed-out "
                                           "signal; it matters more when the market is not in a strong uptrend.",
        "inside the bands": "Breadth is within its normal range. No signal.",
    }.get(b.get("read") or "", "")
    tr = []
    for e in reversed(b.get("events") or []):
        f = e.get("fwd") or {}
        tr.append(f'<tr><td>{esc(e["date"])}</td><td style="color:{GRN if e["kind"] == "below" else RED}">'
                  f'{"washed out" if e["kind"] == "below" else "stretched up"}</td><td>{e.get("weeks", 1)}</td>'
                  f'<td>{fx(e.get("spy"), ".2f")}</td>' + "".join(f'<td>{fx(f.get(k), "+.1f", 100, "%")}</td>' for k in ("4", "8", "13"))
                  + "</tr>")
    div = b.get("divergence")
    divtxt = {"index high, A-D not (thin)": "SPY is at a 6-month high but the A-D line is not: fewer stocks are carrying "
                                            "the rally.",
              "A-D high, index not (broad)": "The A-D line is at a 6-month high but SPY is not: strength is broader than "
                                             "the index shows."}.get(div or "", "No divergence: SPY and the A-D line agree.")
    t = b.get("today") or {}
    return (f'<section><h2>Is market breadth washed out?</h2><p>The advance-decline (A-D) line adds up, every day, how '
            f'many S&amp;P 1500 stocks rose minus how many fell. Each week it is compared with its own 20-week normal range '
            f'(the blue bands). Green dashed lines = weeks it closed under the lower band, red = over the upper band.</p>'
            f'<div class="big" style="color:{col}">{esc(read)}</div><p>{esc(meaning)}</p>'
            f'<p class="sm">This week: A-D {fx(b.get("ad"), ",.0f")} · lower band {fx(b.get("lower"), ",.0f")} · upper band '
            f'{fx(b.get("upper"), ",.0f")} · last session {t.get("up", "–")} up / {t.get("down", "–")} down. {esc(divtxt)}</p>'
            f'{ad_chart(b)}<details><summary>Every past band close and what SPY did next ({len(b.get("events") or [])})'
            f'</summary><div class="tw"><table><thead><tr><th>Week</th><th>Signal</th><th>Weeks in a row</th><th>SPY</th>'
            f'<th>4 wk</th><th>8 wk</th><th>13 wk</th></tr></thead><tbody>{"".join(tr)}</tbody></table></div>'
            f'<p class="sm">Our stock history starts {esc(b.get("start"))}, so there are only a few cases. Judge the rule on '
            f'its long record (StockCharts NYSE chart), not on these alone.</p></details></section>')


def shelf_chart(lv: dict, W: int = 420, H: int = 220) -> str:
    """Two side-by-side volume-at-price columns (1 year, 3 months) sharing one price axis, with the close marked."""
    a, b = lv.get("y1"), lv.get("m3")
    if not a:
        return ""
    lo_p = min(x["lo"] for x in (a, b) if x)
    hi_p = max(x["hi"] for x in (a, b) if x)
    PT, PB, PL = 8, 8, 52
    Y = lambda v: PT + (H - PT - PB) * (1 - (v - lo_p) / ((hi_p - lo_p) or 1))  # noqa: E731
    o = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="price shelves">']
    for k in range(5):
        v = lo_p + (hi_p - lo_p) * k / 4
        o.append(f'<text x="{PL - 4}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:,.0f}</text>'
                 f'<line x1="{PL}" x2="{W}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#EEF0F2"/>')
    colw = (W - PL - 20) / 2
    for c, (lab, p) in enumerate((("1 year", a), ("3 months", b))):
        if not p:
            continue
        x0 = PL + 10 + c * (colw + 10)
        bars = p["bars"]
        mx = max(bars) or 1
        step = (p["hi"] - p["lo"]) / len(bars)
        for i, s in enumerate(bars):
            y_top, y_bot = Y(p["lo"] + step * (i + 1)), Y(p["lo"] + step * i)
            in_va = p["val"] <= p["lo"] + step * (i + 0.5) <= p["vah"]
            o.append(f'<rect x="{x0:.1f}" y="{y_top:.1f}" width="{colw * 0.9 * s / mx:.1f}" height="{max(0.8, y_bot - y_top - 0.4):.1f}" '
                     f'fill="{BLU if in_va else GRY}" fill-opacity="{0.75 if in_va else 0.6}"/>')
        o.append(f'<line x1="{x0:.1f}" x2="{x0 + colw:.1f}" y1="{Y(p["poc"]):.1f}" y2="{Y(p["poc"]):.1f}" stroke="{INK}" stroke-width="1.4"/>'
                 f'<text x="{x0 + colw:.1f}" y="{Y(p["poc"]) - 3:.1f}" text-anchor="end" class="pl">busiest {p["poc"]:,.2f}</text>'
                 f'<text x="{x0:.1f}" y="{H - 1}" class="pl">{lab}</text>')
    if lv.get("close") is not None:
        y = Y(lv["close"])
        o.append(f'<line x1="{PL}" x2="{W}" y1="{y:.1f}" y2="{y:.1f}" stroke="{RED}" stroke-dasharray="5 3" stroke-width="1.4"/>'
                 f'<text x="{PL + 2}" y="{y - 3:.1f}" class="pl" style="fill:{RED}">close {lv["close"]:,.2f}</text>')
    o.append("</svg>")
    return "".join(o)


def _dvline(dv: dict | None) -> str:
    if not dv:
        return ""
    r = dv.get("rank")
    rk = f"#{r} of the last {dv.get('n')} days" if r else ""
    return (f'{money(dv.get("dv"))} traded today ({rk}; {fx(dv.get("x_avg20"), ".1f", 1, "x")} its 20-day average'
            f'{"; last day this big: " + esc(dv["last_comp"]) if dv.get("last_comp") else "; biggest in that window"})')


def index_section(rows: list) -> str:
    cards = []
    for lv in rows[:4]:
        m3 = lv.get("m3") or {}
        nodes = ", ".join(f'{n["px"]:,.2f}' for n in (m3.get("nodes") or []))
        cards.append(f'<div class="card"><h3>{esc(lv["symbol"])} <span class="sm">{fx(lv.get("ret1"), "+.2f", 100, "%")} today</span></h3>'
                     f'{shelf_chart(lv)}<p class="sm">Close {fx(lv.get("close"), ",.2f")} is <b>{esc(WHERE_TXT.get(lv.get("where") or "", "–"))}</b> '
                     f'(3-month busy zone {fx(m3.get("val"), ",.2f")}–{fx(m3.get("vah"), ",.2f")}, busiest price {fx(m3.get("poc"), ",.2f")}). '
                     f'{"Other shelves: " + nodes + ". " if nodes else ""}{_dvline(lv.get("dv"))}</p></div>')
    return (f'<section><h2>Price shelves for the index funds</h2><p>Each bar shows how many shares traded at that price: '
            f'long bars = prices where a lot of buying and selling happened, which price often reacts to again. Blue = the '
            f'busy zone holding 70% of the volume; the black line is the single busiest price; the red dashed line is the '
            f'last close. Built from daily bars, so these are zones, not exact prices, and they say nothing about who '
            f'bought or sold.</p><div class="cards">{"".join(cards)}</div></section>')


def grid_table(rows: list) -> str:
    tr = []
    for r in rows:
        w = r.get("vp_where")
        tr.append(f'<tr><td class="s">{esc(r["symbol"])}</td><td>{esc(r.get("grp"))}</td><td>{fx(r.get("close"), ",.2f")}</td>'
                  f'<td>{fx(r.get("ret1"), "+.1f", 100, "%")}</td><td>{fx(r.get("vp_poc_3m"), ",.2f")}</td>'
                  f'<td>{fx(r.get("vp_val_3m"), ",.2f")}–{fx(r.get("vp_vah_3m"), ",.2f")}</td>'
                  f'<td style="color:{GRN if w == "above value" else RED if w == "below value" else AX}">{esc(WHERE_TXT.get(w or "", "–"))}</td>'
                  f'<td>{fx(r.get("vp_poc_1y"), ",.2f")}</td><td>{"#" + str(r["dv_rank"]) if r.get("dv_rank") else "–"}</td>'
                  f'<td>{fx(r.get("tas_buy_pct"), ".0f", 100, "%")}</td></tr>')
    return (f'<section><h2>All ETFs we follow</h2><p>3-month busiest price and busy zone, where the last close sits, the '
            f'1-year busiest price, today\'s dollar-volume rank in the last ~13 months (#1 = biggest), and the share of '
            f'today\'s option money bought at the ask (our option tape).</p>'
            f'<div class="tw"><table><thead><tr><th>ETF</th><th>Group</th><th>Close</th><th>Day</th><th>3m busiest</th>'
            f'<th>3m busy zone</th><th>Close is</th><th>1y busiest</th><th>Volume rank</th><th>Tape bought</th></tr></thead>'
            f'<tbody>{"".join(tr)}</tbody></table></div></section>')


def unusual_section(rows: list, n_all: int) -> str:
    if not rows:
        return ('<section><h2>Biggest volume days today</h2><p class="none">No stock had one of its 10 biggest '
                'dollar-volume days today.</p></section>')
    tr = "".join(f'<tr><td class="s">{esc(r["symbol"])}</td><td>{esc(r.get("grp") or "")}</td><td>#{r["rank"]}</td>'
                 f'<td>{money(r.get("dv"))}</td><td>{fx(r.get("x_avg20"), ".1f", 1, "x")}</td>'
                 f'<td style="color:{GRN if (r.get("ret1") or 0) > 0 else RED}">{fx(r.get("ret1"), "+.1f", 100, "%")}</td>'
                 f'<td>{esc(WHERE_TXT.get(r.get("where") or "", "–"))}</td><td>{fx(r.get("dark_z"), "+.1f", 1, "σ")}</td>'
                 f'<td>{fx(r.get("tas_buy_pct"), ".0f", 100, "%")}</td><td>{esc(r.get("last_comp") or "none")}</td></tr>'
                 for r in rows)
    return (f'<section><h2>Biggest volume days today</h2><p>Stocks and funds that traded one of their 10 biggest dollar '
            f'amounts in the last ~13 months ({n_all} names in all, top {len(rows)} shown). A record day on a big drop '
            f'often marks forced selling or a change of owner; the price where it happened becomes a level to watch. '
            f'It does not tell you whether the big money bought or sold.</p><div class="tw"><table><thead><tr><th>Name</th>'
            f'<th>Group</th><th>Rank</th><th>Traded</th><th>vs 20-day avg</th><th>Day</th><th>Close is</th>'
            f'<th>Dark pool</th><th>Tape bought</th><th>Last day this big</th></tr></thead><tbody>{tr}</tbody></table></div>'
            f'<p class="sm">Dark pool = off-exchange short ratio vs its 20-day normal (FINRA). Tape bought = share of the '
            f'name\'s option money traded at the ask today (our option tape). Both are context: neither proves direction.</p></section>')


CSS = (f"body{{margin:0;font:15px/1.45 system-ui,sans-serif;color:{INK};background:#F4F5F7}}"
       "header{display:flex;gap:14px;align-items:baseline;flex-wrap:wrap;padding:14px 18px;background:#fff;border-bottom:1px solid #E3E6EA}"
       f"h1{{margin:0;font-size:22px}} .asof{{color:{AX}}} header a{{color:{BLU};margin-left:auto}}"
       "main{max-width:1200px;margin:0 auto;padding:12px}"
       "section{background:#fff;border-radius:8px;padding:12px 14px;margin:12px 0;box-shadow:0 1px 2px rgba(0,0,0,.05)}"
       f"h2{{margin:0 0 4px;font-size:18px}} h3{{margin:0;font-size:16px}} section>p{{margin:0 0 8px;color:{AX}}}"
       f".sm{{font-size:13px;color:{AX};font-weight:400}} .none{{color:{AX};font-style:italic}} .big{{font-size:22px;font-weight:700;margin:4px 0}}"
       ".cards{display:grid;grid-template-columns:1fr 1fr;gap:12px} .card{border:1px solid #EEF0F2;border-radius:8px;padding:8px}"
       ".tw{overflow-x:auto} table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}"
       "th,td{padding:4px 7px;text-align:right;white-space:nowrap;border-bottom:1px solid #EEF0F2}"
       f"th{{color:{AX};font-weight:600}} td.s,th:first-child{{text-align:left;font-weight:700}}"
       f"svg{{width:100%;height:auto}} svg text{{font:11px system-ui,sans-serif;fill:{AX}}} svg .pl{{font-size:10px;fill:{INK}}}"
       f"svg .t{{font-size:12px;fill:{INK};font-weight:600}} details summary{{cursor:pointer;color:{BLU};margin:6px 0}}"
       "@media(max-width:820px){.cards{grid-template-columns:1fr}}")


def page(o: dict) -> str:
    idx = o.get("index") or []
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Levels &amp; breadth</title><!-- levels.html - written by scripts/levels_page.py ({esc(o.get("built"))}); display only (rule 4). -->'
            f'<style>{CSS}</style></head><body><header><h1>Levels &amp; breadth</h1><span class="asof">closing data of {esc(o.get("asof"))}</span>'
            f'<a href="risk.html">Risk page</a></header><main>'
            f'{breadth_section(o.get("breadth") or {})}{index_section(idx)}{unusual_section(o.get("unusual") or [], o.get("n_unusual", 0))}'
            f'{grid_table(o.get("grid") or [])}<p class="sm">From compass_daily (daily bars, FINRA dark-pool file, our '
            f'option tape) for {o.get("n_symbols", 0)} names. '
            f'Daily bars cannot see single block trades, sweeps or dark-pool prints. Built {esc(o.get("built"))}.</p></main></body></html>')


def assemble(compass: dict, stage: dict) -> dict | None:
    """levels.html input from compass.json (levels block + per-name fields) and stagetab.json (adbb block)."""
    lv = compass.get("levels") or {}
    if not compass.get("date") and not stage.get("adbb"):
        return None
    names = compass.get("names") or {}
    grid = [{"symbol": s, **v} for s, v in names.items() if v.get("grp") not in (None, "stock")]
    grid.sort(key=lambda r: (r.get("grp") or "", r["symbol"]))
    return {"asof": compass.get("date") or (stage.get("adbb") or {}).get("asof"), "built": compass.get("generated"),
            "n_symbols": len(names), "breadth": stage.get("adbb") or {}, "index": lv.get("index") or [],
            "unusual": lv.get("unusual") or [], "n_unusual": lv.get("n_unusual", 0), "grid": grid}


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write(data_dir: Path = DATA_DIR) -> dict | None:
    o = assemble(_read(data_dir / "compass.json"), _read(data_dir / "stagetab.json"))
    if o is None:
        return None
    tmp = data_dir / "levels.html.tmp"
    tmp.write_text(page(o), encoding="utf-8", newline="\n")
    tmp.replace(data_dir / "levels.html")
    return o


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, default=DATA_DIR)
    a = ap.parse_args()
    o = write(a.dir)
    print("levels.html: no compass.json / stagetab.json" if o is None else f"levels.html: asof {o.get('asof')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
