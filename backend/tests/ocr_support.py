"""Helpers for tests that need the Tesseract binary.

They are skipped (never passed) when Tesseract is missing, unless
`ORBIT_REQUIRE_TESSERACT=1` is set - as CI does - in which case they run and
fail, so a broken OCR installation cannot hide behind a skip.
"""

from __future__ import annotations

import io
import os
import shutil

import pytest

TESSERACT = shutil.which("tesseract") is not None
requires_tesseract = pytest.mark.skipif(
    not TESSERACT and os.environ.get("ORBIT_REQUIRE_TESSERACT") != "1",
    reason="Tesseract is not installed (set ORBIT_REQUIRE_TESSERACT=1 to fail instead)",
)


def text_image(lines: list[str], *, size: int = 30, width: int = 1400, fmt: str = "PNG") -> bytes:
    """A clean, synthetic scan of `lines` (Pillow's built-in font)."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=size)
    image = Image.new("L", (width, 120 + len(lines) * size * 2), 255)
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        draw.text((60, 60 + index * size * 2), line, font=font, fill=0)
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **({"resolution": 150} if fmt == "PDF" else {}))
    return buffer.getvalue()
