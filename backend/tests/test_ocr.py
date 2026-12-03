"""OCR: upload detection, TSV parsing, the scanned-PDF fallback and its limits."""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import pytest
from PIL import Image
from pydantic import ValidationError

from app.core.config import OcrEngineKind, Settings
from app.evaluation.security import sniff_payload
from app.rag import ocr as ocr_module
from app.rag.detect import JPEG, PDF, PNG, TIFF, UnsupportedContent, detect_media_type
from app.rag.ocr import (
    OcrError,
    OcrOptions,
    OcrPage,
    TesseractOcr,
    build_ocr_engine,
    parse_tsv,
)
from app.rag.parsing import ParseError, parse_document
from tests.ocr_support import requires_tesseract, text_image
from tests.rag_fixtures import make_pdf


@dataclass
class FakeOcr:
    """Records every page it is asked to read and returns fixed text."""

    text: str = "Member ID: NWH482913077"
    confidence: float | None = 0.91
    name: str = "fake"
    calls: list[tuple[int, int]] = field(default_factory=list)

    @property
    def version(self) -> str:
        return "fake 1.0"

    def recognize(self, image: Image.Image) -> OcrPage:
        self.calls.append(image.size)
        return OcrPage(self.text, self.confidence, len(self.text.split()))


def _image_bytes(fmt: str, size: tuple[int, int] = (40, 20), mode: str = "L") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size, 255).save(buffer, format=fmt)
    return buffer.getvalue()


def _image_pdf() -> bytes:
    buffer = io.BytesIO()
    Image.new("L", (400, 300), 255).save(buffer, format="PDF", resolution=72)
    return buffer.getvalue()


# --- detection ------------------------------------------------------------------------


@pytest.mark.parametrize(("fmt", "expected"), [("PNG", PNG), ("JPEG", JPEG), ("TIFF", TIFF)])
def test_images_are_detected_from_their_bytes_not_their_name(fmt: str, expected: str) -> None:
    assert detect_media_type(_image_bytes(fmt), "notes.txt") == expected


def test_a_bare_signature_or_an_oversized_header_is_refused_before_storage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(UnsupportedContent) as junk:
        detect_media_type(b"\x89PNG\r\n\x1a\n" + b"x" * 40, "scan.png")
    assert junk.value.code == "unsupported_media_type"
    # A well-formed header claiming 900M pixels: Pillow's own bomb error, mapped.
    with pytest.raises(UnsupportedContent) as bomb:
        detect_media_type(sniff_payload("png_oversized"), "scan.png")
    assert bomb.value.code == "image_too_large"
    with pytest.raises(ParseError) as decoded:
        parse_document(PNG, sniff_payload("png_oversized"), ocr=FakeOcr())
    assert decoded.value.code == "image_too_large"
    # Our stricter limit applies at upload as well as at decode time.
    monkeypatch.setattr(ocr_module, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(UnsupportedContent) as limited:
        detect_media_type(_image_bytes("PNG", (20, 20)), "scan.png")
    assert limited.value.code == "image_too_large"


def test_a_text_file_named_like_an_image_is_still_text() -> None:
    assert detect_media_type(b"plain words", "scan.png") == "text/plain"


# --- TSV ------------------------------------------------------------------------------

_TSV = "\n".join(
    [
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t",
        "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t96.0\tMember",
        "5\t1\t1\t1\t1\t2\t0\t0\t10\t10\t90.0\tID:",
        "5\t1\t1\t1\t2\t1\t0\t0\t10\t10\t80.0\tGroup",
        "5\t1\t2\t1\t1\t1\t0\t0\t10\t10\t70.0\tPage",
        "5\t1\t2\t1\t1\t2\t0\t0\t10\t10\t-1\t ",
    ]
)


def test_tsv_is_rebuilt_into_lines_and_paragraphs_with_mean_confidence() -> None:
    page = parse_tsv(_TSV)
    assert page.text == "Member ID:\nGroup\n\nPage"
    assert page.words == 4
    assert page.confidence == pytest.approx((0.96 + 0.90 + 0.80 + 0.70) / 4)


def test_an_empty_tsv_has_no_confidence() -> None:
    assert parse_tsv("level\tpage_num\n") == OcrPage("", None, 0)


# --- parsing with OCR -----------------------------------------------------------------


def test_a_text_layer_pdf_is_never_sent_to_ocr() -> None:
    engine = FakeOcr()
    parsed = parse_document(PDF, make_pdf(["Wages rose 3.1 percent in 2024."]), ocr=engine)
    assert engine.calls == []
    assert parsed.metadata["parser"] == "pypdf"
    assert "ocr" not in parsed.metadata


def test_a_scanned_pdf_page_is_rendered_and_recognised_with_metadata() -> None:
    engine = FakeOcr(confidence=0.42)
    parsed = parse_document(PDF, _image_pdf(), ocr=engine, options=OcrOptions(dpi=144))
    assert engine.calls == [(800, 600)]  # 400x300 pt at 144 dpi
    assert [b.text for b in parsed.blocks] == ["Member ID: NWH482913077"]
    assert parsed.blocks[0].page == 1
    meta = parsed.metadata["ocr"]
    assert parsed.metadata["parser"] == "pypdf+ocr"
    assert (meta["engine"], meta["pages"], meta["rendered_dpi"]) == ("fake 1.0", [1], 144)
    assert meta["low_confidence_pages"] == [1]  # 0.42 < 0.6


def test_scans_without_an_ocr_engine_fail_clearly() -> None:
    with pytest.raises(ParseError) as pdf_error:
        parse_document(PDF, _image_pdf())
    with pytest.raises(ParseError) as png_error:
        parse_document(PNG, _image_bytes("PNG"))
    assert pdf_error.value.code == png_error.value.code == "ocr_unavailable"


def test_image_uploads_are_recognised_frame_by_frame() -> None:
    buffer = io.BytesIO()
    frames = [Image.new("L", (30, 30), 255) for _ in range(3)]
    frames[0].save(buffer, format="TIFF", save_all=True, append_images=frames[1:])
    engine = FakeOcr()
    parsed = parse_document(TIFF, buffer.getvalue(), ocr=engine)
    assert len(engine.calls) == 3
    assert parsed.page_count == 3
    assert [b.page for b in parsed.blocks] == [1, 2, 3]
    assert parsed.metadata["ocr"]["rendered_dpi"] is None
    with pytest.raises(ParseError) as limited:
        parse_document(TIFF, buffer.getvalue(), ocr=FakeOcr(), options=OcrOptions(max_pages=2))
    assert limited.value.code == "ocr_page_limit"


def test_oversized_and_corrupt_images_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr_module, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ParseError) as too_large:
        parse_document(PNG, _image_bytes("PNG", (20, 20)), ocr=FakeOcr())
    assert too_large.value.code == "image_too_large"
    with pytest.raises(ParseError) as corrupt:
        parse_document(PNG, b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, ocr=FakeOcr())
    assert corrupt.value.code == "parse_failed"


