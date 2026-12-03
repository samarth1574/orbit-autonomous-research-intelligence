import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { OcrBadge } from "./OcrBadge";

describe("OcrBadge", () => {
  it("renders nothing for documents that were not OCR'd", () => {
    const { container } = render(<OcrBadge ocr={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the mean confidence of a clean scan", () => {
    render(<OcrBadge ocr={{ engine: "tesseract 5.5.5", pages: [1, 2], mean_confidence: 0.936, low_confidence_pages: [] }} />);
    const badge = screen.getByText("OCR · 94%");
    expect(badge).toHaveAttribute("title", "Text recognised with tesseract 5.5.5 on 2 pages");
  });

  it("warns about pages that read poorly so their citations get checked", () => {
    render(<OcrBadge ocr={{ engine: "tesseract 5.5.5", pages: [1, 2, 3], mean_confidence: 0.58, low_confidence_pages: [2] }} />);
    const badge = screen.getByText("OCR · 58% · 1 low");
    expect(badge.getAttribute("title")).toContain("low confidence on page 2: verify citations from it");
  });

  it("omits the percentage when the engine reported no confidence", () => {
    render(<OcrBadge ocr={{ engine: "tesseract 5.5.5", pages: [1], mean_confidence: null, low_confidence_pages: [] }} />);
    expect(screen.getByText("OCR")).toHaveAttribute("title", "Text recognised with tesseract 5.5.5 on 1 page");
  });
});
