"""Builders for real document fixtures (no binary files in the repository)."""

from __future__ import annotations

import io

import docx
from pypdf import PdfReader, PdfWriter


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages: list[str]) -> bytes:
    """A minimal, valid PDF with one text stream per page (Helvetica)."""
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    page_ids = [4 + 2 * i for i in range(len(pages))]
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode()
    for text, page_id in zip(pages, page_ids, strict=True):
        content_id = page_id + 1
        body = " ".join(f"({_pdf_escape(line)}) Tj T*" for line in text.split("\n"))
        stream = f"BT /F1 11 Tf 72 720 Td 14 TL {body} ET".encode("latin-1")
        objects[page_id] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents " + f"{content_id} 0 R >>".encode()
        )
        objects[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += f"{number} 0 obj\n".encode() + objects[number] + b"\nendobj\n"
    xref = len(out)
    size = max(objects) + 1
    out += f"xref\n0 {size}\n0000000000 65535 f \n".encode()
    for number in range(1, size):
        out += f"{offsets[number]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_encrypted_pdf(text: str, password: str | None = None) -> bytes:
    password = password or "fixture-" + "owner"
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([text]))))
    writer.encrypt(user_password=password, owner_password=password)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def make_docx() -> bytes:
    document = docx.Document()
    document.add_heading("Workforce Study", level=1)
    document.add_paragraph("This study examines automation in regional manufacturing.")
    document.add_heading("Methods", level=1)
    document.add_heading("Sampling", level=2)
    document.add_paragraph("We surveyed 412 firms across three industrial clusters.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Cluster"
    table.cell(0, 1).text = "Firms"
    table.cell(1, 0).text = "Pune"
    table.cell(1, 1).text = "140"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


MARKDOWN_DOC = """# Renewable Grid Report

Grid operators reported record solar output in 2025.

## Storage

Battery storage capacity doubled, smoothing evening demand peaks.

### Costs

Lithium iron phosphate cells fell below 60 dollars per kilowatt-hour.
"""
