"""Pure renderer for the Jaguar daily brief — the approved v4 layout.

Takes the assembled ``brief`` dict (from :mod:`jaguar.brief`) and emits a self-contained
HTML document: his trades & the flow he's following (his read → our tape → a defined-risk
⚡ structure), his thinking, S&P breadth + 5-day trend, what changed, and the macro
through-line. No I/O, no market calls — just dict-in / HTML-out, so it is unit-tested.
Descriptive relay + our own analysis, never an automated signal or advice (rule 4).
"""

from __future__ import annotations

import html as _html
from typing import Any

from trading_intel import report_style as rs

_CAVEAT = (
    "⚠️ The ⚡ structures are illustrative, defined-risk ways to express each thesis — "
    "for your own evaluation, not financial advice. Strikes are real (from Fahad's flow); "
    "debits/returns price live from our chain. You size and decide."
)


def _esc(s: Any) -> str:
    return _html.escape(str(s if s is not None else ""))


def _links(pairs: list) -> str:
    return " · ".join(f'<a href="{_esc(u)}">{_esc(t)}</a>' for t, u in (pairs or []))


def _structure_html(st: dict[str, Any]) -> str:
    if not st:
        return ""
    risk = (f"MAX RISK ≈ ${st['max_risk']:,.0f} (the debit, capped)" if st.get("max_risk") is not None
            else "MAX RISK = the debit (capped) · live-priced from our chain")
    tgt = (f"TARGET ~+{st['target_pct'] * 100:.0f}% on risk if the thesis hits"
           if st.get("target_pct") is not None else "TARGET fills from our chain")
    be = f"B/E ~${st['breakeven']:.2f}" if st.get("breakeven") is not None else ""
    ch = rs.chips([(risk, "r"), (tgt, "g")] + ([(be, "n")] if be else []))
    return (f'<div style="margin-top:6px"><b>⚡ {_esc(st.get("label", "one structure"))}</b> '
            f'<span class="cap">{_esc(st.get("note", ""))}</span><div>{ch}</div></div>')


def _trade_html(t: dict[str, Any]) -> str:
    tag = rs.chips([(str(t["tag"]), "a" if t.get("tag_kind") == "er" else "g")]) if t.get("tag") else ""
    parts = [f'<b style="font-size:15px">{_esc(t["ticker"])} · {_esc(t.get("name", ""))}</b> {tag}']
    if t.get("title"):
        parts.append(f'<div style="font-size:14px;margin:2px 0">{_esc(t["title"])}</div>')
    if t.get("his_trade"):
        parts.append(f'<div style="font-size:14px;margin:4px 0"><b>His trade:</b> {_esc(t["his_trade"])}</div>')
    if t.get("flow"):
        parts.append(f'<div class="cap" style="font-family:ui-monospace,Menlo,monospace;margin:3px 0">'
                     f'{_esc(t["flow"])}</div>')
    if t.get("him"):
        parts.append(f'<div style="font-size:13px"><b>Fahad:</b> {_esc(t["him"])}</div>')
    if t.get("links"):
        parts.append(f'<div class="cap">{_links(t["links"])}</div>')
    if t.get("ours"):
        parts.append(f'<div style="font-size:13px;margin-top:3px;color:var(--b)"><b>Our tape:</b> {_esc(t["ours"])}</div>')
    parts.append(_structure_html(t.get("structure") or {}))
    return f'<div class="card">{"".join(parts)}</div>'


def _breadth_html(b: dict[str, Any]) -> str:
    if not b:
        return ""
    body = rs.kv((str(label), f"{now} · {trend}" if trend else str(now)) for label, now, trend in (b.get("rows") or []))
    if b.get("read"):
        body += rs.rows([("•", "b", "Breadth read", str(b["read"]))])
    return rs.section("Market breadth & 5-day trend", str(b.get("foot", "")) or "S&P 500-wide (broad feed).", body)


def build_html(brief: dict[str, Any]) -> str:
    """Render the assembled brief dict. 2026-12-04: the standard report look (trading_intel/report_style.py)."""
    as_of = str(brief.get("as_of", ""))
    trades = brief.get("trades") or []
    idx = (brief.get("breadth") or {}).get("index") or []
    tiles = [(str(val), str(name)) for name, val, _ in idx[:4]]
    names = int(brief.get("names") or len(trades))
    hero = rs.hero(f"Jaguar Daily · {as_of}",
                   f"{names} stock{'s' if names != 1 else ''} in his posts" if trades
                   else str(brief.get("status") or "No stock posts found"), tiles)
    secs = []
    body = "".join(_trade_html(t) for t in trades)
    if brief.get("smaller"):
        body += rs.rows([("•", "n", "Also flagged (smaller)", str(brief["smaller"]))])
    if brief.get("also"):
        body += rs.rows([("•", "n", str(tk), str(txt)) for tk, txt in brief["also"]])
    if brief.get("unnamed"):
        body += rs.rows([("•", "a", "Other posts (no stock named)", " · ".join(map(str, brief["unnamed"])))])
    secs.append(rs.section("His trades & the flow", str(brief.get("dates") or "His read → our tape → his trade, or one ⚡ structure."),
                           body or f'<p class="cap">{_esc(brief.get("status") or "No stock posts found.")}</p>'))
    th = brief.get("thinking") or {}
    trows = [("•", "n", "Big picture", str(th.get("big_picture", ""))),
             ("•", "n", "Also on the market", str(th.get("tactical", "")))]
    trows = [r for r in trows if r[3]]
    trows += [("·", "n", str(x), "") for x in (th.get("moat") or [])]
    if th.get("extra"):
        trows.append(("•", "n", "", str(th["extra"])))
    secs.append(rs.section("What Fahad's thinking", "", rs.rows(trows)))
    secs.append(_breadth_html(brief.get("breadth") or {}))
    changed = brief.get("changed") or []
    if changed:
        secs.append(rs.section("What changed", "", rs.rows(("•", "a", str(k), str(v)) for k, v in changed)))
    mbody = f'<p style="font-size:13px;margin:0 0 4px">{_esc(brief.get("macro_facts", ""))}</p>'
    if brief.get("macro_read"):
        mbody += rs.rows([("•", "b", "The read", str(brief["macro_read"]))])
    secs.append(rs.section("Macro & the through-line", "", mbody))
    foot = f'{_esc(_CAVEAT)}<br>{_esc(brief.get("banner", ""))}<br>{_esc(brief.get("foot", ""))}'
    return rs.page(f"Jaguar Daily — {as_of}", hero, secs, foot)
