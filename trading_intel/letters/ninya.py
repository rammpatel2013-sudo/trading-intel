"""Ninya research archive -> knowledge base (documents + chunks). Added 2026-12-05.

The public "Ninya Data" Google Sheet keeps a Research_EN tab: one row per sell-side /
desk note (date, bank, author, title, one-line takeaway) with a public Drive PDF. No
login is needed for the sheet or the PDFs.

Two legs, same split as the other letters:

* ``store_new`` (morning ``letters_fetch``, NO model): reads the sheet, and for every
  row whose Drive file is not yet stored, downloads the PDF, extracts its text and
  writes one ``documents`` row (source ``ninya``) plus its ``chunks`` WITHOUT an
  embedding. Chunk 0 is the sheet row itself (date | bank | author | title |
  takeaway), so the row is kept even when the PDF is a scan with no text.
* ``embed_missing`` (night ``letters_tag``, local Ollama): fills the embedding on
  ninya chunks that have none, so ``search_knowledge`` finds them.

Dedup is by Drive file id inside ``documents.path`` (``ninya/<drive_id>/<label>``), so
a run that already has the file never downloads it again (rule 5). Descriptive
research context only, never a signal (rule 4).
"""

from __future__ import annotations

import hashlib
import html as _html
import io
import re
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

import httpx
import structlog
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from trading_intel.memory.chunking import chunk_text
from trading_intel.memory.embeddings import format_vector
from trading_intel.memory.models import Chunk, Document

if TYPE_CHECKING:
    from trading_intel.synthesis.llm import LLMProvider

log = structlog.get_logger(__name__)

SHEET_ID = "1kI-d7paG5Fx-RlpnRXSeAJicesAFElwxPOM9-NFomKw"
RESEARCH_GID = "1287452673"  # tab Research_EN (Informes_ES is the same set in Spanish)
SHEET_URL = (
    f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/htmlview/sheet"
    f"?headers=true&gid={RESEARCH_GID}"
)
PDF_URL = "https://drive.google.com/uc?export=download&id={}"

SOURCE = "ninya"
#: The knowledge kind ``search_knowledge`` reads by default (desk frameworks / flows).
KIND = "methodology"
#: New PDFs downloaded per run at most (the first run back-fills ~110, ~160 MB).
MAX_NEW_PER_RUN = 150
#: Chunks embedded per night run at most (Ollama on the laptop; resumes next night).
MAX_EMBED_PER_RUN = 3000
_EMBED_BATCH = 32
_TIMEOUT = httpx.Timeout(90.0, connect=15.0)

_TR = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_TD = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_DRIVE = re.compile(r"drive\.google\.com/file/d/([A-Za-z0-9_-]+)")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True, slots=True)
class NinyaRow:
    """One report row of the Research_EN tab."""

    report_date: date
    bank: str
    author: str
    title: str
    file_name: str
    drive_id: str
    takeaway: str


def _cell_text(cell: str) -> str:
    cell = re.sub(r"<br\s*/?>", " ", cell, flags=re.I)
    cell = re.sub(r"<[^>]+>", "", cell)
    return re.sub(r"\s+", " ", _html.unescape(cell)).strip()


def parse_sheet(page: str) -> list[NinyaRow]:
    """Report rows from the sheet's htmlview page (rows without a date or a PDF are skipped).

    Columns: (spacer) | No. | Date | Bank | Author | Title | Link / File | Key Takeaway.
    """
    rows: list[NinyaRow] = []
    seen: set[str] = set()
    for tr in _TR.findall(page):
        cells = _TD.findall(tr)
        if len(cells) < 8:
            continue
        txt = [_cell_text(c) for c in cells]
        if not _DATE.match(txt[2]):
            continue
        m = _DRIVE.search(cells[6])
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        try:
            d = date.fromisoformat(txt[2])
        except ValueError:
            continue
        rows.append(
            NinyaRow(
                report_date=d, bank=txt[3], author=txt[4], title=txt[5],
                file_name=txt[6], drive_id=m.group(1), takeaway=txt[7],
            )
        )
    return rows


def doc_path(row: NinyaRow) -> str:
    """``ninya/<drive_id>/<date> <bank> - <title>`` (fits documents.path; stem reads well)."""
    label = f"{row.report_date.isoformat()} {row.bank} - {row.title}"
    label = re.sub(r"[\\/\r\n\t]+", "-", label).strip()[:300]
    return f"{SOURCE}/{row.drive_id}/{label}"


def header_chunk(row: NinyaRow) -> str:
    """Chunk 0: the sheet row in plain words, so it is searchable on its own."""
    who = f"{row.bank} ({row.author})" if row.author else row.bank
    return (
        f"Ninya research {row.report_date.isoformat()} | {who}\n"
        f"Title: {row.title}\n"
        f"Takeaway: {row.takeaway}"
    )


