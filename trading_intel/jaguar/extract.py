"""Local-LLM condensing of Fahad's prose (rule 7 — Ollama only, no cloud LLM).

The deterministic :mod:`jaguar.parse` layer already grounds every ticker, contract and
size, so this layer never *extracts* facts — it only condenses the analyst's reasoning
to the most important 2-3 sentences for the brief. The prompt forbids inventing anything
not in the note, and every call degrades to a verbatim sentence excerpt when Ollama is
down or missing, so the brief always renders. Tested with a fake completer + the fallback.
"""

from __future__ import annotations

import re
from typing import Protocol

# A full stop ends a sentence, but not in "Dec. 3", "6 a.m. Eastern" or "U.S. trials".
_SENT = re.compile(
    r"(?<=[.!?])(?<!\b[A-Z][a-z][a-z]\.)(?<!\bSept\.)(?<!\b[ap]\.m\.)(?<!\bU\.S\.)(?<!\bvs\.)(?<!\bInc\.)\s+"
)

_PROMPT = (
    "You are condensing an options analyst's note{sym}. In {n} sentences or fewer, "
    "capture the single most important part of HIS reasoning — the thesis and why the "
    "flow or catalyst matters. Use ONLY facts, tickers and numbers already in the note; "
    "invent nothing, add no preamble.\n\nNote:\n{text}\n\nCondensed:"
)


class Completer(Protocol):
    """Minimal LLM contract (satisfied by ``synthesis.llm.LLMProvider``)."""

    def complete(self, prompt: str, *, model: str | None = None, max_tokens: int = 2048) -> str: ...


def split_sentences(text: str) -> list[str]:
    """Sentences of ``text``, line by line."""
    return [s.strip() for ln in text.splitlines() for s in _SENT.split(ln.strip()) if s.strip()]


def first_sentences(text: str, n: int = 2) -> str:
    """The first ``n`` sentences of ``text`` (the grounded fallback)."""
    parts = _SENT.split(text.strip())
    return " ".join(p.strip() for p in parts[:n]).strip()


_KEY = (
    (re.compile(r"^(?:bottom line|net-net|here['’]s the level|the fundamental backdrop)", re.I), 3),
    (re.compile(r"\b(?:target|support|resistance|breakout|pullback|52-week|open interest)\b", re.I), 2),
    (re.compile(r"\$\d|\d%"), 1),
)


def key_sentences(text: str, n: int = 3, *, skip: tuple[str, ...] = ()) -> str:
    """His own words without the AI: the opening sentence plus the ones with levels or the conclusion.

    ``skip`` = sentences already shown elsewhere on the card. Order kept, nothing reworded.
    """
    sents = [s for s in split_sentences(text) if not any(s in k or k in s for k in skip if k)]
    if len(sents) <= n:
        return " ".join(sents)
    rest = sorted(range(1, len(sents)), key=lambda i: (-sum(w for p, w in _KEY if p.search(sents[i])), i))
    return " ".join(sents[i] for i in sorted([0, *rest[: n - 1]]))


def condense(
    text: str,
    *,
    llm: Completer,
    ticker: str | None = None,
    model: str | None = None,
    max_tokens: int = 180,
    sentences: int = 3,
    skip: tuple[str, ...] = (),
) -> str:
    """Condense ``text`` to <= ``sentences`` sentences; degrade to a verbatim excerpt.

    Never raises — Ollama being down/missing just yields the deterministic excerpt.
    """
    text = (text or "").strip()
    if not text:
        return ""
    prompt = _PROMPT.format(sym=f" on {ticker}" if ticker else "", n=sentences, text=text[:2400])
    try:
        out = llm.complete(prompt, model=model, max_tokens=max_tokens).strip()
    except Exception:
        out = ""
    return out or key_sentences(text, sentences, skip=skip)
