"""RAG building blocks without a database: detection, parsing, chunking, fusion, cursors."""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.errors import AppError
from app.db.pagination import decode_cursor, encode_cursor
from app.rag.chunking import chunk_blocks, document_text
from app.rag.detect import DOCX, MARKDOWN, PDF, TEXT, UnsupportedContent, detect_media_type
from app.rag.normalize import content_hash, normalize_text
from app.rag.parsing import Block, ParseError, parse_document
from app.rag.retrieval import reciprocal_rank_fusion
from app.rag.storage import FileStorage
from tests.rag_fixtures import MARKDOWN_DOC, make_docx, make_encrypted_pdf, make_pdf

# --- detection ---------------------------------------------------------------------


def test_detection_uses_content_not_filename() -> None:
    assert detect_media_type(make_pdf(["hello"]), "notes.txt") == PDF
    assert detect_media_type(b"plain words", "report.pdf") == TEXT
    assert detect_media_type(make_docx(), "x.bin") == DOCX
    assert detect_media_type(MARKDOWN_DOC.encode(), "grid.md") == MARKDOWN


@pytest.mark.parametrize(
    "data",
    [
        b"MZ\x90\x00\x03executable",
        b"\x89PNG\r\n\x1a\n....",
        b"text with \x00 nul",
        bytes(range(256)),
    ],
)
def test_binary_and_executable_content_is_rejected(data: bytes) -> None:
    with pytest.raises(UnsupportedContent):
        detect_media_type(data, "innocent.txt")


def test_zip_that_is_not_docx_is_rejected() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("payload.txt", "not a word document")
    with pytest.raises(UnsupportedContent) as excinfo:
        detect_media_type(buffer.getvalue(), "doc.docx")
    assert excinfo.value.code == "unsupported_media_type"


def test_zip_bomb_is_rejected_before_decompression() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", b"\0" * 3_000_000)
    with pytest.raises(UnsupportedContent) as excinfo:
        detect_media_type(buffer.getvalue(), "bomb.docx", max_uncompressed=1_000_000)
    assert excinfo.value.code == "archive_too_large"


# --- normalization ---------------------------------------------------------------


def test_normalization_fixes_unicode_controls_and_hyphenation() -> None:
    raw = "Eﬃcient  auto-\nmation\x07 at\u00a0scale\r\n\r\n\r\nNext"
    assert normalize_text(raw) == "Efficient automation at scale\n\nNext"


def test_content_hash_ignores_case_and_whitespace() -> None:
    assert content_hash("Battery  Storage\n") == content_hash("battery storage")


# --- parsing ---------------------------------------------------------------------


def test_pdf_blocks_keep_page_numbers() -> None:
    parsed = parse_document(PDF, make_pdf(["First page about wages.", "Second page about skills."]))
    assert parsed.page_count == 2
    assert [(b.page, "wages" in b.text) for b in parsed.blocks] == [(1, True), (2, False)]


def test_encrypted_pdf_is_reported_safely() -> None:
    with pytest.raises(ParseError) as excinfo:
        parse_document(PDF, make_encrypted_pdf("classified"))
    assert excinfo.value.code == "encrypted_pdf"


def test_docx_headings_become_section_paths_and_tables_are_kept() -> None:
    parsed = parse_document(DOCX, make_docx())
    sections = {b.section_path for b in parsed.blocks}
    assert "Methods > Sampling" in sections
    assert any("Pune | 140" in b.text for b in parsed.blocks)


def test_markdown_sections_and_inline_markup() -> None:
    parsed = parse_document(MARKDOWN, MARKDOWN_DOC.encode())
    paths = [b.section_path for b in parsed.blocks]
    assert paths == [
        "Renewable Grid Report",
        "Renewable Grid Report > Storage",
        "Renewable Grid Report > Storage > Costs",
    ]


def test_markdown_emphasis_is_stripped_but_snake_case_survives() -> None:
    doc = (
        "# Notes\n\nSet _max_report_words_ and **LLM_API_KEY**; "
        "see `DATABASE_URL` and __bold__ text.\n"
    )
    text = " ".join(b.text for b in parse_document(MARKDOWN, doc.encode()).blocks)
    assert "max_report_words" in text
    assert "LLM_API_KEY" in text
    assert "DATABASE_URL" in text
    assert "_max_report_words_" not in text  # the emphasis markers themselves are removed
    assert "**" not in text
    assert "__bold__" not in text


def test_empty_documents_are_rejected() -> None:
    with pytest.raises(ParseError) as excinfo:
        parse_document(TEXT, b"   \n\n  ")
    assert excinfo.value.code == "empty_content"


# --- chunking --------------------------------------------------------------------


def _words(n: int, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_chunks_respect_size_overlap_and_offsets() -> None:
    blocks = [Block(_words(500))]
    chunks = chunk_blocks(blocks, size_words=100, overlap_words=20)
    text, _ = document_text(blocks)
    assert all(c.token_count <= 100 for c in chunks)
    assert all(text[c.char_start : c.char_end] == c.text for c in chunks)
    assert chunks[1].text.split()[0] == chunks[0].text.split()[80]  # 20-word overlap
    assert chunks[-1].text.endswith("w499")


def test_chunks_never_cross_sections_and_track_pages() -> None:
    blocks = [
        Block("Alpha one. " * 30, page=1, section_path="A"),
        Block("Alpha two. " * 30, page=2, section_path="A"),
        Block("Beta text. " * 10, page=3, section_path="B"),
    ]
    chunks = chunk_blocks(blocks, size_words=200, overlap_words=10)
    assert [(c.section_path, c.page_start, c.page_end) for c in chunks] == [
        ("A", 1, 2),
        ("B", 3, 3),
    ]


def test_chunks_prefer_sentence_boundaries() -> None:
    sentence = "This sentence has exactly eight words in it. "
    chunks = chunk_blocks([Block(sentence * 40)], size_words=50, overlap_words=0)
    assert all(c.text.endswith(".") for c in chunks[:-1])


def test_invalid_chunk_configuration_is_rejected() -> None:
    with pytest.raises(ValueError, match="overlap"):
        chunk_blocks([Block("x")], size_words=10, overlap_words=10)


# --- fusion, cursors, storage ------------------------------------------------------


def test_reciprocal_rank_fusion_rewards_agreement() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    fused = reciprocal_rank_fusion([[a, b, c], [b, a]])
    assert fused[a] == pytest.approx(fused[b])  # ranks (1,2) and (2,1)
    assert fused[a] > fused[c]


def test_cursor_round_trip_and_rejection() -> None:
    when, row = datetime(2026, 11, 13, tzinfo=UTC), uuid.uuid4()
    assert decode_cursor(encode_cursor(when, row)) == (when, row)
    with pytest.raises(AppError):
        decode_cursor("not-a-cursor")


async def test_storage_keys_cannot_escape_the_root(tmp_path: Path) -> None:
    storage = FileStorage(tmp_path)
    await storage.save("ws/doc", b"data")
    assert await storage.read("ws/doc") == b"data"
    with pytest.raises(ValueError, match="escapes"):
        await storage.save("../../etc/passwd", b"x")
