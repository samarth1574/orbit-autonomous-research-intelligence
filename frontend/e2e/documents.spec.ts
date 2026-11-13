import { expect, test } from "@playwright/test";

import { expectDevIdentity, requireLiveStack } from "./helpers";

test.describe("Sources", () => {
  requireLiveStack();

  test("upload a document and watch ingestion", async ({ page }) => {
    await page.goto("/sources");
    await expectDevIdentity(page);

    const title = `E2E notes ${Date.now()}`;
    await page.locator('input[type="file"]').setInputFiles({
      name: "e2e-notes.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(`# ${title}\n\nHeat pumps in the UK: installation costs fell between 2021 and 2025 according to several surveys.\n`),
    });
    await page.getByLabel("Title (optional)").fill(title);
    await page.getByRole("button", { name: "Upload", exact: true }).click();
    await expect(page.getByText("Upload accepted")).toBeVisible();

    const row = page.getByRole("row", { name: new RegExp(title) });
    await expect(row).toBeVisible();
    // Ingestion is asynchronous; the list polls until the document is ready (or failed with a safe code).
    await expect(row.getByText(/^(Ready|Failed)$/)).toBeVisible({ timeout: 2 * 60_000 });
    await expect(row.getByText("Ready")).toBeVisible();
  });

  test("rejects oversized files before uploading", async ({ page }) => {
    await page.goto("/sources");
    await page.locator('input[type="file"]').setInputFiles({
      name: "too-big.txt",
      mimeType: "text/plain",
      buffer: Buffer.alloc(1024 * 1024 * 60, "a"),
    });
    await expect(page.getByRole("alert")).toContainText("the limit is");
    await expect(page.getByRole("button", { name: "Upload", exact: true })).toBeDisabled();
  });
});
