"""Deterministic parse of a Jaguar email body (JaguarLive / First Read / Trade Alert).

Jaguar's emails follow a consistent shape: a name callout reads
``Company Name (TICK) - <commentary>``, option prints spell out
``12,000 December 50 calls at $4.48``, and the day is segmented by ``<N> hours ago``
timestamps and section headers (Weekend Research, Conversations, Top Economic News).
Parsing that structure deterministically — rather than trusting an LLM to lift tickers
and sizes — means the numbers in the brief can't be hallucinated; the LLM layer
(:mod:`jaguar.extract`) only condenses the prose grounded here. Pure + unit-tested on
real bodies. Descriptive research context only (FlashAlpha rule 4).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from trading_intel.jaguar.extract import split_sentences
from trading_intel.letters.clean import clean_body

# "<N> hours/minutes ago" lines segment the day into blocks.
_TS = re.compile(r"^\s*\d+\s+(?:hours?|minutes?|days?)\s+ago\s*$", re.M | re.I)
# Name callout header at a block's start: "Company Name (TICK) - rest...".
_CALLOUT = re.compile(r"^(?P<name>[^\n(]{1,64}?)\s*\((?P<tk>[A-Z]{1,5})\)\s*[-–—:]\s*(?P<rest>.*)$")
# Option-flow print: "12,000 December 50 calls at $4.48", "1,000+ ... call spread".
# The tail keeps decimals ("$4.48") but stops at a real sentence break (". ").
_CONTRACT = re.compile(
    r"(?<![\d/$.,-])[\d,]+\+?\s+(?:contracts?\s+(?:of\s+)?)?"
    r"(?:[A-Z][a-z]+\s+)?(?:\(\d+\)\s+)?(?:Weekly\s+)?[\d/.\s-]*?"
    r"(?:strike\s+)?(?:call|put)s?(?:[^.\n]|\.\d)*",
    re.I,
)
# A magnitude-suffixed dollar figure (skips bare strikes like $4.48).
_PREMIUM = re.compile(r"\$[\d,.]+\s*(?:million|billion|M\b|K\b|bn\b)", re.I)
_PREM_CTX = re.compile(r"\b(?:premium|bets?|bullish|bearish)\b", re.I)
# 2026-12: Fahad now titles most posts ("SanDisk Call Buyers Are Back") and names the ticker inside the text.
_NAMED = re.compile(r"((?:[A-Z][\w&.'’-]*\s+){1,5})\((?:NYSE:|NASDAQ:)?\s*([A-Z]{1,5})\)")
_SYMBOL = re.compile(r"((?:[A-Z][\w&.'’-]*\s+){0,4}[A-Z][\w&.'’-]*),?\s+symbol\s+([A-Z]{1,5})\b")
_CAPS = re.compile(r"\b[A-Z]{3,5}\b")
_WORD = re.compile(r"[A-Za-z][\w-]+")
# Room posts that are not about one stock.
_SECTION = re.compile(
    r"^(?:good morning|top economic news|first read|weekend research|conversations with|summary:|going to|go to |"
    r"for those|hidden angles|have a great|please note|https?://)", re.I)  # fmt: skip
_FLOW = re.compile(r"\b(?:calls?|puts?|contracts?)\b", re.I)
_SIZE = re.compile(r"\b\d{1,3}(?:,\d{3})+\b|\b\d{3,}\s+contracts\b|\$[\d.,]+\s*(?:million|billion)", re.I)
# The sentence where he says what he would do, strongest wording first.
_IDEAS = tuple(
    re.compile(p, re.I)
    for p in (
        r"^\W*trade(?: idea)?\b[^:]{0,30}:|official trade alert",
        r"^(?:buy|sell)\b.*\$",
        r"\bmy preferred trade\b|\bi like buying\b|\byou can sell\b",
        r"\bif i['’]m putting on a trade\b|\bi['’]d just own\b|\bthat['’]s the entry i want\b",
    )
)
_INSTRUMENT = re.compile(r"\b(?:calls?|puts?|spread|butterfly|common|stock|entry)\b", re.I)
_MPT_LINE = re.compile(r"^\*\s*((?:Bought|Sold)\b.+)$", re.M)
_PDF = re.compile(r"https?://[^\s)>\"']+?/wp-content/uploads/[^\s)>\"']+?\.pdf", re.I)
_EARNINGS = re.compile(r"\b(reports?|earnings|before the open|after the close)\b", re.I)
# Words that show up in (PARENS) but are not tickers.
_STOP = {
    "CONTEXT",
    "HERE",
    "URL",
    "PDF",
    "CEO",
    "CFO",
    "AI",
    "US",
    "USA",
    "EU",
    "UK",
    "GMV",
    "FLNG",
    "DUV",
    "IPO",
    "GDP",
    "CPI",
    "FED",
    "FOMC",
    "ETF",
    "ETFS",
    "M&A",
    "YTD",
    "YOY",
    "QOQ",
    "EPS",
    "PT",
    "OI",
    "IV",
    "II",
    "III",
}


@dataclass(frozen=True, slots=True)
class Callout:
    """One name Fahad flagged — ticker, name, his prose, and any grounded flow."""

    ticker: str
    name: str
    text: str
    contracts: list[str] = field(default_factory=list)
    premium: str | None = None
    links: list[str] = field(default_factory=list)
    earnings: bool = False
    title: str = ""
    idea: str = ""


def blocks(body: str) -> list[str]:
    """Split a body into content blocks on the ``<N> hours ago`` timestamp lines."""
    return [p.strip() for p in _TS.split(body) if p.strip()]


def _clean(text: str) -> str:
    """Drop boilerplate (images, every link, his signature) and collapse whitespace for prose use."""
    keep = [
        ln
        for ln in clean_body(text).splitlines()
        if ln.strip()
        and not re.fullmatch(r"(?:Img\s*)+", ln.strip())
        and not re.match(r"\s*(?:https?://|\*+\s*Fahad Khalid\b|Fahad\s*$|JaguarAnalytics\s*$|Click HERE|Read more\b)", ln)
    ]
    return re.sub(r"[ \t]+", " ", "\n".join(keep)).strip()


def _dollars(fig: str) -> float:
    n = float(re.sub(r"[^\d.]", "", fig).strip(".") or 0)
    low = fig.lower()
    return n * (1e9 if "b" in low else 1e3 if "k" in low else 1e6)


def _premium(text: str, *, near_only: bool = False) -> str | None:
    """The trade premium: the largest $ figure sitting next to premium/bet/bullish words (his
    total, not the first print), else the first non-'billion' figure (skips revenue billions)."""
    near = [
        m.group(0)
        for m in _PREMIUM.finditer(text)
        if _PREM_CTX.search(text[max(0, m.start() - 30) : m.end() + 30])
    ]
    if near:
        return max(near, key=_dollars)
    if near_only:
        return None
    for m in _PREMIUM.finditer(text):
        if "billion" not in m.group(0).lower() and "bn" not in m.group(0).lower():
            return m.group(0)
    return None


def flow_sentence(text: str) -> str:
    """His first sentence that gives a size in calls / puts / contracts ('' when there is none)."""
    return next((s for s in split_sentences(text) if _FLOW.search(s) and _SIZE.search(s)), "")


def trade_idea(text: str) -> str:
    """The sentence where he says what to buy or sell ('' when he gives none)."""
    sents = split_sentences(_clean(text))
    for pat in _IDEAS:
        for s in sents:
            m = pat.search(s)
            if m and _INSTRUMENT.search(s):
                return re.sub(r"^\W*trade(?: idea)?\b[^:]{0,30}:\s*", "", s, flags=re.I).strip()
    return ""


def mpt_changes(body: str) -> list[str]:
    """The official tracker lines ("Bought to open SNDK April ...") of the nightly MPT email."""
    return [_clean(m.group(1)) for m in _MPT_LINE.finditer(body or "")]


def _title_ticker(title: str, text: str) -> tuple[str, str] | None:
    """(ticker, name) of a titled post: the stock in the text whose name is also in the title.

    A stock that is only mentioned in passing (XLI in a Nasdaq post) does not count.
    """
    words = {w.lower().removesuffix("-s") for w in _WORD.findall(re.sub(r"['’]s\b", "", title))}
    for pat in (_NAMED, _SYMBOL):
        for m in pat.finditer(text):
            name = [re.sub(r"['’]s$", "", w) for w in m.group(1).split()]
            hit = next((i for i, w in enumerate(name) if len(w) > 2 and w.lower() in words), None)
            if m.group(2) not in _STOP and hit is not None:
                return m.group(2), " ".join(name[hit:])
    for tk in dict.fromkeys(_CAPS.findall(text)):  # "GOOGL" for Google, "ASTS" for AST
        if tk in _STOP:
            continue
        for w in _WORD.findall(re.sub(r"['’]s\b", "", title)):
            if (w.isupper() and tk.startswith(w)) or (len(w) >= 4 and tk.startswith(w[:4].upper())):
                return tk, w
    return None


def titled_posts(body: str) -> list[tuple[str, str, tuple[str, str] | None]]:
    """``(title, text, (ticker, name) | None)`` of every titled room post (None = no stock named)."""
    out = []
    for blk in blocks(body):
        lines = _clean(blk).splitlines()
        if not lines:
            continue
        title, text = lines[0].strip(), "\n".join(lines[1:])
        if _SECTION.match(title) or len(title) > 120 or _CALLOUT.match(title) or "campaign-archive" in blk[:200]:
            continue
        out.append((title, text, _title_ticker(title, text) if text else None))
    return out


def parse_callouts(body: str, *, max_callouts: int = 40) -> list[Callout]:
    """Every stock post in the body, both shapes: ``Name (TICK) - ...`` and a title with the stock in the text.

    Two posts on one stock are joined, so no trade is dropped. Order preserved as they appear.
    """
    titled = {t: (text, who) for t, text, who in titled_posts(body) if who}
    found: dict[str, Callout] = {}
    for blk in blocks(body):
        first = blk.split("\n", 1)[0]
        m = _CALLOUT.match(first)
        title = _clean(first)
        if m:
            tk, name, title, prose = m.group("tk").upper(), m.group("name").strip(), "", _clean(blk)
        elif title in titled:
            prose, (tk, name) = titled[title]
        else:
            continue
        if tk in _STOP:
            continue
        contracts = [re.sub(r"\s+", " ", c.group(0)).strip(" .") for c in _CONTRACT.finditer(blk)] if m else []
        if not contracts and (flow := flow_sentence(prose)):
            contracts = [flow]
        cand = Callout(
            ticker=tk,
            name=name,
            text=prose,
            contracts=contracts[:4],
            premium=_premium(prose, near_only=not m or not contracts),
            links=list(dict.fromkeys(_PDF.findall(blk))),
            earnings=bool(m and _EARNINGS.search(blk)),
            title=title,
            idea=trade_idea(prose),
        )
        prev = found.get(tk)
        if prev is not None:
            cand = Callout(
                ticker=tk,
                name=prev.name,
                text=prev.text + "\n" + cand.text,
                contracts=(prev.contracts + cand.contracts)[:4],
                premium=max(filter(None, (prev.premium, cand.premium)), key=_dollars, default=None),
                links=list(dict.fromkeys(prev.links + cand.links)),
                earnings=prev.earnings or cand.earnings,
                title=" / ".join(filter(None, (prev.title, cand.title))),
                idea=" / ".join(filter(None, (prev.idea, cand.idea))),
            )
        found[tk] = cand
    return list(found.values())[:max_callouts]


def find_block(body: str, prefix: str) -> str | None:
    """The first block whose text starts with ``prefix`` (e.g. 'Weekend Research')."""
    low = prefix.lower()
    for blk in blocks(body):
        if blk.lower().startswith(low):
            return _clean(blk)
    return None


def first_read_highlights(body: str) -> list[str]:
    """The ``* ...`` bullet highlights from a First-Read block (incl. Notable Callout)."""
    return [
        re.sub(r"\s+", " ", ln.strip()[1:]).strip()
        for ln in body.splitlines()
        if re.match(r"\s*\*\s*[^\s*]", ln)  # "** Fahad Khalid | ..." is his signature
    ]


def pdf_links(body: str) -> list[str]:
    """All public wp-content PDF links in the body (gated mp-files are never matched)."""
    return list(dict.fromkeys(_PDF.findall(body)))
