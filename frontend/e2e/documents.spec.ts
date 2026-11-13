import { expect, test } from "@playwright/test";

import { API_URL, expectDevIdentity, openAs, requireLiveStack, USERS } from "./helpers";

test.describe("Sources", () => {
  requireLiveStack();

  test("upload a document and watch ingestion", async ({ page }) => {
    await openAs(page, USERS.carol, "/sources");
    await expectDevIdentity(page, USERS.carol);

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

    // Delete it again: a confirmation dialog (focus moves inside it), then the row disappears.
    const trigger = row.getByRole("button", { name: `Delete ${title}` });
    await trigger.click();
    const dialog = page.getByRole("dialog", { name: `Delete “${title}”?` });
    await expect(dialog).toBeVisible();
    await expect(dialog.locator(":focus")).toHaveCount(1);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(trigger).toBeFocused();
    await trigger.click();
    await dialog.getByRole("button", { name: "Delete permanently" }).click();
    await expect(row).toHaveCount(0);
  });

  test("rejects oversized files before uploading", async ({ page }) => {
    await page.goto("/sources");
    // One byte over the client-side limit (VITE_MAX_UPLOAD_MB, default 25 MB; Playwright caps buffers at 50 MB).
    await page.locator('input[type="file"]').setInputFiles({
      name: "too-big.txt",
      mimeType: "text/plain",
      buffer: Buffer.alloc(25 * 1024 * 1024 + 1, "a"),
    });
    await expect(page.getByRole("alert")).toContainText("the limit is");
    await expect(page.getByRole("button", { name: "Upload", exact: true })).toBeDisabled();
  });

  test("the API refuses an oversized upload with 413 even without the client-side check", async ({ request }) => {
    const response = await request.post(`${API_URL}/api/documents`, {
      headers: { "X-Dev-User": USERS.carol },
      multipart: { file: { name: "too-big.txt", mimeType: "text/plain", buffer: Buffer.alloc(25 * 1024 * 1024 + 1, "a") } },
    });
    expect(response.status()).toBe(413);
    const body: unknown = await response.json();
    expect(body).toMatchObject({ error: { code: "payload_too_large" } });
  });
});
