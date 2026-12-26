"""Assemble the Jaguar daily brief.

Reads the three core emails (:mod:`jaguar.source`), grounds tickers/flow with the
deterministic parser, condenses his reasoning with local Ollama (rule 7), cross-checks
each named print against our own tape, computes S&P breadth, proposes one defined-risk
structure per name, and hands the assembled dict to :mod:`jaguar.render`. Every external
call is wrapped so a missing service (Gmail, Ollama, a DB tool, the breadth feed)
degrades that one piece instead of failing the brief. His calls are relayed
descriptively; the ⚡ structures are illustrative analysis, never a signal (rule 4).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.jaguar import extract, parse, pricing, render, source
from trading_intel.jaguar.structure import call_spread, short_strike_for_move
from trading_intel.letters.clean import snippet
from trading_intel.market import breadth as breadth_mod
from trading_intel.mcp.extra_tools import (
    get_flow_scorecard,
    get_oi_changes,
    get_straddle,
    get_walls,
)
from trading_intel.timeutils import eastern_today

log = structlog.get_logger(__name__)
_T = TypeVar("_T")

_STK = re.compile(
    # a plain "February 92.5 calls"; a dated year ("January 2028 270-strike") is left alone: our pricing
    # goes by month only and would pick the wrong year
    r"\b([A-Z][a-z]{2,8})\s+(?:\(\d+\)\s+)?(?:Weekly\s+)?(?!20[2-9]\d\s)(\d{2,4}(?:\.\d+)?)(?:[-/]\d+)*(?:-strike)?\s+call",
)
_LINE_TICKER = re.compile(r"^(?:Bought|Sold|Buy|Sell)(?:\s+to\s+(?:open|close))?\s+(?:full position in\s+)?(?:[^()]{0,40}\()?([A-Z]{1,5})\b|^([A-Z]{1,5}):")
_MONTHS = set("jan feb mar apr may jun jul aug sep oct nov dec".split())
_MACRO_KW = (
    "nasdaq",
    "s&p",
    "breadth",
    "10-year",
    "crude",
    "semis",
    "asml",
    "duv",
    "fed",
    "fomc",
    "tariff",
    "seasonal",
    "bearish",
    "bear market",
    "correction",
)
_TAG_ER = re.compile(r"\b(?:Tue|Tuesday|Wed|Wednesday|Thu|Thursday|Mon|Monday|Fri|Friday)\b", re.I)


def _safe(fn: Callable[[], _T]) -> _T | None:
    try:
        return fn()
    except Exception:
        return None


def _rank(callouts: list[parse.Callout]) -> list[parse.Callout]:
    """His own trade first, then earnings, real flow and a premium; order otherwise preserved."""

    def score(c: parse.Callout) -> int:
        return (4 if c.idea else 0) + (2 if c.earnings else 0) + (2 if c.contracts else 0) + (1 if c.premium else 0)

    return sorted(callouts, key=score, reverse=True)


def _flow_line(c: parse.Callout) -> str:
    if c.contracts:
        line = snippet(c.contracts[0], 230)
        if c.premium and c.premium.lower() not in line.lower():
            line += f" Largest figure he gives: {c.premium}."
        return line
    return c.premium or ""


def _official(ticker: str, name: str, lines: list[str]) -> str:
    """His official tracker / Trade Alert line for this stock, '' when there is none."""
    word = next((w for w in name.split()[:1] if len(w) > 3), ticker)
    return next((ln for ln in lines if re.search(rf"\b{re.escape(ticker)}\b|\b{re.escape(word)}\b", ln)), "")


def _official_lines(ta: dict[str, Any], mpt: dict[str, Any]) -> list[str]:
    """Every official trade in the emails: the tracker lines, then Trade Alerts the tracker does not have yet."""
    lines = parse.mpt_changes(mpt.get("body", "") or "")
    for mail in [ta, *(ta.get("also") or [])]:
        body = mail.get("body", "") or ""
        idea = parse.trade_idea(body)
        who = next(((c.ticker, c.name) for c in parse.parse_callouts(_strip_title(body))), ("", ""))
        if idea and not (who[0] and _official(*who, lines)):
            if who[0] and not re.search(rf"\b{who[0]}\b", idea):
                idea = f"{who[0]}: {idea}"
            lines.append(idea)
    return lines


def _without_post(official: list[str], callouts: list[parse.Callout], ta: dict[str, Any]) -> list[parse.Callout]:
    """A card for each new official trade he did not also post about in the room (closed trades stay in the list below)."""
    noted = {
        c.ticker: c for mail in [ta, *(ta.get("also") or [])] for c in parse.parse_callouts(_strip_title(mail.get("body", "") or ""))
    }
    have, out = {c.ticker for c in callouts}, []
    for ln in official:
        m = _LINE_TICKER.search(ln)
        tk = m and (m.group(1) or m.group(2))
        if not tk or tk in have or re.match(r"Sold (?!to open)", ln):
            continue
        have.add(tk)
        c = noted.get(tk)
        out.append(parse.Callout(tk, c.name if c else "", c.text if c else "", c.contracts if c else [], idea=ln))
    return out


def _strip_title(body: str) -> str:
    """A Trade Alert body with each paragraph as its own block, so "SanDisk (SNDK) - ..." starts one."""
    return re.sub(r"\n\s*\n", "\n0 hours ago\n", body)


def _day(mail: dict[str, Any]) -> str:
    """"Wed Dec 23" (Eastern) for an email, '' when the time is unknown."""
    ts = mail.get("ts") or 0
    if ts < 1e12:
        return ""
    return datetime.fromtimestamp(ts / 1000, tz=ZoneInfo("America/New_York")).strftime("%a %b %d")


def _our_tape(session: Session, ticker: str) -> str:
    """Descriptive cross-check of Fahad's print against our banked tape."""
    bits: list[str] = []
    oi = _safe(lambda: get_oi_changes(session, ticker))
    if oi and oi.get("found") and oi.get("net_call_oi_change") is not None:
        bits.append(f"our net call OI Δ {oi['net_call_oi_change']:+,.0f}")
    walls = _safe(lambda: get_walls(session, ticker))
    if walls and walls.get("found") and walls.get("call_wall"):
        bits.append(f"call wall {walls['call_wall']:g}")
    fs = _safe(
        lambda: get_flow_scorecard(session, lookback_days=20, min_notional=500_000.0, limit=200)
    )
    row = next((r for r in (fs or {}).get("rows", []) if r.get("root") == ticker), None)
    if row:
        bits.append(f"flow {row.get('label')} (Δ$ {row.get('net_dollar_delta', 0):+,.0f})")
    st = _safe(lambda: get_straddle(session, ticker))
    if st and st.get("found"):
        bits.append("expected-move straddle in our chain")
    if not bits:
        return f"{ticker} isn't in our options tape — relayed as Fahad's observation only."
    return " · ".join(bits)


