"""OCR for scanned PDF pages and images (docs/document-ai.md).

`TesseractOcr` runs the `tesseract` binary once per page image: the PNG is
written to its stdin and TSV word boxes are read from stdout. There is no
shell, the arguments are fixed (the language list is validated by the
settings pattern), and every call has a timeout. The TSV gives each word's
confidence, so a page's mean confidence can be recorded and low-confidence
pages flagged instead of silently trusted.

Text is rebuilt from the TSV hierarchy: words joined into lines, lines into
paragraphs (a blank line between Tesseract paragraphs), so the chunker sees
the same paragraph structure it gets from text-layer PDFs.

Images are decoded with Pillow under a pixel limit (decompression bombs) and
preprocessed before recognition: grayscale, upscaling of low-resolution pages
(fax-quality scans), auto-contrast and a median filter against speckle. The
filter size was chosen by measurement (`python -m evals ocr-sweep`,
docs/document-ai.md): 3x3 helps noisy photos and faxes without hurting clean
scans; 5x5 helps photos more but erodes thin fax strokes.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import warnings
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Protocol

from app.core.config import OcrEngineKind, Settings

if TYPE_CHECKING:
    from PIL.Image import Image

# Images larger than this are refused, at upload and again when decoded. It is
# below Pillow's own decompression-bomb threshold (89.5M), so this clear limit
# applies first; a Letter page scanned at 600 dpi is 33.7M pixels.
MAX_IMAGE_PIXELS = 80_000_000
# Pages narrower than this are upscaled before recognition (fax / phone photos).
MIN_OCR_WIDTH = 1700


class OcrError(Exception):
    """OCR could not run or failed; `code` is a safe document error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class OcrPage:
    text: str
    confidence: float | None  # mean word confidence in [0, 1]; None when no words
    words: int


class OcrEngine(Protocol):
    name: str

    @property
    def version(self) -> str: ...

    def recognize(self, image: Image) -> OcrPage: ...


@dataclass(frozen=True)
class OcrOptions:
    dpi: int = 300
    max_pages: int = 50
    min_page_chars: int = 25
    low_confidence: float = 0.6


class TesseractOcr:
    name = "tesseract"

    def __init__(
        self,
        *,
        command: str = "tesseract",
        languages: str = "eng",
        page_segmentation_mode: int = 4,
        timeout_seconds: float = 60.0,
        median_filter: int = 3,
    ) -> None:
        if median_filter not in (0, 3, 5):
            raise ValueError("median_filter must be 0 (off), 3 or 5")
        self._command = command
        self._languages = languages
        self._psm = page_segmentation_mode
        self._timeout = timeout_seconds
        self._median = median_filter

    @property
    def page_segmentation_mode(self) -> int:
        return self._psm

    @property
    def median_filter(self) -> int:
        return self._median

    @property
    def version(self) -> str:
        return tesseract_version(self._command)

    def available(self) -> bool:
        return shutil.which(self._command) is not None

    def recognize(self, image: Image) -> OcrPage:
        prepared = preprocess(image, median_filter=self._median)
        buffer = io.BytesIO()
        prepared.save(buffer, format="PNG")
        try:
            result = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [
                    self._command,
                    "stdin",
                    "stdout",
                    "-l",
                    self._languages,
                    "--psm",
                    str(self._psm),
                    "tsv",
                ],
                input=buffer.getvalue(),
                capture_output=True,
                timeout=self._timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise OcrError("ocr_unavailable") from exc
        except subprocess.TimeoutExpired as exc:
            raise OcrError("ocr_timeout") from exc
        except OSError as exc:
            raise OcrError("ocr_failed") from exc
        if result.returncode != 0:
            raise OcrError("ocr_failed")
        return parse_tsv(result.stdout.decode("utf-8", errors="replace"))


@cache
def tesseract_version(command: str = "tesseract") -> str:
    """`tesseract 5.5.5`-style version string, or "unavailable"."""
    if shutil.which(command) is None:
        return "unavailable"
    try:
        result = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [command, "--version"], capture_output=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    first = (result.stdout or result.stderr).decode("utf-8", errors="replace").splitlines()
    return first[0].strip() if first else "unknown"


