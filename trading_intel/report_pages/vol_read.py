"""SPX vol read (Lakha checks + fear release) in the standard look (2026-12-04). Data = synthesis.vol_read.build."""

from __future__ import annotations

from typing import Any

from trading_intel import report_style as rs

_ICON = {1: ("▲", "g"), 0: ("◆", "a"), -1: ("▼", "r"), None: ("•", "n")}
_BAND = {"Constructive": "g", "Mixed": "a", "Defensive": "r"}


def render(vr: dict[str, Any]) -> str:
    if not vr.get("found"):
        return rs.page("SPX vol read", rs.hero("SPX vol read", str(vr.get("reason", "no data")), ()), [])
    v = vr["verdict"]
    tone = _BAND.get(v["band"], "n")
    checks = vr["checks"]
    n_pos = sum(1 for c in checks if c["score"] == 1)
    n_neg = sum(1 for c in checks if c["score"] == -1)
    tiles = [(f"{v['score']:+d}/{v['of']}", "check score"), (str(n_pos), "constructive"),
             (str(len(checks) - n_pos - n_neg), "neutral"), (str(n_neg), "defensive")]
    hero = rs.hero(f"SPX vol read · {vr['as_of']} close", f"{v['band']} · {v['text']}"[:90], tiles,
                   (vr["fear_release"]["line"][:140], tone))
    bar = rs.stack([(n_neg, "r", f"▼ {n_neg}"), (len(checks) - n_pos - n_neg, "n", f"◆ {len(checks) - n_pos - n_neg}"),
                    (n_pos, "g", f"▲ {n_pos}")])

    def row(c: dict[str, Any]) -> tuple[str, str, str, str]:
        ic, col = _ICON.get(c["score"], _ICON[None])
        verdict = str(c.get("verdict") or "").strip(" -")
        return ic, col, f"{c['name']}: {verdict}" if verdict else str(c["name"]), str(c["value"]).strip(" -") or ""

    secs = [rs.section("The checks", "Each check scores +1 / 0 / −1.", bar + rs.rows(row(c) for c in checks))]
    if vr.get("info"):
        secs.append(rs.section("Context", "", rs.rows(row(c) for c in vr["info"])))
    expl = "".join(f'<div class="card"><b>{rs.esc(c["name"])}</b> {rs.esc(c["line"])}</div>'
                   for c in checks + (vr.get("info") or []))
    secs.append(rs.section("More", "", rs.details("What each check means", expl)
                           + rs.details("Verdict in full", f'<div class="card">{rs.esc(v["text"])}</div>')))
    foot = (f"History {vr.get('n_sessions')} sessions (percentiles warm up to 252). Descriptive regime context, "
            "not a signal.")
    return rs.page(f"SPX vol read {vr['as_of']}", hero, secs, foot)