def _structure_for(
    c: parse.Callout,
    *,
    cvforge: object | None = None,
    chain_cache: dict[str, Any] | None = None,
    ref_date: date | None = None,
) -> dict[str, Any] | None:
    """One defined-risk call spread off the strike the smart money used.

    Legs price from the CVForge chain's stored IV when a chain is available, filling
    MAX-RISK / TARGET; otherwise the strikes still render as "live-priced". The chain
    is pulled once per ticker via ``chain_cache``.
    """
    if c.idea:
        return None  # he gave his own trade: it is shown instead of a second one from us
    m = next(
        (x for t in (" ".join(c.contracts), c.text) for x in _STK.finditer(t) if x.group(1)[:3].lower() in _MONTHS),
        None,
    )
    if not m:
        return None
    month = m.group(1)[:3].title()
    long_strike = float(m.group(2))
    short_strike = short_strike_for_move(long_strike)

    long_px = short_px = None
    if cvforge is not None:
        if chain_cache is not None and c.ticker in chain_cache:
            chain = chain_cache[c.ticker]
        else:
            chain = _safe(lambda: cvforge.chain(c.ticker))
            if chain_cache is not None:
                chain_cache[c.ticker] = chain
        if chain is not None:
            marks = pricing.price_call_spread(
                chain, month, long_strike, short_strike, ref_date=ref_date
            )
            long_px, short_px = marks.get("long_price"), marks.get("short_price")

    note = "Mirrors the strike/window the smart-money buyer chose; downside capped at the debit, sized for a strong multiple to the short strike."
    st = call_spread(
        c.ticker,
        month,
        long_strike,
        short_strike,
        long_price=long_px,
        short_price=short_px,
        rationale=note,
    )
    return {
        "label": st.label,
        "max_risk": st.max_risk,
        "target_pct": st.target_pct,
        "breakeven": st.breakeven,
        "note": note,
    }


