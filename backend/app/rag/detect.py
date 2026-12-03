"""Upload type detection from content (security model §7.3).

The decision is made from the bytes, never from the filename or the
client-supplied Content-Type. The filename only distinguishes Markdown from
plain text once the bytes are verified to be text. DOCX archives are checked
against zip-bomb limits before anything is decompressed. PNG, JPEG and TIFF
scans are accepted only when the signature is backed by a header Pillow can
read as that same format, with a pixel count under the limit; a file with
just the magic bytes is rejected here, before it is stored. Pixels are
decoded later, by the OCR worker (`app.rag.ocr`).
"""

from __future__ import annotations

import io
import warnings
import zipfile
from pathlib import PurePath

from app.rag import ocr

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT = "text/plain"
MARKDOWN = "text/markdown"
PNG = "image/png"
JPEG = "image/jpeg"
TIFF = "image/tiff"
IMAGE_TYPES = frozenset({PNG, JPEG, TIFF})
ALLOWED_MEDIA_TYPES = frozenset({PDF, DOCX, TEXT, MARKDOWN, *IMAGE_TYPES})
_IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", PNG),
    (b"\xff\xd8\xff", JPEG),
    (b"II*\x00", TIFF),
    (b"MM\x00*", TIFF),
)
_PILLOW_FORMATS = {PNG: "PNG", JPEG: "JPEG", TIFF: "TIFF"}

MAX_ARCHIVE_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 2000
MAX_COMPRESSION_RATIO = 200
_MARKDOWN_SUFFIXES = frozenset({".md", ".markdown", ".mdown"})


class UnsupportedContent(Exception):
    """The bytes are not an allowed document type (or are an unsafe archive)."""

    def __init__(self, code: str = "unsupported_media_type") -> None:
        super().__init__(code)
        self.code = code


def detect_media_type(
    data: bytes,
    filename: str,
    *,
    max_uncompressed: int = MAX_ARCHIVE_UNCOMPRESSED_BYTES,
) -> str:
    if data.startswith(b"%PDF-"):
        return PDF
    if data.startswith(b"PK\x03\x04"):
        _check_docx(data, max_uncompressed)
        return DOCX
    for signature, media_type in _IMAGE_SIGNATURES:
        if data.startswith(signature):
            _check_image(data, media_type)
            return media_type
    text = decode_text(data)
    if text is None:
        raise UnsupportedContent()
    if PurePath(filename).suffix.lower() in _MARKDOWN_SUFFIXES:
        return MARKDOWN
    return TEXT


def decode_text(data: bytes) -> str | None:
    """UTF-8 text without NUL bytes and with almost no control characters, else None."""
    if b"\x00" in data:
        return None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    if not text.strip():
        return text
    controls = sum(1 for ch in text if ord(ch) < 32 and ch not in "\n\r\t\f")
    return text if controls / len(text) < 0.01 else None


def _check_docx(data: bytes, max_uncompressed: int) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UnsupportedContent() from exc
    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES:
            raise UnsupportedContent("archive_too_large")
        total = sum(entry.file_size for entry in entries)
        compressed = sum(entry.compress_size for entry in entries) or 1
        if total > max_uncompressed or total / compressed > MAX_COMPRESSION_RATIO:
            raise UnsupportedContent("archive_too_large")
        names = {entry.filename for entry in entries}
        if "[Content_Types].xml" not in names or "word/document.xml" not in names:
            raise UnsupportedContent()


def _check_image(data: bytes, media_type: str) -> None:
    """A readable header of the signalled format, under the pixel limit (no decode)."""
    from PIL import Image, UnidentifiedImageError

    try:
        with warnings.catch_warnings():
            # Pillow's own bomb warning: the stricter limit below is enforced instead.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                found, (width, height) = image.format, image.size
    except Image.DecompressionBombError as exc:
        raise UnsupportedContent("image_too_large") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise UnsupportedContent() from exc
    if found != _PILLOW_FORMATS[media_type] or width <= 0 or height <= 0:
        raise UnsupportedContent()
    if width * height > ocr.MAX_IMAGE_PIXELS:
        raise UnsupportedContent("image_too_large")
