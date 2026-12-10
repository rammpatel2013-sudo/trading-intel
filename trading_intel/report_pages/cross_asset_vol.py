"""Cross-asset vol board in the standard look (2026-12-10). Data = scripts/cross_asset_vol_report.collect.

Mithil 12/10: rebuild the Moontower "Cross-Asset Volatility Daily" on our data. Same questions, phone first: verdict
band + tiles, the bottom line in plain words, then one section per question with the chart carrying the story.
Every number is in the HTML (no scripts). Descriptor only (rule 4) - prices, not trade calls.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from trading_intel import report_style as rs
from trading_intel.report_pages import cross_asset_svg as cs
from trading_intel.vol import cross_asset as X
from trading_intel.vol import cross_asset_read as R


def _d(d: date) -> str:
    return d.strftime("%b %y") if isinstance(d, date) else str(d)


_p = R.ordinal


def _hero(d: dict) -> str:
    g, rows = d["gauges"], d["rows"]
    spy, uso = rows.get("SPY") or {}, rows.get("USO") or {}
    tiles = [(rs.num(g.get("vix"), 1), f"VIX · {_p(g.get('vix_pct'))} pct of year"),
             (f"{rs.num((spy.get('iv') or 0) * 100, 1)} / {rs.num((spy.get('rv') or 0) * 100, 1)}"
              if spy.get("iv") and spy.get("rv") else "–", "S&P implied / realized"),
             (rs.num(g.get("move"), 0), "MOVE (bond vol)"),
             (_p(uso.get("iv_pct")), "Oil IV, pct of its year") if uso.get("iv_pct") is not None else
             (_p(uso.get("cone_pos")), "Oil IV vs a year of oil moves")]
    return rs.hero(f"Cross-asset volatility · {d['day']:%a %m/%d} close", d["verdict"], tiles,
                   tone=("Prices, not trade calls", d["tone"]))


def _bottom(d: dict) -> str:
    body = rs.rows(("•", "i", s, "") for s in d["lines"])
    if d.get("hist_short"):
        body += rs.rows([("!", "a", "IV history still filling in",
                          f"{d['hist_short']} names have under a year of IV history; percentiles use what is there.")])
    return rs.section("Bottom line", "", body)


def _snapshot(d: dict) -> str:
    out = []
    for grp in X.GROUPS:
        rows = [r for r in d["ordered"] if r["group"] == grp]
        if not rows:
            continue
        chips = [(f'{r["sym"]}: {r["signal"]}', r["tone"]) for r in rows if r.get("signal")]
        out.append(f'<h2 style="font-size:15px;margin-top:8px">{rs.esc(grp)}</h2>' + cs.grid(rows, d["marks"])
                   + (f"<div>{rs.chips(chips)}</div>" if chips else ""))
    cap = ("1M IV = what options price for the next month (%). 1wk = change in a week. IV %ile = today against its "
           "own past year. IV−RV = implied minus what the price actually moved last month. Gap %ile = that gap "
           "against its year. Cone = IV against a year of realized moves (0 low, 100 high). 6M−1M below 0 = "
           "near-term stress. Orange = high (75+), blue = low (25-). Grey names = thin option market. "
           "✱ = matches the Cboe index for that market.")
    return rs.section("Snapshot", cap, "".join(out))


def _richcheap(d: dict) -> str:
    rows = d["ordered"]
    movers = sorted((r for r in rows if r.get("iv_1w") is not None), key=lambda r: r["iv_1w"], reverse=True)
    pick = movers[:4] + [r for r in movers[-4:] if r not in movers[:4]]
    body = (cs.scatter(rows) + "<h2 style='font-size:15px;margin-top:10px'>Biggest weekly moves</h2>"
            + rs.diverge([(r["sym"], r["iv_1w"], "") for r in pick], unit=" pts")
            + "<h2 style='font-size:15px;margin-top:10px'>Today vs its 1-year range</h2>" + cs.ranges(rows)
            + "<h2 style='font-size:15px;margin-top:10px'>Vol cone</h2>" + cs.cone(rows))
    return rs.section("Rich or cheap?", "Three ways to judge: against realized now (scatter), against its own year "
                      "(range), against a year of realized moves (cone).", body)


def _monitor(d: dict) -> str:
    cells = []
    for sym in ("SPY", "IEF", "LQD", "HYG", "USO", "GLD", "FXY", "CPER"):
        r = d["rows"].get(sym)
        if not r or not r.get("iv_series"):
            continue
        scale = 1e4 / X.DURATION[sym] if sym in X.DURATION else 100
        unit = " bp" if sym in X.DURATION else ""
        rv_map = dict(r["rv_series"])
        dates = [t for t, _ in r["iv_series"]]
        ivs = [v * scale for _, v in r["iv_series"]]
        rvs = [rv_map[t] * scale if t in rv_map else None for t in dates]
        val = f"{ivs[-1]:.0f}{unit} vs {rvs[-1]:.0f}" if rvs and rvs[-1] is not None else f"{ivs[-1]:.0f}{unit}"
        cells.append(rs.mini(f"{r['name']} ({sym})", ivs, "b", val, ys2=rvs,
                             xs=(_d(dates[0]), _d(dates[-1])) if len(dates) > 1 else ()))
    return rs.section("Implied vs realized, past year", "Solid = 1-month implied, dashed = 1-month realized. "
                      "Treasuries in basis points of yield (ETF vol ÷ duration, how MOVE is quoted).",
                      rs.minis(cells))


def _zs(d: dict) -> str:
    zs = d.get("zs") or {}
    if not zs:
        return ""
    dates = sorted({t for s in zs.values() for t, _ in s})
    if len(dates) < 20:
        return rs.section("Vol against its own history", "Not enough IV history yet (fills in as the back-fill lands).",
                          "<p class='cap'>–</p>")
    cols = {"SPY": "b", "IEF": "o", "USO": "g", "GLD": "a", "FXY": "p", "LQD": "r"}
    series = []
    for s, pts in zs.items():
        m = dict(pts)
        series.append((f"{X.NAME.get(s, s)}", cols.get(s, "m"), [m.get(t) for t in dates]))
    return rs.section("Vol against its own history", "Each line = 1-month IV in standard deviations from its own "
                      "average (+2 = far above normal). Puts different markets on one scale.",
                      rs.lines(series, dates, h=170, fmt="{:+.1f}", zero=True, xfmt=_d))


def _vix(d: dict) -> str:
    v = d.get("vix") or {}
    if not v.get("dates"):
        return ""
    xs = (_d(v["dates"][0]), _d(v["dates"][-1]))
    cells = [rs.mini("VIX", v["vix"], "b", rs.num(v["vix"][-1], 1), xs=xs),
             rs.mini("VVIX vs realized vol of VIX", v["vvix"], "o", f"{rs.num(v['vvix'][-1], 0)} vs "
                     f"{rs.num(v['rv_vix'][-1], 0)}", ys2=v["rv_vix"], xs=xs),
             rs.mini("VIX minus VIX6M", v["term"], "r", rs.num(v["term"][-1], 1, True)
                     + (" inverted" if (v["term"][-1] or 0) > 0 else ""), xs=xs)]
    if v.get("beta"):
        cells.append(rs.mini("VIX pts per 1% S&P move (63d)", v["beta"], "p", rs.num(v["beta"][-1], 2),
                             xs=(_d(v["beta_dates"][0]), _d(v["beta_dates"][-1]))))
    return rs.section("VIX and vol of vol", "Real Cboe indexes. VIX minus VIX6M above 0 = near-term stress. The beta "
                      "says how hard the VIX reacts to a 1% S&P move - more negative = more reactive.", rs.minis(cells))


def _us(d: dict) -> str:
    u = d.get("us") or {}
    parts = []
    lines = u.get("iv_lines")
    if lines and len(lines["dates"]) > 1:
        parts.append("<h2 style='font-size:15px'>1-month IV</h2>" + rs.lines(
            [("S&P", "b", lines["SPY"]), ("Russell", "o", lines["IWM"]), ("Nasdaq", "g", lines["QQQ"])],
            lines["dates"], fmt="{:.0f}", xfmt=_d))
        parts.append("<h2 style='font-size:15px;margin-top:8px'>Gap to the S&P (vol pts)</h2>" + rs.lines(
            [("Russell − S&P", "o", lines["IWM_SPY"]), ("Nasdaq − S&P", "g", lines["QQQ_SPY"])],
            lines["dates"], fmt="{:.0f}", zero=True, xfmt=_d))
        parts.append("<h2 style='font-size:15px;margin-top:8px'>25-delta skew (put IV minus call IV, pts)</h2>"
                     + rs.lines([("S&P", "b", lines["SPY_skew"]), ("Russell", "o", lines["IWM_skew"]),
                                 ("Nasdaq", "g", lines["QQQ_skew"])], lines["dates"], fmt="{:.0f}", xfmt=_d))
    for sym in ("SPY", "IWM"):
        sk_now, sk_wk = (u.get("skew_now") or {}).get(sym), (u.get("skew_wk") or {}).get(sym)
        if sk_now:
            ser = [("Today", "b", [sk_now.get(k) for k, _ in X.DELTAS])]
            if sk_wk:
                ser.append(("1 week ago (prior)", "m", [sk_wk.get(k) for k, _ in X.DELTAS]))
            parts.append(f"<h2 style='font-size:15px;margin-top:8px'>{X.NAME[sym]} skew by delta (1M)</h2>"
                         + rs.lines(ser, list(X.DELTA_LABELS), h=120, fmt="{:.0f}"))
        tm_now, tm_wk = (u.get("term_now") or {}).get(sym), (u.get("term_wk") or {}).get(sym)
        if tm_now:
            ser = [("Today", "b", [tm_now.get(t) for t in X.TENORS])]
            if tm_wk:
                ser.append(("1 week ago (prior)", "m", [tm_wk.get(t) for t in X.TENORS]))
            parts.append(f"<h2 style='font-size:15px;margin-top:8px'>{X.NAME[sym]} term structure</h2>"
                         + rs.lines(ser, list(X.TENOR_LABELS), h=110, fmt="{:.0f}"))
    return rs.section("US index vol", "Skew = how much more puts cost than calls. Term: a curve sloping down = "
                      "near-term worry; up = calm now, uncertainty later.", "".join(parts))


def _corr(d: dict) -> str:
    c = d.get("corr") or {}
    if not c.get("matrix"):
        return ""
    vals = [[None if v is None else v * 100 for v in row] for row in c["matrix"]]
    body = rs.heat(c["labels"], c["labels"], vals, fmt="{:.0f}", mode="change")
    cells = [rs.mini(t, [v * 100 for _, v in pts], "b", f"{pts[-1][1] * 100:+.0f}%",
                     xs=(_d(pts[0][0]), _d(pts[-1][0]))) for t, pts in d.get("roll") or [] if len(pts) > 1]
    return rs.section("Correlations, last month", "Daily moves, last 21 sessions (%). 10Y and JPY read as the yield "
                      "and USD/JPY (sign flipped). Green = move together, coral = opposite.",
                      body + "<h2 style='font-size:15px;margin-top:8px'>Rolling 1-month correlation</h2>" + rs.minis(cells))


def _gauges(d: dict) -> str:
    g = d["gauges"]
    items = [("VIX", f"{rs.num(g.get('vix'), 1)} ({rs.num(g.get('vix_1w'), 1, True)} wk, {_p(g.get('vix_pct'))} pct)"),
             ("VVIX", rs.num(g.get("vvix"), 0)), ("MOVE", f"{rs.num(g.get('move'), 0)} bp"),
             ("7-10Y est.", f"{rs.num(g.get('ief_bp'), 0)} bp (realized {rs.num(g.get('ief_rv_bp'), 0)})"),
             ("20Y+ est.", f"{rs.num(g.get('tlt_bp'), 0)} bp (realized {rs.num(g.get('tlt_rv_bp'), 0)})"),
             ("S&P skew", f"{rs.num(g.get('spy_skew'), 1)} pts (put/call {rs.num(g.get('spy_ratio'), 2)})"),
             ("R2K skew", f"{rs.num(g.get('iwm_skew'), 1)} pts (put/call {rs.num(g.get('iwm_ratio'), 2)})"),
             ("R2K − S&P", f"{rs.num(g.get('iwm_spy'), 1, True)} pts"),
             ("NDX − S&P", f"{rs.num(g.get('qqq_spy'), 1, True)} pts")]
    marks = "".join(f"<div>{rs.esc(s)} ✱ vs {rs.esc(m['label'])} {m['ref']:.1f}: {m['diff']:+.1f}"
                    f"{' ok' if m['ok'] else ' — check'}</div>" for s, m in d["marks"].items())
    return rs.section("Key gauges", "", rs.kv((k, rs.esc(v)) for k, v in items)
                      + (rs.details("✱ cross-checks against Cboe indexes", f'<div class="card">{marks}</div>')
                         if marks else ""))


def _howto() -> str:
    txt = ("Implied vol (IV) = what options charge for the next month's moves. Realized vol (RV) = how much the price "
           "actually moved over the past month (average of close-to-close and Yang-Zhang). IV below RV right after a "
           "sell-off is normal: RV looks back, IV looks forward and expects calm. Percentiles use one year, so a "
           "'low' reading can still be high over ten years. Thin option markets (grey) are noisier. ETFs stand in "
           "for indexes (SPY for the S&P, FEZ Euro Stoxx, EWG DAX, EWJ Nikkei, FXY yen, FXE euro, CPER copper). "
           "Treasury bp vol = ETF IV ÷ approx. duration (IEF 7.1, TLT 16.3) - an estimate; the real MOVE is shown "
           "beside it. This page describes prices. It is not a trade call and ignores costs.")
    return rs.section("How to read this", "", rs.details("Open", f'<div class="card">{rs.esc(txt)}</div>'))


def render(d: dict[str, Any]) -> str:
    foot = ("Data: our NAS - daily bars, chain-bank chains (CVForge), compass IV history, Cboe VIX / VVIX / MOVE / "
            f"VXN / RVX. Built {d.get('built', '')}. Descriptor only.")
    return rs.page("Cross-asset volatility", _hero(d),
                   [_bottom(d), _snapshot(d), _richcheap(d), _monitor(d), _zs(d), _vix(d), _us(d), _corr(d),
                    _gauges(d), _howto()], foot=foot)
