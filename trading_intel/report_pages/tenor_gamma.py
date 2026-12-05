"""SPX dealer gamma & vega by tenor in the standard look (2026-12-04). Data = scripts/tenor_gamma_report.build_obj."""

from __future__ import annotations

from typing import Any

from trading_intel import report_style as rs

_COL = {"1d": "o", "2d_1w": "a", "1w_1m": "g", "gt_1m": "p", "total": "i"}
_SHORT = {"1d": "1 day", "2d_1w": "2d–1w", "1w_1m": "1w–1m", "gt_1m": "> 1m"}


def render(obj: dict[str, Any]) -> str:
    g, v = obj.get("gamma") or {}, obj.get("vega") or {}
    buckets = [(b["key"], b["label"]) for b in obj.get("buckets") or []]
    spot = obj.get("spot")
    if not g:
        return rs.page("Tenor gamma", rs.hero("SPX gamma by tenor", "No book for this day", ()), [])
    t = g["total"]
    neg = (t.get("at_spot") or 0) < 0
    title = (f"Dealers short gamma at spot ({rs.num(t['at_spot'], 1)} $bn per 1%)" if neg
             else f"Dealers long gamma at spot (+{rs.num(t['at_spot'], 1)} $bn per 1%)")
    biggest = max(buckets, key=lambda kb: abs(g["buckets"][kb[0]]["at_spot"]), default=None)
    tiles = [(rs.num(spot), "SPX"), (rs.num(t.get("zero_cross")), "total gamma flip"),
             (rs.num(t["at_spot"], 1, True), "gamma at spot $bn / 1%"),
             (rs.num((v.get("buckets") and sum(b["naive"] for b in v["buckets"].values())), 0, True)
              if v else "–", "vega $mn / vol pt")]
    pill = (f"Most of it in {_SHORT.get(biggest[0], biggest[1])} "
            f"({g['buckets'][biggest[0]].get('share_pct') or 0:.0f}%)", "r" if neg else "g") if biggest else None
    hero = rs.hero(f"SPX gamma & vega by tenor · {obj.get('asof')} close", title, tiles, pill)
    series = [(_SHORT.get(k, lab), _COL.get(k, "n"), g["buckets"][k]["curve"]) for k, lab in buckets]
    series.append(("total", "i", t["curve"]))
    secs = [rs.section("Dealer gamma vs SPX level", f"{g.get('units', '')}. Each line = one tenor; black = total.",
                       rs.lines(series, g["grid"], fmt="{:,.0f}", zero=True, vline=spot,
                                xfmt=lambda x: f"{x:,.0f}", h=170))]
    chg = obj.get("change_1w") or {}
    items = [(_SHORT.get(k, lab), g["buckets"][k]["at_spot"], "") for k, lab in buckets]
    texts = [f"{g['buckets'][k]['at_spot']:+.1f} · flip {rs.num(g['buckets'][k].get('zero_cross'))}"
             + (f" · 1w {chg[k]:+.1f}" if chg.get(k) is not None else "") for k, _ in buckets]
    secs.append(rs.section("Gamma at spot by tenor", "$bn per 1% move, with each tenor's own flip.",
                           rs.diverge(items, unit="", lab_w=50, texts=texts)))
    if v:
        vi = [(_SHORT.get(k, lab), v["buckets"][k]["naive"], "") for k, lab in buckets]
        vt = [f"{v['buckets'][k]['naive']:+,.0f} · all-short {v['buckets'][k]['short_all']:+,.0f}"
              for k, _ in buckets]
        secs.append(rs.section("Dealer vega by tenor", "$mn per vol point, dealers long calls / short puts. All-short = if customers own every option.",
                               rs.diverge(vi, unit="", lab_w=50, texts=vt)))
    fac = (obj.get("factors") or {}).get("cards") or []
    if fac:
        rows = [("▲" if c.get("zone", "").endswith("buy") else "▼" if c.get("zone", "").endswith("sell") else "•",
                 "g" if c.get("zone", "").endswith("buy") else "r" if c.get("zone", "").endswith("sell") else "n",
                 f"{c.get('name')} {c.get('z', 0):+.1f}z · {c.get('badge', '')}", c.get("sentence", ""))
                for c in fac if c.get("found")]
        secs.append(rs.section("Factor cards", "", rs.rows(rows)))
    read = "".join(f'<div class="card">{rs.esc(x)}</div>' for x in obj.get("read") or [])
    secs.append(rs.section("More", "", rs.details("The read as text", read)))
    foot = ("Naive dealer book: dealers long calls, short puts. Black-Scholes, rates and dividends zero, each strike's "
            "own IV. Positioning read, not a trade signal.")
    return rs.page(f"SPX tenor gamma {obj.get('asof')}", hero, secs, foot)
