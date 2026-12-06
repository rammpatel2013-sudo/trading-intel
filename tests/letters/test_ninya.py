"""Ninya research archive -> documents + chunks (2026-12-05)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.letters import ninya
from trading_intel.memory.models import Document

_FIXTURE = Path(__file__).parent / "fixtures" / "ninya_research_sample.html"
_PDF = b"%PDF-1.4 fake"


def _session() -> Session:
    engine = create_engine("sqlite://")
    Document.__table__.create(engine)
    return Session(engine)


def _fake_text(data: bytes) -> tuple[str, int]:
    return ("Body paragraph about CTA flows. " * 60, 3)


def test_parse_reads_the_report_rows():
    rows = ninya.parse_sheet(_FIXTURE.read_text(encoding="utf-8"))
    assert [r.drive_id for r in rows] == [
        "1wwhoucMXwyItfbfmDzA3yaS9HRfHUXst",
        "1V0G_gUNVekNkre4_o3kAQKmIwehTUfmj",
    ]
    first = rows[0]
    assert first.report_date == date(2026, 12, 5)
    assert first.bank == "Goldman Sachs"
    assert first.title.startswith("CTAs Buy Regardless")
    assert first.takeaway.startswith("Goldman Sachs projects CTA buying")
    assert first.file_name.endswith(".pdf")


def test_parse_ignores_header_and_blank_rows():
    assert ninya.parse_sheet("<table><tr><td>x</td></tr></table>") == []


def test_doc_path_keeps_the_drive_id_and_a_readable_label():
    row = ninya.parse_sheet(_FIXTURE.read_text(encoding="utf-8"))[0]
    p = ninya.doc_path(row)
    assert p.startswith("ninya/1wwhoucMXwyItfbfmDzA3yaS9HRfHUXst/2026-12-05 Goldman Sachs - CTAs")
    assert p.count("/") == 2 and len(p) <= 512


def test_header_chunk_carries_the_takeaway():
    row = ninya.parse_sheet(_FIXTURE.read_text(encoding="utf-8"))[0]
    h = ninya.header_chunk(row)
    assert "2026-12-05" in h and "Goldman Sachs" in h and "Takeaway: Goldman Sachs projects" in h


def test_store_new_writes_each_report_once(monkeypatch):
    chunks: list[tuple[int, int, date]] = []
    monkeypatch.setattr(
        ninya, "add_chunks",
        lambda s, doc_id, texts, day: chunks.append((doc_id, len(texts), day)),
    )
    monkeypatch.setattr(ninya, "pdf_text", _fake_text)
    page = _FIXTURE.read_text(encoding="utf-8")
    pulled: list[str] = []

    def _pdf(i: str) -> bytes:
        pulled.append(i)
        return _PDF + i.encode()

    s = _session()
    out = ninya.store_new(s, get_sheet=lambda: page, get_pdf=_pdf)
    assert out["stored"] == 2 and out["failed"] == 0
    docs = s.execute(select(Document)).scalars().all()
    assert {d.source for d in docs} == {"ninya"} and {d.kind for d in docs} == {ninya.KIND}
    assert all(n >= 2 for _, n, _ in chunks)  # header chunk + body chunks
    assert chunks[0][2] == date(2026, 12, 5)

    again = ninya.store_new(s, get_sheet=lambda: page, get_pdf=_pdf)
    assert again["new"] == 0 and again["stored"] == 0
    assert len(pulled) == 2  # nothing downloaded twice


def test_store_new_keeps_going_after_a_bad_file(monkeypatch):
    monkeypatch.setattr(ninya, "add_chunks", lambda *a: None)
    monkeypatch.setattr(ninya, "pdf_text", _fake_text)
    page = _FIXTURE.read_text(encoding="utf-8")

    def _pdf(i: str) -> bytes:
        if i.startswith("1ww"):
            raise ValueError("not a PDF")
        return _PDF + i.encode()

    s = _session()
    out = ninya.store_new(s, get_sheet=lambda: page, get_pdf=_pdf)
    assert out["stored"] == 1 and out["failed"] == 1


def test_store_new_respects_the_per_run_cap(monkeypatch):
    monkeypatch.setattr(ninya, "add_chunks", lambda *a: None)
    monkeypatch.setattr(ninya, "pdf_text", _fake_text)
    page = _FIXTURE.read_text(encoding="utf-8")
    s = _session()
    out = ninya.store_new(s, get_sheet=lambda: page, get_pdf=lambda i: _PDF + i.encode(), limit=1)
    assert out["stored"] == 1 and out["left"] == 1


def test_scanned_pdf_still_keeps_the_sheet_row(monkeypatch):
    seen: list[list[str]] = []
    monkeypatch.setattr(ninya, "add_chunks", lambda s, d, texts, day: seen.append(texts))
    monkeypatch.setattr(ninya, "pdf_text", lambda data: ("", 10))
    page = _FIXTURE.read_text(encoding="utf-8")
    s = _session()
    ninya.store_new(s, get_sheet=lambda: page, get_pdf=lambda i: _PDF + i.encode())
    assert all(len(t) == 1 and t[0].startswith("Ninya research") for t in seen)


def test_fetch_pdf_rejects_a_html_page():
    import httpx
    import pytest

    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, text="<html>")))
    with pytest.raises(ValueError):
        ninya.fetch_pdf(client, "abc")
