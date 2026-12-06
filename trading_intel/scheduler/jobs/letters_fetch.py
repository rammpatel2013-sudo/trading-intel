"""Scheduled job: fetch new Substack investor letters -> research watchlist + knowledge.

Polls each configured Substack feed (and, since 2026-12-05, the Ninya research sheet ->
``letters.ninya``), saves genuinely-new posts as markdown under the
letters dir, then runs the EXISTING research ingestion
(``memory.watchlist_ingest.ingest_folder``) so tickers land on the RESEARCH watchlist
(``watchlist_entries``) and the knowledge/chunk pipeline indexes them. Idempotent:
``save_entry`` skips existing files and the ingest dedups by SHA (rule 5). Local LLM
only (``LLM_TAGGING_MODEL``, rule 7); descriptive research context, never a signal
(rule 4).

Schedule (2026-11-12): the 08:50 morning run stores the letters ONLY — no model calls.
Ollama lives on the laptop, and the model legs kept it busy from 08:50 past the open.
The model legs (levels/scenarios extractor + ingest tagging) run at night in
``letters_tag``, which calls ``run()`` with an LLM.

Manual run:
    python -m trading_intel.scheduler.jobs.letters_fetch   # letters only
    python -m trading_intel.scheduler.jobs.letters_tag     # + model legs (night job)
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from pathlib import Path
from xml.etree.ElementTree import ParseError

import httpx
import structlog
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.letters import substack
from trading_intel.letters.clean import clean_body
from trading_intel.letters.ninya import sync as ninya_sync
from trading_intel.letters.sources import substack_sources
from trading_intel.memory.models import NewsletterLevel, NewsletterScenario, ResearchNote
from trading_intel.memory.watchlist_ingest import ingest_folder
from trading_intel.synthesis.llm import LLMProvider
from trading_intel.timeutils import eastern_today

log = structlog.get_logger(__name__)

#: Letters live under the research tree so the nightly research ingest also sees them.
DEFAULT_LETTERS_DIR = Path("research/company/letters")

#: Sender-slug fragment -> stable note key the daily brief reads for commentary.
#: (The .md bodies live in the ephemeral --rm container; only the DB survives, so
#: we persist the newest body per source as a ResearchNote.)
_SOURCE_KEYS = {
    "docmcgraw": "__DOC__",
    "jaguaranalytics": "__JAGUAR__",
    "longandshort": "__LONGSHORT__",
    "specialsits": "__SITS__",
    # added 2026-08-11 — the positioning/timing sources. Fragments match the
    # sender-slug folder names; if a source's letters land in a differently-named
    # folder its note just stays empty until the fragment is corrected.
    "volsignals": "__VOLSIGNALS__",
    "lumida": "__LUMIDA__",
    "kurt": "__KURT__",
    "norseman": "__NORSEMAN__",
}
# Whole letter. 8,000 cut Doc's daily report before the IF/THEN road map and the
# TradingView strings (2026-10-21). Readers slice their own snippets (the brief uses
# 320-600 chars, the extractor caps its prompt at 16k), so storage need not.
_NOTE_MAX_CHARS = 60_000

#: The subset of stored notes we run the local-Ollama levels/scenarios extractor on
#: (Doc/VolSignals/Kurt/Norseman give levels + if-then; the flow/prose sources don't).
_SIGNAL_SOURCES = {
    "__DOC__": "DOC",
    "__VOLSIGNALS__": "VOLSIGNALS",
    "__KURT__": "KURT",
    "__NORSEMAN__": "NORSEMAN",
}


def _letter_date(raw: str, path: Path) -> date:
    """The letter's own date, from the ``Date:`` header the saver writes.

    Falls back to the file mtime, then today. Stamping the note with the LETTER's
    date (not the fetch date) is what lets the daily brief tell a fresh letter
    from a stale one — ``as_of=today`` made a three-week-old body look current.
    """
    m = re.search(r"^Date:\s*(\d{4}-\d{2}-\d{2})\s*$", raw, re.M)
    if m:
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).date()
    except OSError:
        return eastern_today()


def _store_source_notes(session: Session, root: Path) -> int:
    """Persist the newest letter body per source as a ResearchNote (rule 4).

    Needs no LLM — see the ordering note in ``run``. The body is passed through
    ``letters.clean.clean_body`` so the Substack "view on the web" preamble, the
    inline Mailchimp/Substack CSS sheet, tracking URLs and unsubscribe footers
    never reach the report; the note is keyed on the LETTER's date so a stalled
    fetch can no longer masquerade as today's read.
    """
    if not root.is_dir():
        return 0
    written = 0
    for frag, key in _SOURCE_KEYS.items():
        mds = [
            f
            for d in root.iterdir()
            if d.is_dir() and frag in d.name
            for f in d.glob("*.md")
        ]
        if not mds:
            continue
        # Filenames are ISO-dated, so lexical order == chronological order;
        # mtime breaks the tie for same-day letters.
        newest = max(mds, key=lambda p: (p.name, p.stat().st_mtime))
        try:
            raw = newest.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        # Drop the "# subject / From: / Date:" header block the saver prepends.
        parts = raw.split("\n\n", 2)
        body = clean_body(parts[-1] if len(parts) == 3 else raw)[:_NOTE_MAX_CHARS]
        if len(body) < 80:
            continue
        as_of = _letter_date(raw, newest)
        stmt = (
            pg_insert(ResearchNote)
            .values(
                symbol=key, as_of=as_of, note_md=body,
                sources=newest.name[:128], model="letters",
            )
            .on_conflict_do_update(
                index_elements=["symbol", "as_of"],
                set_={"note_md": body, "sources": newest.name[:128]},
            )
        )
        session.execute(stmt)
        written += 1
    session.commit()
    return written


def _extract_source_signals(
    session: Session, llm: LLMProvider, *, model: str | None = None
) -> int:
    """Local-Ollama pass over the stored letter bodies → newsletter_levels + scenarios.

    Reads the newest ResearchNote per signal source (DOC / VOLSIGNALS / KURT /
    NORSEMAN), pulls the stated LEVELS + IF-THEN SCENARIOS
    (``synthesis.newsletter_extract``), and idempotently upserts them keyed on
    (source, as_of[, name | idx]). Rule 7 (local model), rule 4 (descriptive).
    Skips a source cleanly when its note is missing / the model returns nothing.
    """
    from trading_intel.synthesis.newsletter_extract import extract_newsletter

    today = eastern_today()
    n = 0
    for key, label in _SIGNAL_SOURCES.items():
        note = session.execute(
            select(ResearchNote)
            .where(ResearchNote.symbol == key)
            .order_by(ResearchNote.as_of.desc())
        ).scalars().first()
        if note is None or not note.note_md:
            continue
        # Levels are dated by the LETTER they came from. Stamping ``today`` made a
        # 2026-09-16 VolSignals letter print as "(Oct 21)" in the brief's triggers.
        read = extract_newsletter(label, note.note_md, llm, model=model)
        if read.empty:
            log.warning("letters.signals_empty", source=label, note_as_of=str(note.as_of))
            continue
        # Rows dated AFTER the newest letter can only be the old run-day stamps — drop them
        # so ``build_newsletter_signals`` (newest as_of wins) picks the letter-dated rows.
        for tbl in (NewsletterLevel, NewsletterScenario):
            session.execute(delete(tbl).where(tbl.source == label, tbl.as_of > note.as_of))
        log.info(
            "letters.signals_extracted", source=label, note_as_of=str(note.as_of),
            levels=len(read.levels), scenarios=len(read.scenarios),
        )
        for lv in read.levels:
            session.execute(
                pg_insert(NewsletterLevel)
                .values(
                    source=label, as_of=note.as_of, name=lv["name"],
                    value=lv["value"], unit=lv["unit"], note=lv["note"],
                )
                .on_conflict_do_update(
                    constraint="uq_nl_source_asof_name",
                    set_={"value": lv["value"], "unit": lv["unit"], "note": lv["note"]},
                )
            )
        for i, sc in enumerate(read.scenarios):
            session.execute(
                pg_insert(NewsletterScenario)
                .values(
                    source=label, as_of=note.as_of, idx=i, trigger=sc["trigger"],
                    consequence=sc["consequence"], direction=sc["direction"],
                    confidence=sc["confidence"],
                )
                .on_conflict_do_update(
                    constraint="uq_ns_source_asof_idx",
                    set_={
                        "trigger": sc["trigger"], "consequence": sc["consequence"],
                        "direction": sc["direction"], "confidence": sc["confidence"],
                    },
                )
            )
        n += 1
    session.commit()
    return n


def _fund_dir(root: Path, fund: str) -> Path:
    slug = "".join(ch if ch.isalnum() else "-" for ch in fund.lower()).strip("-")
    return root / (slug or "fund")


def ollama_up(host: str, timeout: float = 5.0) -> bool:
    """True if the Ollama server answers within ``timeout`` seconds.

    2026-11-10: Ollama lives on the laptop. When the laptop is off or on another
    network, every model call hung on connect and letters_fetch sat 08:50 -> 19:48.
    One quick probe up front lets the run skip the model legs and finish in seconds.
    """
    try:
        httpx.get(host.rstrip("/") + "/api/tags", timeout=timeout).raise_for_status()
        return True
    except Exception:  # noqa: BLE001 — any failure means "not reachable"
        return False


def run(
    session: Session,
    llm: LLMProvider | None,
    *,
    settings: Settings | None = None,
    letters_dir: Path | None = None,
) -> dict:
    """Fetch + save new letters; with an ``llm``, also run the model legs.

    ``llm=None`` stores the letter bodies only (the morning run and the digest's
    inline fetch). The night ``letters_tag`` job passes an LLM.
    """
    settings = settings or get_settings()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="letters_fetch")
    root = Path(letters_dir) if letters_dir is not None else DEFAULT_LETTERS_DIR

    saved = 0
    for src in substack_sources():
        try:
            xml = substack.fetch_feed(src.ref)
            entries = [e for e in substack.parse_feed(xml) if substack.is_letter(e)]
        except (httpx.HTTPError, OSError, ParseError) as exc:
            bound.warning("letters_fetch.feed_failed", fund=src.fund, err=str(exc))
            continue
        fund_dir = _fund_dir(root, src.fund)
        for entry in entries:
            if substack.save_entry(entry, fund_dir) is not None:
                saved += 1

    # Gmail lane (primary): pull allowlisted senders' letters + PDF attachments into the
    # same tree. No-op if the Gmail token/libs aren't provisioned (degrades cleanly).
    try:
        from trading_intel.letters import gmail_source

        saved += len(gmail_source.fetch_new(settings, root))
    except Exception as exc:  # noqa: BLE001 — one lane must never abort the run
        bound.warning("letters_fetch.gmail_failed", err=str(exc), exc_info=True)

    # ── LLM-FREE LEG FIRST, EVERY LEG ISOLATED ──────────────────────────────
    # Storing the raw letter body needs no model; ``ingest_folder`` and
    # ``_extract_source_signals`` both need Ollama. They used to run in the
    # order ingest -> store -> signals with no exception handling, so a single
    # Ollama outage aborted run() before the body was ever written. Because
    # ``_store_source_notes`` only ever overwrites on success, the last good
    # note then sat in the DB indefinitely and the daily brief rendered it as
    # "today" — that is how an Aug 13 letter led the 2026-09-07 brief. Now the
    # body always lands and the model work is best-effort on top of it.
    try:
        notes = _store_source_notes(session, root)
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        bound.error("letters_fetch.notes_failed", err=str(exc), exc_info=True)
        notes = 0

    # Ninya research archive (public Google Sheet + Drive PDFs) -> documents + chunks,
    # text only, no model (2026-12-05). Embeddings are filled by the night run below.
    try:
        bound.info("letters_fetch.ninya", **ninya_sync(session))
    except Exception as exc:  # noqa: BLE001 — a sheet / Drive miss must never abort the letters run
        session.rollback()
        bound.warning("letters_fetch.ninya_failed", err=str(exc), exc_info=True)

    # Jaguar's own trades (MPT lines + live-room "I bought ...") -> jaguar_trades. Rule-based, no LLM (2026-12-03).
    try:
        from trading_intel.jaguar.trade_store import log_trades

        bound.info("letters_fetch.jaguar_trades", **log_trades(session, root))

        from trading_intel.scheduler.jobs.jaguar_tab import run as jaguar_tab_run

        bound.info("letters_fetch.jaguar_tab", **jaguar_tab_run(session))
    except Exception as exc:  # noqa: BLE001 — a trade-log / tab miss must never abort the letters run
        session.rollback()
        bound.warning("letters_fetch.jaguar_trades_failed", err=str(exc), exc_info=True)
    try:
        from trading_intel.scheduler.jobs.norseman_tab import run as norseman_tab_run

        bound.info("letters_fetch.norseman_tab", **norseman_tab_run(session))
    except Exception as exc:  # noqa: BLE001 — a tab miss must never abort the letters run
        session.rollback()
        bound.warning("letters_fetch.norseman_tab_failed", err=str(exc), exc_info=True)

    result: dict = {"ingested": 0, "skipped": 0, "new_symbols": 0}
    if llm is None:
        bound.info("letters_fetch.llm_skipped", reason="letters only (model legs: letters_tag)")
        bound.info("letters_fetch.done", saved=saved, source_notes=notes, signals=0, llm="skipped")
        return {"saved": saved, "source_notes": notes, "signals": 0, **result}

    # Levels/scenarios FIRST (2026-11-12): four bounded calls that feed the newsletter
    # levels. Ingest tagging can take hours on a backlog, and the night run stops
    # starting model calls at 07:00 ET — the levels must not wait behind it.
    try:
        signals = _extract_source_signals(session, llm, model=settings.LLM_TAGGING_MODEL)
    except Exception as exc:  # noqa: BLE001 — levels/scenarios are best-effort
        session.rollback()
        bound.error("letters_fetch.signals_failed", err=str(exc), exc_info=True)
        signals = 0

    try:
        from trading_intel.letters.ninya import embed_missing

        bound.info(
            "letters_fetch.ninya_embedded",
            chunks=embed_missing(session, llm, model=settings.EMBEDDING_MODEL),
        )
    except Exception as exc:  # noqa: BLE001 — embeddings are best-effort (needs Ollama)
        session.rollback()
        bound.warning("letters_fetch.ninya_embed_failed", err=str(exc), exc_info=True)

    try:
        result = ingest_folder(
            session, llm, research_dir=root, model=settings.LLM_TAGGING_MODEL
        )
    except Exception as exc:  # noqa: BLE001 — tagging is best-effort (needs Ollama)
        session.rollback()
        bound.error("letters_fetch.ingest_failed", err=str(exc), exc_info=True)
    bound.info(
        "letters_fetch.done",
        saved=saved,
        ingested=result["ingested"],
        skipped=result["skipped"],
        new_symbols=result["new_symbols"],
        source_notes=notes,
        signals=signals,
    )
    return {"saved": saved, "source_notes": notes, "signals": signals, **result}


def main() -> None:
    """Morning entrypoint (DSM 08:50): store the letters only — never calls Ollama.

    The model legs run at night in ``letters_tag`` (2026-11-12).
    """
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    session_factory = make_session_factory(settings)
    with session_factory() as session:
        result = run(session, None, settings=settings)
    print(f"Done (letters only - model legs run at night in letters_tag): {result}")


if __name__ == "__main__":
    main()
