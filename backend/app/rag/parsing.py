"""Text extraction with structure: PDF pages, DOCX/Markdown section paths, OCR.

Every block carries the page (PDF, image frame) or section path (DOCX headings,
Markdown ATX headings) it came from, so each chunk can be traced back to its
location. Failures raise `ParseError` with a safe code stored on the document.

Scanned content (docs/document-ai.md): a PDF page whose text layer has fewer
than `OcrOptions.min_page_chars` characters is rendered and recognised with the
OCR engine; PNG, JPEG and TIFF uploads are recognised frame by frame. The OCR
engine, mean word confidence per page and low-confidence pages are recorded in
the document metadata. Without an engine, a document with no text layer fails
with `ocr_unavailable` instead of being stored empty.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Any

from app.rag.detect import DOCX, IMAGE_TYPES, MARKDOWN, PDF, TEXT, decode_text
from app.rag.normalize import normalize_text
from app.rag.ocr import (
    OcrEngine,
    OcrError,
    OcrOptions,
    OcrPage,
    image_frames,
    open_image,
    render_pdf_pages,
)

MAX_PDF_PAGES = 2000
MAX_TEXT_CHARS = 5_000_000


class ParseError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Block:
    text: str
    page: int | None = None
    section_path: str | None = None


@dataclass
class ParsedDocument:
    blocks: list[Block]
    page_count: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def parse_document(
    media_type: str,
    data: bytes,
    *,
    ocr: OcrEngine | None = None,
    options: OcrOptions | None = None,
) -> ParsedDocument:
    opts = options or OcrOptions()
    if media_type == PDF:
        parsed = _parse_pdf(data, ocr, opts)
    elif media_type in IMAGE_TYPES:
        parsed = _parse_image(data, ocr, opts)
    elif media_type == DOCX:
        parsed = _parse_docx(data)
    elif media_type in (MARKDOWN, TEXT):
        text = decode_text(data)
        if text is None:
            raise ParseError("parse_failed")
        parsed = _parse_markdown(text) if media_type == MARKDOWN else _parse_plain(text)
    else:
        raise ParseError("unsupported_media_type")

    blocks = [Block(normalize_text(b.text), b.page, b.section_path) for b in parsed.blocks]
    parsed.blocks = [b for b in blocks if b.text]
    if sum(len(b.text) for b in parsed.blocks) > MAX_TEXT_CHARS:
        raise ParseError("too_much_text")
    if not parsed.blocks:
        raise ParseError("empty_content")
    return parsed


def _paragraphs(text: str) -> list[str]:
    return [part for part in re.split(r"\n\s*\n", text) if part.strip()]


def _parse_pdf(data: bytes, ocr: OcrEngine | None, options: OcrOptions) -> ParsedDocument:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ParseError("encrypted_pdf")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ParseError("too_many_pages")
        texts = [page.extract_text() or "" for page in reader.pages]
    except ParseError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, OSError) as exc:
        raise ParseError("parse_failed") from exc

    scanned = [i for i, text in enumerate(texts) if len(text.strip()) < options.min_page_chars]
    recognised: dict[int, OcrPage] = {}
    if scanned and ocr is not None:
        if len(scanned) > options.max_pages:
            raise ParseError("ocr_page_limit")
        try:
            for index, image in zip(
                scanned, render_pdf_pages(data, scanned, options.dpi), strict=True
            ):
                recognised[index] = ocr.recognize(image)
        except OcrError as exc:
            raise ParseError(exc.code) from exc
    elif scanned and len(scanned) == len(texts) and not any(t.strip() for t in texts):
        raise ParseError("ocr_unavailable")

    blocks: list[Block] = []
    for index, text in enumerate(texts):
        page_text = recognised[index].text if index in recognised else text
        for paragraph in _paragraphs(page_text):
            blocks.append(Block(paragraph, page=index + 1))
    metadata: dict[str, Any] = {"parser": "pypdf+ocr" if recognised else "pypdf"}
    if recognised:
        metadata["ocr"] = _ocr_metadata(ocr, recognised, options, rendered_dpi=options.dpi)
    elif scanned:
        # Pages without a text layer that were not recognised (OCR disabled).
        metadata["ocr_skipped_pages"] = [i + 1 for i in scanned]
    return ParsedDocument(blocks, page_count=len(texts), metadata=metadata)


def _parse_image(data: bytes, ocr: OcrEngine | None, options: OcrOptions) -> ParsedDocument:
    if ocr is None:
        raise ParseError("ocr_unavailable")
    recognised: dict[int, OcrPage] = {}
    try:
        image = open_image(data)
        for index, frame in enumerate(image_frames(image, options.max_pages)):
            recognised[index] = ocr.recognize(frame)
    except OcrError as exc:
        raise ParseError(exc.code) from exc
    blocks = [
        Block(paragraph, page=index + 1)
        for index, page in recognised.items()
        for paragraph in _paragraphs(page.text)
    ]
    return ParsedDocument(
        blocks,
        page_count=len(recognised),
        metadata={
            "parser": "image+ocr",
            "ocr": _ocr_metadata(ocr, recognised, options, rendered_dpi=None),
        },
    )


def _ocr_metadata(
    ocr: OcrEngine | None,
    pages: dict[int, OcrPage],
    options: OcrOptions,
    *,
    rendered_dpi: int | None,
) -> dict[str, Any]:
    scored = {i: p.confidence for i, p in pages.items() if p.confidence is not None}
    words = sum(p.words for p in pages.values())
    weighted = sum((p.confidence or 0) * p.words for p in pages.values())
    return {
        "engine": ocr.version if ocr is not None else "none",
        # PDF pages are rendered at this resolution; image uploads are used as sent.
        "rendered_dpi": rendered_dpi,
        "pages": sorted(i + 1 for i in pages),
        "words": words,
        "mean_confidence": round(weighted / words, 4) if words else None,
        "page_confidence": {str(i + 1): round(c, 4) for i, c in sorted(scored.items())},
        "low_confidence_pages": sorted(
            i + 1 for i, c in scored.items() if c < options.low_confidence
        ),
    }


def _parse_docx(data: bytes) -> ParsedDocument:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises a variety of zip/xml errors
        raise ParseError("parse_failed") from exc

    sections: list[str] = []
    blocks: list[Block] = []
    for element in document.element.body.iterchildren():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(element, document)
            text = paragraph.text.strip()
            if not text:
                continue
            level = _heading_level(paragraph.style.name if paragraph.style else None)
            if level is not None:
                del sections[level - 1 :]
                sections.append(text)
                continue
            blocks.append(Block(text, section_path=" > ".join(sections) or None))
        elif tag == "tbl":
            table = Table(element, document)
            rows = [" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows]
            text = "\n".join(row for row in rows if row.strip(" |"))
            if text:
                blocks.append(Block(text, section_path=" > ".join(sections) or None))
    return ParsedDocument(blocks, metadata={"parser": "python-docx"})


def _heading_level(style_name: str | None) -> int | None:
    if not style_name:
        return None
    if style_name == "Title":
        return 1
    match = re.fullmatch(r"Heading (\d)", style_name)
    return int(match.group(1)) if match else None


_ATX_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_EMPHASIS = re.compile(r"(\*\*|\*|`)(\S(?:.*?\S)?)\1")
# Underscore emphasis only at word boundaries, so snake_case identifiers such as
# LLM_API_KEY or max_report_words survive parsing intact.
_UNDERSCORE_EMPHASIS = re.compile(r"(?<!\w)(__|_)(\S(?:.*?\S)?)\1(?!\w)")


def _strip_inline_markdown(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    return _UNDERSCORE_EMPHASIS.sub(r"\2", _EMPHASIS.sub(r"\2", text))


def _parse_markdown(text: str) -> ParsedDocument:
    sections: list[str] = []
    blocks: list[Block] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            blocks.append(
                Block(
                    _strip_inline_markdown("\n".join(buffer)),
                    section_path=" > ".join(sections) or None,
                )
            )
            buffer.clear()

    in_fence = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        heading = None if in_fence else _ATX_HEADING.match(line)
        if heading:
            flush()
            level = len(heading.group(1))
            del sections[level - 1 :]
            sections.append(_strip_inline_markdown(heading.group(2)))
        elif not line.strip() and not in_fence:
            flush()
        else:
            buffer.append(line)
    flush()
    return ParsedDocument(blocks, metadata={"parser": "markdown"})


def _parse_plain(text: str) -> ParsedDocument:
    return ParsedDocument([Block(p) for p in _paragraphs(text)], metadata={"parser": "text"})