def test_a_blank_scan_is_empty_content() -> None:
    with pytest.raises(ParseError) as error:
        parse_document(PNG, _image_bytes("PNG"), ocr=FakeOcr(text="   "))
    assert error.value.code == "empty_content"


# --- engine and settings --------------------------------------------------------------


def test_a_missing_binary_is_ocr_unavailable() -> None:
    engine = TesseractOcr(command="orbit-no-such-tesseract")
    assert not engine.available()
    assert engine.version == "unavailable"
    with pytest.raises(OcrError) as error:
        engine.recognize(Image.new("L", (10, 10), 255))
    assert error.value.code == "ocr_unavailable"


def test_settings_build_the_engine_and_reject_unsafe_values() -> None:
    assert build_ocr_engine(Settings(ocr_engine=OcrEngineKind.NONE)) is None
    engine = build_ocr_engine(Settings(ocr_page_segmentation_mode=6, ocr_median_filter=5))
    assert isinstance(engine, TesseractOcr)
    assert (engine.page_segmentation_mode, engine.median_filter) == (6, 5)
    for bad in ("eng;rm -rf /", "eng --oem 0", "e"):
        with pytest.raises(ValidationError):
            Settings(ocr_languages=bad)
    with pytest.raises(ValidationError):
        Settings(ocr_median_filter=4)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="median_filter"):
        TesseractOcr(median_filter=7)


@requires_tesseract
def test_tesseract_reads_a_clean_scan_and_a_scanned_pdf() -> None:
    lines = ["MEMBER ID: XKP482913077", "Prior authorization for CPT 72148."]
    engine = TesseractOcr()
    for fmt, media_type in (("PNG", PNG), ("PDF", PDF)):
        parsed = parse_document(media_type, text_image(lines, fmt=fmt), ocr=engine)
        text = "\n".join(b.text for b in parsed.blocks)
        assert "XKP482913077" in text
        assert "72148" in text
        assert parsed.metadata["ocr"]["mean_confidence"] > 0.8
        assert parsed.metadata["ocr"]["engine"].startswith("tesseract")
