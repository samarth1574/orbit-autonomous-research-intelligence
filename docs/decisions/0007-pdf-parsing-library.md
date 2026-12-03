# 0007 — pypdf for PDF text extraction

- **Status:** Accepted
- **Date:** 2026-11-13

## Context

PDF is the most important upload format. Ingestion needs text per page so
chunks can carry page numbers for citations. ORBIT is MIT-licensed and meant
to be shown publicly, so every dependency's license must be compatible with
distributing the project under MIT.

## Decision

- Use **pypdf** (BSD-3-Clause) for PDF text extraction, page by page,
  recording the 1-based page number on every extracted segment.
- Before parsing, uploads are validated by content (the `%PDF-` signature),
  size limit and page-count limit; encrypted PDFs that cannot be opened
  without a password are rejected with a safe error code.
- Extraction runs in the worker, never in the API request path, with a time
  budget per document.
- **pdfminer.six** (MIT) is the fallback candidate if pypdf's extraction
  quality proves insufficient on the evaluation corpus; switching requires a
  new ADR.
- **OCR is out of scope for v1.** Scanned PDFs with no extractable text are
  marked `failed` with a clear "no extractable text" reason, rather than
  silently producing empty chunks.

## Consequences

Positive:

- Pure-Python, permissively licensed, simple to install in slim containers.
- Page-level provenance for every PDF chunk.

Negative:

- pypdf's layout handling is weaker than PyMuPDF's: multi-column layouts,
  tables and ligatures may extract imperfectly. Retrieval evaluation in
  Phase 4 will measure the impact on our fixtures.
- No OCR, so scanned documents are unsupported until a later decision
  (made in [0010](0010-ocr-tesseract.md), 2026-12-03).

## Alternatives considered

- **PyMuPDF (fitz):** faster with better layout-aware extraction, but
  licensed under AGPL-3.0 (or a commercial license). Using it would impose
  AGPL obligations incompatible with this project's MIT distribution.
  Rejected on licensing despite better quality.
- **pdfminer.six:** MIT and detailed layout analysis, but slower and with a
  lower-level API. Kept as the fallback.
- **Cloud document-AI services:** good extraction and OCR, but sends user
  documents to a third party and adds cost and credentials. Rejected for v1.