def _thinking(body: str, *, llm: Any, model: str | None) -> dict[str, Any]:
    """His market-wide posts (a title and no single stock, or a stock post that is really about the market)."""
    posts = []
    for title, text, who in parse.titled_posts(body):
        hits = sum(k in text.lower() for k in _MACRO_KW)
        if hits >= 3:
            posts.append((who is not None, title, text))
    posts.sort(key=lambda p: p[0])  # posts with no stock named come first
    rows = [f"{t}. {extract.condense(x, llm=llm, model=model, sentences=3)}" for _, t, x in posts[:2]]
    return {
        "big_picture": rows[0] if rows else "",
        "tactical": rows[1] if len(rows) > 1 else "",
        "moat": [],
        "extra": "" if rows else "No market-wide post in this JaguarLive.",
    }


def _breadth(cvforge: object | None) -> dict[str, Any]:
    closes: dict[str, list[float]] = {}
    if cvforge is not None:
        syms = _safe(lambda: breadth_mod.sp500_symbols(cvforge)) or []
        if syms:
            closes = _safe(lambda: breadth_mod.fetch_closes(cvforge, syms)) or {}
    foot = (
        "S&P 500-wide: constituents via FMP (existing vendor / rule 1); % above 50/200-day MA, "
        "A/D and highs–lows computed on the NAS. Descriptive context only (rule 4)."
    )
    if not closes:
        return {
            "index": [],
            "rows": [("S&P breadth", "computing", "")],
            "read": "Constituent feed warming up — breadth fills on the next run.",
            "foot": foot,
        }
    b = breadth_mod.compute_breadth(closes)
    trend = "·".join(str(x) for x in b.trend_50 if x is not None)
    falling = (
        b.trend_50
        and b.trend_50[0] is not None
        and b.trend_50[-1] is not None
        and b.trend_50[-1] < b.trend_50[0]
    )
    read = (
        f"% above the 50-day has moved {b.trend_50[0]}%→{b.trend_50[-1]}% over the window and "
        f"advancers/decliners are {b.advancers}/{b.decliners} — "
        + ("participation is thinning under the index." if falling else "participation is holding.")
    )
    return {
        "index": [],
        "rows": [
            ("% S&P above 50-day MA", f"{b.pct_above_50}%", trend),
            ("% S&P above 200-day MA", f"{b.pct_above_200}%", ""),
            ("Advancers / decliners", f"{b.advancers} / {b.decliners}", ""),
            ("New 52-wk highs / lows", f"{b.new_highs} / {b.new_lows}", ""),
        ],
        "read": read,
        "foot": foot,
    }