def build_ocr_engine(settings: Settings) -> TesseractOcr | None:
    """The configured engine, or None when OCR is disabled."""
    if settings.ocr_engine is OcrEngineKind.NONE:
        return None
    return TesseractOcr(
        command=settings.tesseract_cmd,
        languages=settings.ocr_languages,
        page_segmentation_mode=settings.ocr_page_segmentation_mode,
        timeout_seconds=settings.ocr_timeout_seconds,
        median_filter=settings.ocr_median_filter,
    )


def ocr_options(settings: Settings) -> OcrOptions:
    return OcrOptions(
        dpi=settings.ocr_dpi,
        max_pages=settings.ocr_max_pages,
        min_page_chars=settings.ocr_min_page_chars,
        low_confidence=settings.ocr_low_confidence,
    )


def preprocess(image: Image, *, median_filter: int = 3) -> Image:
    from PIL import ImageFilter, ImageOps
    from PIL.Image import Resampling

    gray = ImageOps.grayscale(ImageOps.exif_transpose(image) or image)
    if gray.width < MIN_OCR_WIDTH:
        scale = MIN_OCR_WIDTH / gray.width
        gray = gray.resize((MIN_OCR_WIDTH, round(gray.height * scale)), Resampling.LANCZOS)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    return gray.filter(ImageFilter.MedianFilter(median_filter)) if median_filter else gray


def parse_tsv(tsv: str) -> OcrPage:
    """Rebuild text from Tesseract TSV (level 5 rows are words)."""
    paragraphs: list[list[str]] = []
    current_paragraph: tuple[str, ...] | None = None
    current_line: tuple[str, ...] | None = None
    confidences: list[float] = []
    lines = tsv.splitlines()
    for row in lines[1:]:  # header: level page_num block_num par_num line_num word_num ...
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        word = cols[11].strip()
        if not word:
            continue
        try:
            confidence = float(cols[10])
        except ValueError:
            continue
        paragraph_key = (cols[1], cols[2], cols[3])
        line_key = (*paragraph_key, cols[4])
        if paragraph_key != current_paragraph:
            paragraphs.append([])
            current_paragraph, current_line = paragraph_key, None
        if line_key != current_line:
            paragraphs[-1].append(word)
            current_line = line_key
        else:
            paragraphs[-1][-1] += " " + word
        if confidence >= 0:
            confidences.append(confidence / 100)
    text = "\n\n".join("\n".join(lines_) for lines_ in paragraphs)
    mean = sum(confidences) / len(confidences) if confidences else None
    return OcrPage(text=text, confidence=mean, words=len(confidences))


def open_image(data: bytes) -> Image:
    """Decode an upload with Pillow under the pixel limit (no full decode yet)."""
    from PIL import Image as PILImage
    from PIL import UnidentifiedImageError

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", PILImage.DecompressionBombWarning)
            image = PILImage.open(io.BytesIO(data))
    except PILImage.DecompressionBombError as exc:
        raise OcrError("image_too_large") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise OcrError("parse_failed") from exc
    width, height = image.size
    if width * height > MAX_IMAGE_PIXELS:
        raise OcrError("image_too_large")
    return image


def image_frames(image: Image, max_pages: int) -> Iterator[Image]:
    """Every frame of a (multi-page TIFF) image, refusing more than `max_pages`."""
    frames = getattr(image, "n_frames", 1)
    if frames > max_pages:
        raise OcrError("ocr_page_limit")
    for index in range(frames):
        image.seek(index)
        width, height = image.size
        if width * height > MAX_IMAGE_PIXELS:
            raise OcrError("image_too_large")
        try:
            frame = image.copy()
            frame.load()
        except (OSError, ValueError) as exc:  # truncated or corrupt image data
            raise OcrError("parse_failed") from exc
        yield frame


def render_pdf_pages(data: bytes, page_indexes: list[int], dpi: int) -> Iterator[Image]:
    """Render the given PDF pages (0-based) to grayscale images with pdfium."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise OcrError("parse_failed") from exc
    try:
        scale = dpi / 72
        for index in page_indexes:
            page = document[index]
            try:
                width, height = page.get_size()  # points (1/72 in)
                if width * scale * height * scale > MAX_IMAGE_PIXELS:
                    raise OcrError("image_too_large")
                bitmap = page.render(scale=scale, grayscale=True)
                try:
                    yield bitmap.to_pil()
                finally:
                    bitmap.close()
            finally:
                page.close()
    except pdfium.PdfiumError as exc:
        raise OcrError("ocr_failed") from exc
    finally:
        document.close()
