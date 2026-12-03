import { describe, expect, it } from "vitest";

import { ACCEPT_ATTRIBUTE, validateUpload } from "./uploads";

const MB = 1024 * 1024;

function file(name: string, size = 10): File {
  return new File([new Uint8Array(size)], name);
}

describe("validateUpload", () => {
  it("accepts documents and scanned images by extension", () => {
    for (const name of ["a.pdf", "b.TXT", "c.md", "d.docx", "scan.png", "photo.JPG", "photo.jpeg", "fax.tif", "fax.tiff"]) {
      expect(validateUpload(file(name), MB), name).toBeNull();
    }
    expect(ACCEPT_ATTRIBUTE).toContain("image/tiff");
  });

  it("rejects empty, oversized and other files with a reason", () => {
    expect(validateUpload(file("a.pdf", 0), MB)).toBe("This file is empty.");
    expect(validateUpload(file("a.pdf", MB + 1), MB)).toMatch(/the limit is/);
    expect(validateUpload(file("diagram.gif"), MB)).toMatch(/scanned image \(PNG, JPEG, TIFF\)/);
    expect(validateUpload(file("tool.exe"), MB)).not.toBeNull();
  });
});