def pdf_text(data: bytes) -> tuple[str, int]:
    """Text + page count of a PDF held in memory ('' for a scan with no text layer)."""
    from pypdf import PdfReader

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        reader = PdfReader(io.BytesIO(data))
        parts: list[str] = []
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:  # noqa: BLE001 — one bad page must not kill the report
                parts.append("")
    return "\n".join(parts), len(reader.pages)


def fetch_sheet(client: httpx.Client) -> str:
    r = client.get(SHEET_URL)
    r.raise_for_status()
    return r.text


def fetch_pdf(client: httpx.Client, drive_id: str) -> bytes:
    r = client.get(PDF_URL.format(drive_id))
    r.raise_for_status()
    if not r.content.startswith(b"%PDF-"):
        raise ValueError(f"not a PDF ({len(r.content)} bytes)")
    return r.content


def stored_ids(session: Session) -> set[str]:
    """Drive ids already in ``documents`` (path ``ninya/<id>/...``)."""
    paths = session.execute(
        select(Document.path).where(Document.source == SOURCE)
    ).scalars().all()
    return {p.split("/")[1] for p in paths if p.count("/") >= 2}


def add_chunks(session: Session, document_id: int, texts: list[str], day: date) -> None:
    """Insert chunk rows with no embedding (the pgvector column stays NULL until the night leg)."""
    for idx, t in enumerate(texts):
        session.add(Chunk(document_id=document_id, chunk_idx=idx, text=t, date=day))


def store_new(
    session: Session,
    *,
    get_sheet: Callable[[], str],
    get_pdf: Callable[[str], bytes],
    limit: int = MAX_NEW_PER_RUN,
) -> dict:
    """Store every report not yet in ``documents``. No model calls. Commits per report."""
    rows = parse_sheet(get_sheet())
    have = stored_ids(session)
    new = [r for r in rows if r.drive_id not in have]
    stored = failed = 0
    for row in new[:limit]:
        try:
            data = get_pdf(row.drive_id)
            sha = hashlib.sha256(data).hexdigest()
            dup = session.execute(
                select(Document.id).where(Document.sha256 == sha)
            ).scalar_one_or_none()
            if dup is not None:  # same file already ingested another way
                sha = hashlib.sha256(f"{SOURCE}:{row.drive_id}".encode()).hexdigest()
            body, pages = pdf_text(data)
            doc = Document(
                path=doc_path(row), source=SOURCE, type="pdf", kind=KIND, sha256=sha,
                page_count=pages or None, ingested_at=datetime.now(UTC),
            )
            session.add(doc)
            session.flush()
            add_chunks(session, doc.id, [header_chunk(row), *chunk_text(body)], row.report_date)
            session.commit()
            stored += 1
        except Exception as exc:  # noqa: BLE001 — one bad file must not stop the rest
            session.rollback()
            failed += 1
            log.warning("ninya.store_failed", drive_id=row.drive_id, err=str(exc))
    out = {
        "rows": len(rows), "new": len(new), "stored": stored, "failed": failed,
        "left": max(0, len(new) - limit),
    }
    log.info("ninya.stored", **out)
    return out


def sync(session: Session) -> dict:
    """Morning leg: sheet -> new reports stored (text, no embeddings)."""
    with httpx.Client(timeout=_TIMEOUT, follow_redirects=True) as client:
        return store_new(
            session,
            get_sheet=lambda: fetch_sheet(client),
            get_pdf=lambda i: fetch_pdf(client, i),
        )


_MISSING = text(
    "SELECT c.id, c.text FROM chunks c JOIN documents d ON d.id = c.document_id "
    "WHERE d.source = :source AND c.embedding IS NULL ORDER BY c.id LIMIT :n"
)
_SET_EMBEDDING = text("UPDATE chunks SET embedding = CAST(:embedding AS vector) WHERE id = :id")


def embed_missing(
    session: Session,
    llm: LLMProvider,
    *,
    model: str | None = None,
    limit: int = MAX_EMBED_PER_RUN,
) -> int:
    """Night leg: embed ninya chunks that have no embedding yet. Commits per batch."""
    rows = session.execute(_MISSING, {"source": SOURCE, "n": int(limit)}).all()
    done = 0
    for i in range(0, len(rows), _EMBED_BATCH):
        batch = rows[i : i + _EMBED_BATCH]
        vectors = llm.embed([r[1] for r in batch], model=model)
        if len(vectors) != len(batch):
            raise ValueError(f"embed returned {len(vectors)} vectors for {len(batch)} chunks")
        session.execute(
            _SET_EMBEDDING,
            [
                {"id": r[0], "embedding": format_vector(v)}
                for r, v in zip(batch, vectors, strict=True)
            ],
        )
        session.commit()
        done += len(batch)
    log.info("ninya.embedded", chunks=done, pending_seen=len(rows))
    return done
