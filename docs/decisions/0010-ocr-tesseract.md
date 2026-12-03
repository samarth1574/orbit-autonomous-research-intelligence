# 0010 — Tesseract OCR for scanned documents

- **Status:** Accepted
- **Date:** 2026-12-03
- **Supersedes:** the "no OCR" consequence of [0007](0007-pdf-parsing-library.md)

## Context

Healthcare operations run on scans: faxed referrals, photographed insurance
cards, image-only PDFs. Without OCR they failed with `empty_content`, so the
documents that most need structured extraction could not be used as
evidence at all. OCR must run without paid services (like the rest of the
deterministic stack), keep page numbers for citations, expose how reliable
the text is, stay MIT-compatible, and not widen the upload attack surface.

## Decision

- **Tesseract 5** (Apache-2.0) as an external binary, called as a subprocess
  with a fixed argument vector, no shell, the image on stdin, TSV output and a
  timeout. `OCR_ENGINE=none` disables it.
- **pypdfium2** (Apache-2.0 / BSD-3-Clause) renders PDF pages that have no
  text layer; **Pillow** (MIT-CMU) decodes and preprocesses images.
- OCR only pages with fewer than 25 text-layer characters; keep per-page
  mean word confidence in the document metadata and show it in the UI.
- Validate images at upload (header of the same format, ≤ 80 M pixels) and
  bound decoding again per frame and per rendered PDF page.
- Choose page segmentation mode and preprocessing by measurement on a
  versioned corpus (`extraction-v1`, `python -m evals ocr-sweep`): PSM 4 and
  a 3×3 median filter.

## Consequences

Positive: scans become page-aware, citable evidence; OCR quality is measured
and gated in CI per capture condition; confidence is visible to readers.

Negative: a system binary is now required on the worker host for scans
(present in the Docker image and in CI; missing → `ocr_unavailable`, shown
in System status). Results depend on the Tesseract build (measured: Homebrew's
5.5.5 differs from Ubuntu's 5.3.4 and 5.5.0, which agree). No handwriting or
layout model; English data by default. OCR adds
roughly 0.4 s per scanned page on the development machine.

## Alternatives considered

- **Cloud OCR (Textract, Document AI, Azure Read):** better on real-world
  scans and tables, but paid, needs credentials and sends documents to a
  third party; the provider layer can add one later behind the same
  `OcrEngine` protocol, compared on the same corpus.
- **PaddleOCR / docTR / EasyOCR:** stronger deep-learning models, but large
  framework and model downloads (hundreds of MB) for every install and CI
  run; worth measuring with `ocr-sweep`'s harness if Tesseract's noisy-photo
  and fax results become the bottleneck.
- **PyMuPDF for rendering:** AGPL, rejected for the same license reason as in
  0007.
- **A vision LLM reading the image directly:** one call could OCR and extract,
  but it is paid, slower and harder to audit (no per-word confidence); it is
  a natural row to add to `python -m evals compare`.
