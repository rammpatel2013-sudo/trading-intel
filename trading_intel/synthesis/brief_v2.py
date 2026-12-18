"""brief_v2.py - created 2026-12-04. The daily brief in the standard report look (trading_intel/report_style.py).

Mithil 12/03-12/04: "still too much to read", "lots of that can be added to visual", "do for all. standard format".
Same context as before (daily_brief.build_brief_context) - only the page changes. Order = what he needs before the open:
verdict + numbers -> today's SPX ladder -> if/then lines -> index and Mag7 vs their flip -> option flow -> rails ->
vol -> calendar; the long text (full read, letters, tracker, self-checks) is folded away. The old page stays in
daily_brief_render.render_html (MCP and tests still use it). Descriptor only (rule 4).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from trading_intel import report_style as rs


def _f(x: object) -> float | None:
    try:
        return None if x is None else float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _day(ctx: dict[str, Any]) -> str:
    try:
        return date.fromisoformat(str(ctx.get("as_of"))[:10]).strftime("%a %m/%d")
    except ValueError:
        return str(ctx.get("as_of") or "")


def _hero(ctx: dict[str, Any]) -> str:
    card = ctx.get("odte_card") or {}
    ix = {i.get("symbol"): i for i in ctx.get("indices") or []}
    spx = ix.get("SPX") or {}
    vix = ctx.get("vix") or {}
    pre = (ctx.get("pre_open_spot") or {}).get("spot") or card.get("forward") or spx.get("spot")
    flip = _f(card.get("switch_0dte")) or _f(spx.get("flip"))
    prev = _f(card.get("prior_close")) or _f(spx.get("prev_close"))
    neg = (card.get("regime") or {}).get("key") == "neg" or (pre and flip and pre < flip)
    title = "Dealers short gamma - moves get bigger" if neg else "Dealers long gamma - moves get damped"
    chg = f"{(pre / prev - 1) * 100:+.1f}% vs close" if pre and prev else "pre-open"
    gap = f"{rs.num(pre - flip, 0, True)} pts" if pre and flip else ""
    term = _f(vix.get("term"))
    tiles = [
        (rs.num(_f(pre)), f"SPX {chg}"),
        (rs.num(flip), f"gamma flip · {gap}"),
        (rs.num(_f(vix.get("vix")), 1), "VIX · " + ("calm curve" if term is not None and term < 0 else "stressed curve")),
        (f"±{rs.num(_f(card.get('straddle')))}", "0DTE straddle (pts)"),
    ]
    mr = (ctx.get("market_read") or {}).get("regime") or {}
    state = str(mr.get("state") or "")
    tone = ("Trend: " + state.replace("-", " "), "g" if "bull" in state else "r" if "bear" in state else "a") if state else None
    return rs.hero(f"Daily brief · {_day(ctx)} · before the open", title, tiles, tone)


def _lean(ctx: dict[str, Any]) -> str:
    """2026-12-04: the rule-following funds (vol-control, CTA, dealer hedges) + the calm / front-stress gates, and the
    63-session flow calendar (trading_intel/flows/flow_lean.py)."""
    ln = ctx.get("flow_lean") or {}
    if not ln.get("layers"):
        return ""
    from trading_intel.flows.flow_lean import legend_text, strip_svg

    ic = {"g": "●", "r": "●", "a": "●", "n": "○"}
    items = [(ic.get(x["state"], "○"), x["state"], f'{x["name"]}: {x.get("short") or ""}', x["value"])
             for x in ln["layers"]]
    tone = ln.get("tone") or ["", "n"]
    head = (f'<div class="card"><b>{rs.esc(ln["headline"])}</b> <span class="tone {tone[1]}">{rs.esc(tone[0])}</span>'
            f'<br><span class="cap">{rs.esc(ln.get("gate") or "")}</span></div>')
    pal = {"ink": "var(--ink)", "mut": "var(--mut)", "rule": "var(--rule)", "buy": "var(--b)", "buy2": "var(--n)",
           "out1": "var(--b)", "out3": "var(--o)", "opex": "var(--a)", "hol": "var(--n)"}
    cal = ln.get("calendar") or []
    chart = (strip_svg(cal, pal, rs.W, 200, "c") + f'<p class="cap">{rs.esc(legend_text())}</p>') if cal else ""
    use = rs.rows([("▸", "n", ln.get("day") or "", ""), ("▸", "n", ln.get("swing") or "", "")])
    return rs.section("Which way the rule-following funds lean",
                      "Funds that trade on rules, not on price: who buys or sells, and when.",
                      head + rs.rows(items) + use
                      + (f'<h2 style="margin-top:8px">Flow calendar · next {len(cal)} sessions</h2>' + chart if chart else ""))


def _ladder(ctx: dict[str, Any]) -> str:
    card = ctx.get("odte_card") or {}
    if not card.get("found"):
        return ""
    lv = card.get("levels") or {}
    spot = _f((ctx.get("pre_open_spot") or {}).get("spot")) or _f(card.get("forward"))  # same spot as the hero
    levels: list[tuple[float, str, str]] = []
    if (lv.get("cap") or {}).get("strike"):
        levels.append((float(lv["cap"]["strike"]), "cap (call OI)", "b"))
    if (lv.get("floor") or {}).get("strike"):
        levels.append((float(lv["floor"]["strike"]), "floor (put OI)", "o"))
    if card.get("switch_0dte"):
        levels.append((float(card["switch_0dte"]), "today's flip", "a"))
    if card.get("board_switch"):
        levels.append((float(card["board_switch"]), "board flip", "m"))
    rng = (card.get("ranges") or {}).get("80%")
    sig = card.get("one_sigma")
    bands = []
    if rng:
        bands.append((float(rng[0]), float(rng[1]), "b", "80% of closes land in"))
    if sig and not rng:
        bands.append((float(sig[0]), float(sig[1]), "b", "1σ day range"))
    if not spot or not levels:
        return ""
    body = rs.ladder(levels, spot, bands)
    below = card.get("switch_0dte") and spot < float(card["switch_0dte"])
    cap = ("Under the flip: dealers sell into drops, so dips can run to the floor."
           if below else "Over the flip: dealers buy dips and sell rips, so moves slow.")
    return rs.section("Today's SPX map", cap + f" Levels from the {card.get('label') or 'morning'}.", body)


def _if_then(ctx: dict[str, Any]) -> str:
    card = ctx.get("odte_card") or {}
    pl = card.get("plan") or {}
    if (pl.get("ours") or {}).get("found"):   # 2026-12-17: Today's plan (ours beside Doc's) replaces the box
        from trading_intel.synthesis.day_plan import plan_html

        return plan_html(pl["ours"], pl.get("doc"))
    icon = {"up": ("▲", "g"), "down": ("▼", "r"), "range": ("↔", "a")}
    items = [(*icon.get(x.get("icon"), ("•", "n")), str(x.get("if") or ""), str(x.get("then") or ""))
             for x in card.get("if_then") or []]
    return rs.section("If / then", "What each level means if price gets there today.", rs.rows(items))


def _board(ctx: dict[str, Any]) -> str:
    ix = ctx.get("indices") or []
    if not ix:
        return ""
    bars = rs.diverge([(i.get("symbol", ""), _f(i.get("spot_vs_flip_pct")), "") for i in ix])
    tr = rs.trend_rows([(str(i.get("symbol")), i.get("flip_series") or [], f"flip {rs.num(_f(i.get('flip')), 1)}",
                         "r" if (_f(i.get("spot_vs_flip_pct")) or 0) < 0 else "g") for i in ix])
    return rs.section("Index vs its gamma flip", "Bars: price vs flip (left = below, moves bigger). Lines: the flip, "
                      "last 10 sessions.", bars + tr)


def _mag7(ctx: dict[str, Any]) -> str:
    m = [x for x in ctx.get("mag7") or [] if x.get("found", True)]
    if not m:
        return ""
    items = sorted(((x.get("symbol", ""), _f(x.get("vs_flip")), "") for x in m), key=lambda t: t[1] or 0)
    below = sum(1 for _, v, _ in items if v is not None and v < 0)
    return rs.section("Mag7 vs their flip", f"{below} of {len(items)} are below their flip.", rs.diverge(items))


def _flows(ctx: dict[str, Any]) -> str:
    fl = (ctx.get("flows") or [])[:8]
    if not fl:
        return ""
    items = []
    for f in fl:
        buy = str(f.get("label")) == "accumulation"
        tilt = _f(f.get("buy_tilt"))
        txt = f"${rs.big(_f(f.get('premium')))}" + (f" · {tilt * 100:.0f}% buy" if tilt is not None else "")
        items.append((str(f.get("root")), _f(f.get("premium")), "g" if buy else "r", txt))
    return rs.section("Biggest option flow · 5 days", "Bar = premium traded. Green = building (accumulation), "
                      "coral = unwinding.", rs.hbars(items, lab_w=60))


def _rails(ctx: dict[str, Any]) -> str:
    em = ctx.get("em_levels") or {}
    rows = em.get("rows") or []
    spot = _f(em.get("current_spot"))
    if not rows or not spot:
        return ""
    items = [(str(r.get("tenor")), float(r["lower"]), float(r["upper"]), spot, str(r.get("status") or ""))
             for r in rows if r.get("lower") and r.get("upper")]
    return rs.section("Where price sits in its expected moves", "Dot = price. Amber = near an edge.", rs.range_bars(items))


def _vol(ctx: dict[str, Any]) -> str:
    v = ctx.get("vix") or {}
    sk = ctx.get("vol_skew") or {}
    if not v:
        return ""
    cols = rs.columns([("VIX 9D", _f(v.get("vix9d")), "b"), ("VIX", _f(v.get("vix")), "b"),
                       ("VIX 3M", _f(v.get("vix3m")), "b")])
    term = _f(v.get("term"))
    vrp = _f(v.get("vrp"))
    rr = _f(sk.get("rr_pctile"))
    c = [("calm curve" if term is not None and term < 0 else "stressed curve", "g" if term is not None and term < 0 else "r"),
         (("moves bigger than priced" if vrp is not None and vrp < 0 else "options pricier than moves"),
          "r" if vrp is not None and vrp < 0 else "g")]
    if rr is not None:
        c.append((f"puts {'bid' if rr > 0.8 else 'normal'} ({rr * 100:.0f}th pct)", "a" if rr > 0.8 else "g"))
    if v.get("vvix") is not None:
        c.append((f"VVIX {rs.num(_f(v.get('vvix')), 0)}", "a" if (_f(v.get("vvix")) or 0) > 100 else "n"))
    if sk.get("cor1m") is not None:
        c.append((f"correlation {rs.num(_f(sk.get('cor1m')), 1)}", "n"))
    return rs.section("Volatility", "Rising left to right = calm (contango).", cols + rs.chips(c))


def _calendar(ctx: dict[str, Any]) -> str:
    ev = (ctx.get("expiry_clock") or {}).get("events") or []
    return rs.section("Coming up", "", rs.chips((f"{e.get('label')} · {e.get('days_to')}d", "a" if (e.get("days_to") or 99) <= 5
                                                 else "n") for e in ev[:5]))


def _folded(ctx: dict[str, Any]) -> str:
    read = "".join(f'<div class="card"><b>{rs.esc(str(x.get("t")))}</b>{rs.esc(str(x.get("s")))}</div>'
                   for x in ctx.get("book_read") or [])
    letters = "".join(f'<div class="card"><b>{rs.esc(str(x.get("src")))}</b> · {rs.esc(str(x.get("age_label") or ""))}'
                      f'<br>{rs.esc(str(x.get("text") or "")[:260])}</div>' for x in ctx.get("letters") or [])
    trig = "".join(f'<div class="card"><b>{rs.esc(str(t.get("trigger")))}</b> → {rs.esc(str(t.get("consequence")))}'
                   f' <span class="cap">({rs.esc(str(t.get("source")))})</span></div>'
                   for t in (ctx.get("market_read") or {}).get("triggers") or [])
    trk = "".join(f'<span class="chip {"g" if str(t.get("dir")).lower().startswith("bull") else "r"}">'
                  f'{rs.esc(str(t.get("ticker")))}</span>' for t in (ctx.get("tracker") or [])[:30])
    chk = "".join(f'<div><span class="dot {"g" if c.get("status") == "ok" else "a" if c.get("status") == "warn" else "r"}">'
                  f'</span><b>{rs.esc(str(c.get("name")))}</b> {rs.esc(str(c.get("detail") or ""))}</div>'
                  for c in ctx.get("checks") or [])
    body = (rs.details("The full read", read) + rs.details("Triggers to watch", trig)
            + rs.details(f"Letters ({len(ctx.get('letters') or [])})", letters)
            + rs.details("Names in the letters", f'<div class="card">{trk}</div>' if trk else "")
            + rs.details("Self-checks", f'<div class="card">{chk}</div>' if chk else ""))
    return rs.section("More", "Tap to open.", body)


def render_v2(ctx: dict[str, Any]) -> str:
    foot = (f"Data: index book {rs.esc(str((ctx.get('data_dates') or {}).get('spx_bar') or ''))}, VIX "
            f"{rs.esc(str((ctx.get('data_dates') or {}).get('vix') or ''))}. Dealer side assumed from open interest "
            f"(customers long puts / short calls) - a read, not cleared positions. Not a signal.")
    return rs.page(f"Daily brief {ctx.get('as_of')}", _hero(ctx),
                   [_lean(ctx), _ladder(ctx), _if_then(ctx), _board(ctx), _mag7(ctx), _flows(ctx), _rails(ctx), _vol(ctx),
                    _calendar(ctx), _folded(ctx)], foot)
