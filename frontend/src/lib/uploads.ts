import { formatBytes } from "@/lib/format";

/**
 * The API detects the type from content; this is only an early, friendly check.
 * Scans (PNG, JPEG, TIFF and image-only PDFs) are read with OCR on the server.
 */
export const ACCEPTED_EXTENSIONS = [".pdf", ".txt", ".md", ".markdown", ".docx", ".png", ".jpg", ".jpeg", ".tif", ".tiff"] as const;
export const ACCEPT_ATTRIBUTE = [
  ...ACCEPTED_EXTENSIONS,
  "application/pdf",
  "text/plain",
  "text/markdown",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "image/png",
  "image/jpeg",
  "image/tiff",
].join(",");
export const MAX_TITLE_LENGTH = 300;

export function validateUpload(file: File, maxBytes: number): string | null {
  if (file.size === 0) return "This file is empty.";
  if (file.size > maxBytes) return `This file is ${formatBytes(file.size)}; the limit is ${formatBytes(maxBytes)}.`;
  const name = file.name.toLowerCase();
  if (!ACCEPTED_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    return "Upload a PDF, plain-text, Markdown, DOCX or scanned image (PNG, JPEG, TIFF) file.";
  }
  return null;
}