def _changed(live_body: str, official: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = [("Official trade", ln) for ln in official]
    conv = parse.find_block(live_body, "Conversations") or parse.find_block(live_body, "Summary:")
    if conv:
        out.append(("Conversations", extract.first_sentences(conv.split("Summary:", 1)[-1], 2)))
    wr = parse.find_block(live_body, "Weekend Research")
    if wr:
        out.append(("Weekend Research", extract.first_sentences(wr.split("\n", 1)[-1].replace("\n", " "), 2)))
    return out


def _macro(fr_body: str, *, llm: Any, model: str | None) -> tuple[str, str]:
    hl = parse.first_read_highlights(fr_body)
    clean = parse._clean(fr_body)
    intro = re.split(r"(?im)^highlights from", clean, maxsplit=1)[0]
    intro = "\n".join(ln for ln in intro.splitlines() if not re.match(r"First Read\b", ln)).strip()
    facts = " · ".join(hl[:4]) if hl else extract.first_sentences(intro or clean, 2)
    read = extract.condense((intro or "" if hl else clean)[:2400], llm=llm, model=model, sentences=3)
    return facts, read


def _status(live: dict[str, Any], n_names: int, n_posts: int) -> str:
    """What to say at the top when there is no stock card: never "nothing" when posts did arrive."""
    if n_names:
        return ""
    if not live.get("body"):
        return "No JaguarLive email found in the last 3 days, so there is nothing to read."
    if n_posts:
        return f"Could not read a stock name in his {n_posts} posts. Open the JaguarLive email: a trade may be in there."
    return "His JaguarLive email has no stock posts."


class _CountingLLM:
    """Passes calls to the laptop AI and remembers whether any answer came back."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.answers = inner, 0

    def complete(self, prompt: str, *, model: str | None = None, max_tokens: int = 2048) -> str:
        out = self.inner.complete(prompt, model=model, max_tokens=max_tokens)
        self.answers += bool(out and out.strip())
        return out


def build_jaguar_brief(
    session: Session,
    settings: Settings | None = None,
    *,
    llm: Any = None,
    cvforge: object | None = None,
    core: dict[str, dict] | None = None,
    max_trades: int = 6,
) -> tuple[str, dict[str, Any]]:
    """Assemble and render the daily brief. Returns ``(html, brief_dict)``."""
    settings = settings or get_settings()
    if llm is None:
        from trading_intel.synthesis.llm import OllamaProvider

        llm = _safe(lambda: OllamaProvider(settings))
    llm = _CountingLLM(llm)
    model = getattr(settings, "LLM_DAILY_MODEL", None)
    if core is None:
        core = _safe(lambda: source.fetch_core(settings)) or {}

    live = core.get("jaguarlive", {}) or {}
    fr = core.get("first_read", {}) or {}
    ta = core.get("trade_alert", {}) or {}
    mpt = core.get("mpt", {}) or {}
    official = _official_lines(ta, mpt)
    live_body = live.get("body", "") or ""

    room = parse.parse_callouts(live_body)
    callouts = _rank(_without_post(official, room, ta) + room)
    callouts.sort(key=lambda c: not _official(c.ticker, c.name, official))  # his official trades on top
    chain_cache: dict[str, Any] = {}
    ref_day = eastern_today()
    trades: list[dict[str, Any]] = []
    for c in callouts[:max_trades]:
        flow = _flow_line(c)
        mine = _official(c.ticker, c.name, official)
        shown = tuple(filter(None, (c.contracts[0] if c.contracts else "", *c.idea.split(" / "))))
        him = extract.condense(c.text, llm=llm, ticker=c.ticker, model=model, skip=shown)
        tag = "official trade" if mine else "earnings" if c.earnings else ""
        trades.append(
            {
                "ticker": c.ticker,
                "name": c.name,
                "tag": tag,
                "tag_kind": "er" if c.earnings and not mine else "",
                "title": c.title,
                "his_trade": mine or c.idea,
                "flow": flow,
                "him": him,
                "ours": _our_tape(session, c.ticker),
                "structure": _structure_for(
                    c, cvforge=cvforge, chain_cache=chain_cache, ref_date=ref_day
                ),
                "links": [("his note", u) for u in c.links[:2]],
            }
        )
    also = [
        (c.ticker, " ".join(filter(None, (
            snippet(c.title or extract.first_sentences(c.text, 1), 160).rstrip(".") + ".",
            snippet(c.contracts[0], 200) if c.contracts else "",
            c.idea and f"His trade: {c.idea}",
        ))))
        for c in callouts[max_trades:]
    ]
    posts = parse.titled_posts(live_body)
    unnamed = [t for t, _, who in posts if who is None]
    carded = {c.ticker for c in callouts}
    dates = " · ".join(
        f"{label} {_day(m)}"
        for label, m in (("JaguarLive", live), ("Trade Alert", ta), ("Tracker", mpt), ("First Read", fr))
        if m.get("body") and _day(m)
    )

    macro_facts, macro_read = _macro(fr.get("body", "") or "", llm=llm, model=model)
    brief: dict[str, Any] = {
        "as_of": eastern_today().strftime("%a %b %d %Y"),
        "banner": "Built from your Jaguar emails — JaguarLive, First Read, Trade Alert, official tracker. His read → ⊕ our tape → ⚡ combined structure.",
        "sub": "His trades & the flow he's following → our tape → one defined-risk structure. Then his thinking, S&P breadth, what changed, macro.",
        "trades": trades,
        "smaller": "",
        "also": also,
        "unnamed": unnamed,
        "names": len(callouts),
        "status": _status(live, len(callouts), len(posts)),
        "dates": dates,
        "thinking": _thinking(live_body, llm=llm, model=model),
        "breadth": _breadth(cvforge),
        "changed": _changed(live_body, official),
        "macro_facts": macro_facts,
        "macro_read": macro_read,
        "foot": "",
    }
    brief["foot"] = (
        ("Summaries written by the local AI. " if llm.answers else "The text is his own sentences: the laptop AI was not available. ")
        + "Built on the NAS from Gmail, our tape and S&P breadth. Descriptive relay, never an automated signal (rule 4)."
    )
    log.info(
        "jaguar.brief.built", trades=len(trades), names=sorted(carded), official=len(official),
        unnamed=len(unnamed), status=brief["status"], ai_answers=llm.answers, kinds=sorted(core),
    )  # fmt: skip
    return render.build_html(brief), brief
