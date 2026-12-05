"""Tape pillar in the standard report look (2026-12-04; was synthesis/brief_tape_render.tape_section's own HTML).
sections(t) -> section strings for rs.page. t = brief_tape.tape_context(session) (+ optional "full_book")."""

from __future__ import annotations

from typing import Any

from trading_intel import report_style as rs

_POSTURE = {"press": "g", "selective": "a", "stand aside": "r"}


def _pct(x: float | None, nd: int = 0) -> str:
    return "–" if x is None else f"{x * 100:.{nd}f}%"


def _f(x: float | None, d: int = 1) -> str:
    return "–" if x is None else rs.num(float(x), d)


def sections(t: dict[str, Any]) -> list[str]:
    if not t:
        return []
    p = t.get("posture") or {}
    word = p.get("word") or "selective"
    why = "; ".join(p.get("why") or []) or "mixed signals"
    chk = t.get("checklist") or []
    rws = rs.rows(("✓" if b["state"] == "yes" else "✗" if b["state"] == "no" else "–",
                   "g" if b["state"] == "yes" else "r" if b["state"] == "no" else "n", str(b["item"]), str(b["detail"]))
                  for b in chk)
    w = t.get("washout") or {}
    ftd = t.get("ftd") or {}
    sh = t.get("shock") or {}
    fb = t.get("full_book") or {}
    notes = [("•", "a", f"Washout {_f(w.get('score'))} / 6",
              ", ".join(f"{k} {_f(v)}" for k, v in (w.get("items") or {}).items())
              + ". Lows without a washout get retested more often."),
             ("•", "n", f"Rally state: {ftd.get('state') or '–'}"
              + (f" - day {ftd['attempt_day']}" if ftd.get("attempt_day") else ""),
              f"A follow-through fails if SPX closes below the rally low ({_f(ftd.get('low'), 0)}).")]
    if sh.get("n"):
        n20 = sh.get("shock_20d_n") or 0
        notes.append(("•", "n", f"After a +30% VIX day ({sh['n']} times, last {sh.get('last')})",
                      (f"SPX 20 days later averaged {_pct(sh.get('shock_20d'), 1)}, up {_pct(sh.get('shock_20d_up'))} "
                       f"of {n20} scored, vs {_pct(sh.get('base_20d'), 1)} on any day. Small sample."
                       if n20 else "none has 20 days of data after it yet.")))
    if fb:
        notes.append(("•", "r" if "neg" in str(fb.get("label", "")).lower() else "g",
                      f"Dealer gamma, full book: {fb.get('label')}",
                      f"at {_f(fb.get('spot'), 0)}, flip {_f(fb.get('flip'), 0)} (book of {fb.get('as_of')})."))
    head = (rs.chips([(f"Posture: {word.upper()}", _POSTURE.get(word, "n"))])
            + f'<p class="cap" style="margin:4px 0">Why: {rs.esc(why)}. Press = add risk; selective = only the best '
              f'setups; stand aside = protect.</p>'
            + (f'<p style="margin:2px 0 6px"><b>{rs.esc(t.get("vol_read"))}</b></p>' if t.get("vol_read") else ""))
    out = [rs.section(f"Is it a bottom? {t.get('checked', 0)} of {t.get('checkable', 0)} checks",
                      "– = that data is not banked yet.", head + rws + rs.details("Washout, rally state, gamma",
                                                                                  rs.rows(notes)))]
    sb = t.get("stockbee") or {}
    if sb:
        pairs = [("Up 4%+ / down 4%+", sb.get("up4"), sb.get("down4")),
                 ("Up / down 25% in a qtr", sb.get("up25q"), sb.get("down25q")),
                 ("New highs / lows", sb.get("new_highs"), sb.get("new_lows"))]
        bars = rs.diverge([(lab, None if a is None or b is None else float(a) - float(b), "") for lab, a, b in pairs],
                          unit="", lab_w=130, texts=[f"{a if a is not None else '–'} / {b if b is not None else '–'}"
                                                     for _, a, b in pairs])
        kv = rs.kv([("Above 40/50d", f"{sb.get('pct_above_40', '–')}% / {sb.get('pct_above_50', '–')}%"),
                    ("Up-volume", _pct(sb.get("up_share"))),
                    ("Setups", f"{sb.get('setups_base', '–')} tight bases / {sb.get('setups_pullback', '–')} "
                               "pullbacks")])
        out.append(rs.section(f"Breadth, S&P 500 names (Stockbee) · {sb.get('as_of') or ''}",
                              "Bar = up count minus down count. Many 4% up days and setups = healthy tape.", bars + kv))
    board = t.get("board") or []
    if board:
        grid = rs.checks([f"{r['symbol']} {_f(r['close'], 2)} ({r['chg']:+.2f}%)" for r in board],
                         ["10d", "21d", "50d", "200d"],
                         [[r.get(k) for k in ("above_10", "above_21", "above_50", "above_200")] for r in board])
        offs = rs.hbars([(r["symbol"], abs(r["off_high"]), "r" if abs(r["off_high"]) > 10 else "a"
                          if abs(r["off_high"]) > 3 else "g", f"{r['off_high']:.1f}%") for r in board], lab_w=60)
        out.append(rs.section("Price board", "✓ = closed above that average.", grid
                              + '<p class="cap" style="margin:8px 0 0">Distance off the high</p>' + offs))
    return out
