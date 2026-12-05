"""SPX skew & vanna in the standard look (2026-12-04). Data = scripts/skew_vanna_report._collect (unchanged)."""

from __future__ import annotations

from typing import Any

from trading_intel import report_style as rs

_WINDOW = 5
_VERDICT = {
    "skew-crushed-on-rally": ("Skew crushed on the rally", "g", "Puts got cheaper vs calls as price rose."),
    "skew-crushed": ("Skew crushed, no rally", "a", "Wings got cheaper without a rally - watch for complacency."),
    "skew-bid-on-selloff": ("Skew bid on the selloff", "r", "Put demand is confirming the drop."),
    "skew-bid-into-rally": ("Skew bid into a rally", "a", "Hedging demand rising while price rises - caution."),
    "skew-steady": ("Skew steady", "n", "No re-mark worth calling."),
    "no-data": ("Not enough history yet", "n", "The banked surface needs more sessions."),
}


def _smile(rows: list[dict[str, Any]]) -> tuple[list[str], list[float | None]]:
    order = [("put", d) for d in (10, 15, 20, 25, 30, 35, 40, 45)] + [("atm", 50)] + \
            [("call", d) for d in (45, 40, 35, 30, 25, 20, 15, 10)]
    look = {(str(r["side"]).lower(), float(r["delta"])): r["iv"] for r in rows}
    labs, ys = [], []
    for side, d in order:
        if side == "atm":
            vals = [v for v in (look.get(("put", 50.0)), look.get(("call", 50.0))) if v is not None]
            ys.append(sum(vals) / len(vals) * 100 if vals else None)
            labs.append("ATM")
        else:
            v = look.get((side, float(d)))
            ys.append(v * 100 if v is not None else None)
            labs.append(f"{d}{side[0].upper()}")
    return labs, ys


def render(data: dict[str, Any], sym: str = "SPX") -> str:
    s, rd, vr = data["series"], data["read"], data["vanna"]
    label = rd.get("label", "no-data")
    title, tone, line = _VERDICT.get(label, _VERDICT["no-data"])
    if vr and vr.inverted:
        title += " · vanna flipped"
        line += " Dealer vanna at spot changed sign vs the earlier book (spot-up / vol-up risk)."
    last = s[-1] if s else None
    pct = rd.get("pctile")
    tiles = [(rs.num(rd.get("norm_skew"), 3), f"normalized skew · {pct * 100:.0f}th pct" if pct is not None
              else "normalized skew"),
             (rs.num(rd.get("d_skew"), 3, True), f"skew change {_WINDOW}d · SPX {rs.num((rd.get('d_spot') or 0) * 100, 1, True)}%"),
             (rs.num(last.atm * 100 if last and last.atm else None, 1), "ATM IV 30d"),
             (rs.num(vr.at_spot_now if vr else None, 1, True), "dealer vanna at spot $bn")]
    hero = rs.hero(f"{sym} skew & vanna · {rd.get('as_of', '')} · 30d rung", title, tiles, (line, tone))
    xs = [f"{p.d.month}/{p.d.day}" for p in s]
    secs = [rs.section("Skew vs SPX", "Normalized skew = (25Δ put − 25Δ call) / ATM. Rising = puts richer.",
                       rs.lines([("normalized skew", "o", [p.norm_skew for p in s])], xs, fmt="{:.2f}",
                                right=("SPX", "m", [p.spot for p in s]))),
            rs.section("Wing skews", "Vol points over ATM: put wing (orange) and call wing (blue).",
                       rs.lines([("put 25Δ − ATM", "o", [p.put_skew for p in s]),
                                 ("call 25Δ − ATM", "b", [p.call_skew for p in s])], xs, fmt="{:+.1f}", zero=True))]
    labs, now_y = _smile(data["smile_now"])
    _, prev_y = _smile(data["smile_prev"])
    sm = [("30d smile now", "b", now_y)]
    if any(v is not None for v in prev_y):
        sm.append((f"{_WINDOW} sessions ago (prior)", "n", prev_y))
    secs.append(rs.section("Smile now vs a week ago", "Left = puts, right = calls. IV in %.",
                           rs.lines(sm, labs, fmt="{:.1f}")))
    if vr:
        vs = [(f"vanna {vr.as_of_now}", "o", vr.now)]
        if vr.before:
            vs.append((f"{vr.as_of_before} (prior)", "n", vr.before))
        kv = rs.kv([("Zero line", f"<b>{rs.num(vr.zero_now) if vr.zero_now else 'none in range'}</b> (was {rs.num(vr.zero_before) if vr.zero_before else 'none'})"),
                    ("ES per vol pt", f"<b>{rs.num(vr.es_per_volpt_now, 0, True)}</b> (was "
                                      f"{rs.num(vr.es_per_volpt_before, 0, True)}) · + = dealers buy ES as vol rises"),
                    ("Vega at spot", f"<b>{rs.num(vr.vega_at_spot_now, 2, True)}</b> $bn per vol pt (was "
                                     f"{rs.num(vr.vega_at_spot_before, 2, True)})")])
        notes = rs.rows(("•", "a", n, "") for n in vr.notes)
        secs.append(rs.section("Dealer vanna by SPX level", "Read the shape and where it crosses zero, not the level.",
                               rs.lines(vs, vr.grid, fmt="{:,.0f}", zero=True, vline=vr.spot, xfmt=lambda x: f"{x:,.0f}")
                               + kv + notes))
    foot = ("Vanna from the end-of-day book with calls +, puts − (an inferred dealer book, not cleared inventory); both "
            "curves on today's spot grid. ES per vol pt = vanna $ at spot ÷ ($50 × spot). Descriptor, not a signal.")
    return rs.page(f"{sym} skew & vanna", hero, secs, foot)
