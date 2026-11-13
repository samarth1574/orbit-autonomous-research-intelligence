"""Small, deterministic document builders for evaluation fixtures.

`build_pdf` writes a minimal valid PDF 1.4 with the standard library only (one
Helvetica text page per entry, no timestamps), so the same input always gives
the same bytes. `build_docx` uses python-docx (already a dependency) for DOCX
uploads; a zip container embeds timestamps, so its bytes are not stable and
DOCX fixtures are built at evaluation time rather than committed.
"""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence


def _pdf_string(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return b"(" + escaped.encode("latin-1") + b")"


def _content_stream(lines: Sequence[str]) -> bytes:
    body = [b"BT", b"/F1 11 Tf", b"14 TL", b"72 740 Td"]
    body += [_pdf_string(line) + b" Tj T*" for line in lines]
    body.append(b"ET")
    return b"\n".join(body) + b"\n"


def build_pdf(pages: Sequence[Sequence[str]]) -> bytes:
    """A PDF with one Helvetica (WinAnsi) text page per entry of `pages`."""
    count = len(pages)
    page_ids = [4 + 2 * i for i in range(count)]
    kids = b" ".join(f"{pid} 0 R".encode() for pid in page_ids)
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [" + kids + f"] /Count {count} >>".encode(),
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    }
    for pid, lines in zip(page_ids, pages, strict=True):
        stream = _content_stream(lines)
        objects[pid] = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {pid + 1} 0 R >>"
        ).encode()
        objects[pid + 1] = f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream"
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for number in sorted(objects):
        offsets[number] = out.tell()
        out.write(f"{number} 0 obj\n".encode() + objects[number] + b"\nendobj\n")
    xref = out.tell()
    size = max(objects) + 1
    out.write(f"xref\n0 {size}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for number in range(1, size):
        out.write(f"{offsets[number]:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def build_docx(spec: Sequence[Mapping[str, str]]) -> bytes:
    """A DOCX from `[{"title"|"heading"|"paragraph": text}, …]` (python-docx)."""
    import docx

    document = docx.Document()
    for block in spec:
        if "title" in block:
            document.add_heading(block["title"], level=0)
        elif "heading" in block:
            document.add_heading(block["heading"], level=1)
        else:
            document.add_paragraph(block["paragraph"])
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
